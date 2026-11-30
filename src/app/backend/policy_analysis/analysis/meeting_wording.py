"""Pair economic meetings and compare words in their published economic agenda."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo

from policy_analysis.analysis.schemas import (
    EconomicMeetingRef,
    MeetingBaseline,
    MeetingWordingResult,
    WordingEvidence,
    WordingFrequency,
    WordingQuotePart,
    WordingTermChange,
    WordingTopicChange,
)
from policy_analysis.policies.models import Policy

LEXICON_VERSION = 1
REGULAR_MONTHS = {4, 7, 12}
BEIJING = ZoneInfo("Asia/Shanghai")
ECONOMIC_AGENDA = re.compile(r"(?:分析研究|分析|研究|部署|讨论).{0,12}(?:经济形势|经济工作)")
ECONOMIC_OPENING = re.compile(
    r"^会议认为[，,].{0,135}(?:经济运行|我国经济|经济社会发展|宏观调控|宏观政策|经济工作)"
)
OTHER_AGENDA = re.compile(
    r"^会议(?:还(?:研究|审议|听取|讨论|决定)|审议|听取|决定召开"
    r"|(?:研究部署|研究)(?:了)?(?:防汛|抗旱|党风廉政|反腐败|巡视)|"
    r"(?:指出|强调|要求)，(?:党的自我革命|党风廉政建设|要(?:深入)?(?:推进反腐败|开展巡视)))"
)
OTHER_TOPIC = re.compile(
    r"^(?:此前，|会议同意.{0,30}召开.*纪律检查委员会|会议(?:指出|强调|要求)[，,](?:"
    r"(?:(?:在以.{0,28}领导下[，,])|(?:党的[一二三四五六七八九十]+大以来[，,]))?"
    r"(?:中央纪委国家监委|全国纪检监察|纪检监察机关|全面从严治党|持之以恒推进全面从严治党)|"
    r"形式主义[、，]官僚主义|制定《中国共产党[^》]{1,48}(?:条例|规定)》|"
    r"推动长三角一体化发展是))"
)
DATELINE = re.compile(r"^新华社[^，。！？\d]{0,12}\d{1,2}月\d{1,2}日电\s*")
HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af]")


@dataclass(frozen=True)
class Topic:
    key: str
    name: str
    subjects: tuple[str, ...]
    terms: tuple[str, ...]


TOPICS = (
    Topic(
        "demand",
        "稳增长与内需",
        ("内需", "消费", "投资", "宏观政策", "预期"),
        (
            "稳增长",
            "扩大内需",
            "提振消费",
            "扩大有效投资",
            "稳定预期",
            "逆周期调节",
            "宏观政策",
            "积极的财政政策",
            "适度宽松的货币政策",
        ),
    ),
    Topic(
        "opening",
        "改革与开放",
        ("改革", "市场准入", "外贸", "外资", "开放", "民营经济"),
        (
            "深化改革",
            "统一大市场",
            "市场准入",
            "高水平开放",
            "稳外贸",
            "稳外资",
            "民营经济",
        ),
    ),
    Topic(
        "innovation",
        "科技创新与产业",
        ("科技创新", "新质生产力", "人工智能", "产业链"),
        (
            "科技创新",
            "关键核心技术",
            "科技自立自强",
            "新质生产力",
            "人工智能",
            "产业升级",
            "专精特新",
        ),
    ),
    Topic(
        "housing",
        "房地产",
        ("房地产", "保交房"),
        (
            "房地产市场",
            "保交房",
            "止跌回稳",
            "住房需求",
        ),
    ),
    Topic(
        "local-debt",
        "地方债务",
        ("地方债务", "隐性债务", "地方政府债"),
        (
            "地方债务",
            "隐性债务",
            "地方政府债务",
            "债务置换",
        ),
    ),
    Topic(
        "financial-risk",
        "金融与系统性风险",
        ("金融风险", "金融机构", "系统性风险", "风险外溢"),
        (
            "金融风险",
            "金融稳定",
            "金融监管",
            "系统性风险",
            "存量风险",
            "增量风险",
            "风险外溢",
            "防范化解风险",
        ),
    ),
    Topic(
        "public-safety",
        "生产与公共安全",
        ("安全生产", "防汛", "应急", "公共安全"),
        (
            "安全生产",
            "公共安全",
            "风险隐患",
            "防汛",
            "抗旱",
            "抢险救援",
            "应急处置",
        ),
    ),
)
TRACKED_TERMS = sorted(
    {term for topic in TOPICS for term in topic.terms}, key=lambda term: (-len(term), term)
)
TERM_PATTERN = re.compile("|".join(re.escape(term) for term in TRACKED_TERMS))
ECONOMIC_TERM = {term for topic in TOPICS if topic.key != "public-safety" for term in topic.terms}


@dataclass(frozen=True)
class EconomicMeeting:
    ref: EconomicMeetingRef
    sentences: tuple[str, ...]
    policy: Policy


def compare_meetings(
    policies: list[Policy],
    policy_id: int | None,
    comparison: MeetingBaseline,
) -> MeetingWordingResult | None:
    """Return None for an explicitly requested policy outside the economic series."""
    meetings = sorted(
        (meeting for policy in policies if (meeting := _economic_meeting(policy)) is not None),
        key=lambda meeting: (meeting.ref.occurred_on, meeting.ref.policy_id),
        reverse=True,
    )
    current = (
        next((meeting for meeting in meetings if meeting.ref.policy_id == policy_id), None)
        if policy_id is not None
        else next((meeting for meeting in meetings if meeting.ref.han_chars), None)
        or next(iter(meetings), None)
    )
    if policy_id is not None and current is None:
        return None

    baseline = _baseline(meetings, current, comparison) if current else None
    result = MeetingWordingResult(
        lexicon_version=LEXICON_VERSION,
        comparison=comparison,
        status="no_meetings",
        meetings=[meeting.ref for meeting in meetings],
        current=current.ref if current else None,
        baseline=baseline.ref if baseline else None,
        topics=[],
    )
    if current is None:
        return result
    if not current.ref.han_chars or (baseline and not baseline.ref.han_chars):
        result.status = "insufficient_text"
    elif baseline is None:
        result.status = "missing_baseline"
    else:
        result.status = "ready"
        result.topics = _topic_changes(current, baseline)
    return result


def _economic_meeting(policy: Policy) -> EconomicMeeting | None:
    sentences = tuple(
        fragment
        for raw in re.split(r"(?<=[。！？])|[\r\n]+", policy.content_text)
        if (fragment := DATELINE.sub("", raw.strip()).strip())
    )
    title_matches = ECONOMIC_AGENDA.search(policy.title) is not None
    body_matches = any(ECONOMIC_AGENDA.search(sentence) for sentence in sentences)
    if not (title_matches or body_matches):
        return None

    # Formal releases often list multiple agenda items in the opening. Start at
    # the economic overview when it is identifiable, then stop at a new agenda.
    # Short releases may only contain the agenda cue or an economic statement.
    has_economic_opening = any(ECONOMIC_OPENING.match(sentence) for sentence in sentences)
    active = False
    included = []
    substantive = False
    for sentence in sentences:
        agenda_cue = bool(ECONOMIC_AGENDA.search(sentence))
        if ECONOMIC_OPENING.match(sentence) or (not has_economic_opening and agenda_cue):
            active = True
        elif OTHER_AGENDA.match(sentence) or OTHER_TOPIC.match(sentence):
            active = False
            continue
        elif (
            not active
            and not body_matches
            and not included
            and (ECONOMIC_TERM.intersection(TERM_PATTERN.findall(sentence)))
        ):
            active = True
        if active:
            included.append(sentence)
            substantive |= not agenda_cue or bool(ECONOMIC_TERM.intersection(TERM_PATTERN.findall(sentence)))

    economic_sentences = tuple(included) if substantive else ()
    occurred_on = policy.occurred_on or policy.published_at.astimezone(BEIJING).date()
    return EconomicMeeting(
        ref=EconomicMeetingRef(
            policy_id=policy.id,
            title=policy.title,
            canonical_url=policy.canonical_url,
            occurred_on=occurred_on,
            slot="regular" if occurred_on.month in REGULAR_MONTHS else "extra",
            han_chars=sum(len(HAN.findall(sentence)) for sentence in economic_sentences),
        ),
        sentences=economic_sentences,
        policy=policy,
    )


def _baseline(
    meetings: list[EconomicMeeting],
    current: EconomicMeeting,
    comparison: MeetingBaseline,
) -> EconomicMeeting | None:
    day = current.ref.occurred_on
    for candidate in meetings:
        candidate_day = candidate.ref.occurred_on
        if candidate_day >= day or candidate.policy.published_at > current.policy.published_at:
            continue
        same_month_last_year = candidate_day.year == day.year - 1 and candidate_day.month == day.month
        if comparison == "previous" or same_month_last_year:
            return candidate
    return None


def _frequency(count: int, meeting: EconomicMeeting) -> WordingFrequency:
    return WordingFrequency(count=count, per_thousand=round(count * 1000 / meeting.ref.han_chars, 2))


def _topic_changes(current: EconomicMeeting, baseline: EconomicMeeting) -> list[WordingTopicChange]:
    current_counts = Counter(TERM_PATTERN.findall("\n".join(current.sentences)))
    baseline_counts = Counter(TERM_PATTERN.findall("\n".join(baseline.sentences)))
    topics = []
    for topic in TOPICS:
        terms = []
        for term in topic.terms:
            if current_counts[term] or baseline_counts[term]:
                new = _frequency(current_counts[term], current)
                old = _frequency(baseline_counts[term], baseline)
                terms.append(
                    WordingTermChange(
                        term=term,
                        current=new,
                        baseline=old,
                        delta_per_thousand=round(new.per_thousand - old.per_thousand, 2),
                    )
                )
        if not terms:
            continue
        new = _frequency(sum(current_counts[term] for term in topic.terms), current)
        old = _frequency(sum(baseline_counts[term] for term in topic.terms), baseline)
        topics.append(
            WordingTopicChange(
                key=topic.key,
                name=topic.name,
                current=new,
                baseline=old,
                delta_per_thousand=round(new.per_thousand - old.per_thousand, 2),
                terms=sorted(terms, key=lambda term: -abs(term.delta_per_thousand)),
                evidence=_evidence(topic, current.sentences, baseline.sentences),
            )
        )
    return sorted(topics, key=lambda topic: -abs(topic.delta_per_thousand))


def _evidence(topic: Topic, current: tuple[str, ...], baseline: tuple[str, ...]) -> WordingEvidence | None:
    # Exclude unchanged sentences first so a repeated formulation cannot hide
    # a separate changed formulation. Pair only sentences with the same subject.
    unchanged = set(current).intersection(baseline)
    current = tuple(sentence for sentence in current if sentence not in unchanged)
    baseline = tuple(sentence for sentence in baseline if sentence not in unchanged)
    pairs = []
    for subject in topic.subjects:
        for new in (sentence for sentence in current if subject in sentence):
            for old in (sentence for sentence in baseline if subject in sentence):
                matcher = SequenceMatcher(None, old, new, autojunk=False)
                if (similarity := matcher.ratio()) >= 0.35:
                    pairs.append((similarity, subject, matcher))
    if not pairs:
        return None
    _, subject, best = max(pairs, key=lambda pair: pair[0])
    old_parts = []
    new_parts = []
    for opcode, old_start, old_end, new_start, new_end in best.get_opcodes():
        if old_end > old_start:
            old_parts.append(WordingQuotePart(text=best.a[old_start:old_end], changed=opcode != "equal"))
        if new_end > new_start:
            new_parts.append(WordingQuotePart(text=best.b[new_start:new_end], changed=opcode != "equal"))
    return WordingEvidence(subject=subject, current=new_parts, baseline=old_parts)
