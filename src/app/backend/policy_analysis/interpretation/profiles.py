"""Meeting identity, agenda segmentation, and baseline selection.

This module is the script half of the interpretation pipeline: it never calls a
model. Everything it produces is deterministic and re-derivable from the stored
communique text alone, which is what lets the model half be validated against it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from policy_analysis.policies.models import Policy
from policy_analysis.sources.models import PolicyCategory

BEIJING = ZoneInfo("Asia/Shanghai")
POLITBURO_CATEGORY_CODE = "politburo_meeting"

# Two meeting series are interpreted today. They are kept apart on purpose: a
# December Politburo meeting and the Central Economic Work Conference both fall in
# December, so mixing them would anchor the CEWC diff on a Politburo communique
# and read an agenda difference as a policy turn.
POLITBURO_SERIES = "politburo"
CEWC_SERIES = "cewc"
CEWC_CATEGORY_CODE = "central_economic_work_conference"
CEWC_CATEGORY_NAME = "中央经济工作会议"
SERIES_LABELS = {
    POLITBURO_SERIES: "中共中央政治局会议",
    CEWC_SERIES: "中央经济工作会议",
}
# A CEWC category can also collect photo captions and short briefs published the
# same day; they are not communiques and must not become interpretation baselines.
MIN_CEWC_COMMUNIQUE_HAN = 600
# Coverage pieces published alongside the communique ("与会同志谈…", "侧记") are
# filed under the same category and are long enough to pass the length filter,
# but they are reporting about the meeting rather than the meeting record.
CEWC_SECONDARY_TITLE_MARKERS = ("与会同志", "侧记", "述评", "评论", "专访", "反响", "热议", "学习贯彻")
REGULAR_MONTHS = (4, 7, 12)

HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
DATELINE = re.compile(r"^新华社[^，。！？]{0,24}\d{1,2}月\d{1,2}日电\s*")
FOOTER = re.compile(r"(【纠错】|【责任编辑|责任编辑[：:]|阅读下一篇)")
SENTENCE_SPLIT = re.compile(r"(?<=[。！？])")

ECONOMIC = re.compile(r"(经济工作|经济形势|经济运行)")
DISCIPLINE = re.compile(r"(党风廉政|中央纪委|反腐败|全面从严治党)")
PLENUM = re.compile(r"(全会)")
LEGISLATION = re.compile(r"审议《")
PERSONNEL = re.compile(r"(职务调整|任免|决定.*同志)")

ROLE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    # The agenda rule is checked first: the opening line starts with the Xinhua
    # dateline but its content is the agenda, which is the part that matters.
    ("agenda", re.compile(r"(中共中央政治局|中央政治局)[^，。]{0,8}(召开|举行)|召开会议")),
    ("dateline", re.compile(r"^新华社")),
    ("assessment", re.compile(r"^会议认为")),
    ("guidance", re.compile(r"^会议强调")),
    ("tasks", re.compile(r"^会议指出")),
    ("decision", re.compile(r"^会议同意")),
    ("prior", re.compile(r"^此前")),
    ("misc", re.compile(r"^会议还研究")),
    ("review", re.compile(r"^(会议听取|会议审议|会议讨论了?)")),
)
ROLE_LABELS = {
    "dateline": "电头",
    "agenda": "导语（议程）",
    "assessment": "会议认为（形势判断）",
    "guidance": "会议强调（指导思想）",
    "tasks": "会议指出（任务部署）",
    "decision": "会议同意（决定事项）",
    "prior": "此前（前置会议）",
    "misc": "会议还研究了其他事项",
    "review": "会议听取/审议",
    "other": "其他段落",
}
MEETING_TYPE_LABELS = {
    "april": "4 月会议（分析一季度、定调二季度）",
    "july": "7 月会议（部署下半年）",
    "december": "12 月会议（定调次年经济工作）",
    "extra": "临时会议（非 4/7/12 月）",
    "annual": "中央经济工作会议（年度定调次年经济工作）",
}


@dataclass(frozen=True)
class MeetingRecord:
    policy_id: int
    title: str
    canonical_url: str
    occurred_on: date
    published_at: datetime
    content_text: str
    series: str = POLITBURO_SERIES

    @property
    def han_chars(self) -> int:
        return han_chars(self.content_text)


@dataclass(frozen=True)
class Paragraph:
    index: int
    role: str
    text: str
    han_chars: int


def han_chars(text: str) -> int:
    return len(HAN.findall(text))


def clean_communique(text: str) -> str:
    """Drop datelines, edit footers, and stray whitespace from a stored body."""
    kept: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line or FOOTER.search(line):
            continue
        line = DATELINE.sub("", line).strip()
        if line:
            kept.append(line)
    return "\n".join(kept)


def split_sentences(text: str) -> list[str]:
    sentences: list[str] = []
    for line in text.split("\n"):
        for chunk in SENTENCE_SPLIT.split(line):
            sentence = chunk.strip()
            if sentence:
                sentences.append(sentence)
    return sentences


def classify_paragraph(text: str) -> str:
    # ``search`` rather than ``match``: the agenda cue can follow the Xinhua
    # dateline. Every other rule is anchored with ``^`` so behaviour is unchanged.
    for role, pattern in ROLE_RULES:
        if pattern.search(text):
            return role
    return "other"


def paragraphs(text: str) -> list[Paragraph]:
    """Split a communique into paragraphs, classifying before the dateline is stripped.

    The dateline carries no policy signal, but the sentence right after it states
    the agenda ("分析研究 2027 年经济工作；听取……"), which does. Roles are therefore
    assigned on the raw line and only then is the dateline removed.
    """
    result: list[Paragraph] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line or FOOTER.search(line):
            continue
        role = classify_paragraph(line)
        body = DATELINE.sub("", line).strip() or line
        result.append(Paragraph(index=len(result), role=role, text=body, han_chars=han_chars(body)))
    return result


def meeting_type(day: date, series: str = POLITBURO_SERIES) -> str:
    if series == CEWC_SERIES:
        return "annual"
    if day.month == 4:
        return "april"
    if day.month == 7:
        return "july"
    if day.month == 12:
        return "december"
    return "extra"


def agenda_kind(title: str, text: str) -> str:
    """Best-effort label for which agendas a communique carries."""
    haystack = f"{title}\n{text[:400]}"
    kinds: list[str] = []
    if ECONOMIC.search(haystack):
        kinds.append("economic")
    if DISCIPLINE.search(haystack):
        kinds.append("discipline")
    if PLENUM.search(haystack):
        kinds.append("plenum")
    if LEGISLATION.search(text):
        kinds.append("legislation")
    if PERSONNEL.search(haystack):
        kinds.append("personnel")
    return "+".join(kinds) if kinds else "general"


def agenda_label(kind: str) -> str:
    names = {
        "economic": "经济",
        "discipline": "纪检",
        "plenum": "全会",
        "legislation": "审议文件",
        "personnel": "人事",
        "general": "一般议题",
    }
    return "＋".join(names.get(part, part) for part in kind.split("+"))


def category_series(code: str | None, name: str | None) -> str | None:
    """Map a policy category onto an interpretation series.

    The CEWC category is created from the task form, so its code is generated
    (``custom_<hash>``) rather than seeded; the name is the stable identifier.
    """
    if code == POLITBURO_CATEGORY_CODE:
        return POLITBURO_SERIES
    if code == CEWC_CATEGORY_CODE or name == CEWC_CATEGORY_NAME:
        return CEWC_SERIES
    return None


def _is_cewc_communique(meeting: MeetingRecord) -> bool:
    if meeting.han_chars < MIN_CEWC_COMMUNIQUE_HAN:
        return False
    return not any(marker in meeting.title for marker in CEWC_SECONDARY_TITLE_MARKERS)


def load_interpretable_meetings(session: Session, series: str | None = None) -> list[MeetingRecord]:
    """Load interpretable meeting records, optionally limited to one series.

    ``series`` filters in SQL rather than in Python so the meetings endpoint can
    serve a single series without walking every collected meeting.
    """

    conditions = [
        or_(
            PolicyCategory.code == POLITBURO_CATEGORY_CODE,
            PolicyCategory.code == CEWC_CATEGORY_CODE,
            PolicyCategory.name == CEWC_CATEGORY_NAME,
        ),
        Policy.merged_into_policy_id.is_(None),
    ]
    if series == POLITBURO_SERIES:
        conditions.append(PolicyCategory.code == POLITBURO_CATEGORY_CODE)
    elif series == CEWC_SERIES:
        conditions.append(
            or_(
                PolicyCategory.code == CEWC_CATEGORY_CODE,
                PolicyCategory.name == CEWC_CATEGORY_NAME,
            )
        )
    rows = session.execute(
        select(Policy, PolicyCategory)
        .join(PolicyCategory, PolicyCategory.id == Policy.category_id)
        .where(*conditions)
        .order_by(Policy.occurred_on, Policy.published_at)
    ).all()
    meetings: list[MeetingRecord] = []
    for policy, category in rows:
        series = category_series(category.code, category.name)
        if series is None:
            continue
        day = policy.occurred_on or policy.published_at.astimezone(BEIJING).date()
        meeting = MeetingRecord(
            policy_id=policy.id,
            title=policy.title,
            canonical_url=policy.canonical_url,
            occurred_on=day,
            published_at=policy.published_at,
            content_text=policy.content_text,
            series=series,
        )
        if series == CEWC_SERIES and not _is_cewc_communique(meeting):
            # Same-day photo captions, short briefs and coverage pieces are
            # collected into the CEWC category but are not the meeting record.
            continue
        meetings.append(meeting)
    return meetings


def load_politburo_meetings(session: Session) -> list[MeetingRecord]:
    return [meeting for meeting in load_interpretable_meetings(session) if meeting.series == POLITBURO_SERIES]


def find_meeting(meetings: list[MeetingRecord], policy_id: int) -> MeetingRecord | None:
    return next((meeting for meeting in meetings if meeting.policy_id == policy_id), None)


def latest_meeting(meetings: list[MeetingRecord]) -> MeetingRecord | None:
    return meetings[-1] if meetings else None


@dataclass(frozen=True)
class BaselineSelection:
    year_over_year: MeetingRecord | None
    same_slot_previous: MeetingRecord | None
    immediately_previous: MeetingRecord | None
    history: tuple[MeetingRecord, ...]

    def primary(self) -> MeetingRecord | None:
        """The baseline the narrative model is anchored on.

        Preference follows the methodology: same slot last year, then the same
        slot last time, then whatever came immediately before.
        """
        return self.year_over_year or self.same_slot_previous or self.immediately_previous


def select_baselines(
    meetings: list[MeetingRecord], current: MeetingRecord, *, history_limit: int = 60
) -> BaselineSelection:
    """Pick baselines from the current meeting's own series.

    A CEWC diff must never be anchored on a December Politburo communique: the two
    are different institutions with different agendas, so every historical
    comparison stays inside one series.
    """
    earlier = [
        meeting
        for meeting in meetings
        if meeting.policy_id != current.policy_id
        and meeting.series == current.series
        and (meeting.occurred_on, meeting.published_at) < (current.occurred_on, current.published_at)
    ]
    slot = meeting_type(current.occurred_on, current.series)

    year_over_year = next(
        (
            meeting
            for meeting in reversed(earlier)
            if meeting.occurred_on.year == current.occurred_on.year - 1
            and meeting_type(meeting.occurred_on, meeting.series) == slot
        ),
        None,
    )
    same_slot = next(
        (
            meeting
            for meeting in reversed(earlier)
            if meeting_type(meeting.occurred_on, meeting.series) == slot
        ),
        None,
    )
    immediately_previous = earlier[-1] if earlier else None
    history = tuple(earlier[-history_limit:])
    return BaselineSelection(
        year_over_year=year_over_year,
        same_slot_previous=same_slot,
        immediately_previous=immediately_previous,
        history=history,
    )


def meeting_summary(meeting: MeetingRecord) -> dict[str, object]:
    return {
        "policy_id": meeting.policy_id,
        "title": meeting.title,
        "canonical_url": meeting.canonical_url,
        "occurred_on": meeting.occurred_on.isoformat(),
        "series": meeting.series,
        "series_label": SERIES_LABELS.get(meeting.series, SERIES_LABELS[POLITBURO_SERIES]),
        "meeting_type": meeting_type(meeting.occurred_on, meeting.series),
        "agenda_kind": agenda_kind(meeting.title, meeting.content_text),
        "han_chars": meeting.han_chars,
    }


def baseline_label(selection: BaselineSelection) -> str:
    if selection.year_over_year is not None:
        return "year_over_year"
    if selection.same_slot_previous is not None:
        return "same_slot_previous"
    if selection.immediately_previous is not None:
        return "immediately_previous"
    return "none"
