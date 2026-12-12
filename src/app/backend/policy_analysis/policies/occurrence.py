"""Occurrence dates and conservative event identity for policy deduplication.

A policy row represents one event or document, not one web page. The same
meeting can be reported by several dispatches (a short ``新华社消息`` alert and
a full communiqué) and the same central document can appear as a full-text
release and as a news summary. This module derives the event date and a
normalized identity used to merge those records within one policy category.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from zoneinfo import ZoneInfo

BEIJING = ZoneInfo("Asia/Shanghai")

_SITE_SUFFIX = re.compile(
    r"\s*[-–—_|｜]{1,2}\s*"
    r"(?:新华网|新华通讯社|人民网|央视网|中国网络电视台|央视国际|中国经济网|光明网|求是网|中国政府网)"
    r"\s*$"
)
_DECORATIVE_PREFIX = re.compile(
    r"^\s*(?:(?:新华社消息|受权发布|新华网)\s*[丨｜|:：]?\s*|（受权发布）\s*|\(受权发布\)\s*)+"
)
_BRACKETED_SUBJECT = re.compile(r"《([^》]+)》")
_ISSUER_PREFIX = re.compile(
    r"^(?:(?:中共中央办公厅|国务院办公厅|中共中央|国务院|中央军委办公厅|中央军事委员会|"
    r"中共中央纪委|中央纪委|中共中央宣传部|国务院新闻办公室)[、\s]*)+"
)
_DOCUMENT_VERB = re.compile(r"^(?:印发|发布|公布|发出|作出|通过)[、\s]*")
_NOISE = re.compile(r"[\s，。！？、；：\"'“”‘’（）()《》〈〉丨｜|·\-—]")
_DOCUMENT_MARKERS = (
    "意见",
    "通知",
    "规划",
    "纲要",
    "方案",
    "条例",
    "办法",
    "决定",
    "公报",
    "规则",
    "细则",
    "印发",
    "发布",
)
_MEETING_MARKERS = ("会议", "全会")
# A communiqué headline may start with the person and the verb instead of the
# meeting name ("习近平出席中央经济工作会议并发表重要讲话"), while the wire copy
# of the same meeting leads with the meeting ("中央经济工作会议在北京举行…").
# Slicing at the first meeting marker alone keeps the leading clause, so the two
# dispatches never share an identity and the duplicate stays in the list.
_LEADING_ACTOR_VERB = re.compile(
    r"^.{0,14}?(?:出席|主持召开|主持会议|主持|发表重要讲话|发表讲话|作出重要指示|听取|部署|强调|指出)"
)

_MEETING_DATE = re.compile(
    r"(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日"
    r"\s*(?:上午|下午|晚上|当天)?\s*(?:召开|主持召开|举行|举办|主持)"
)
# Multi-day meetings state a range ("于10月24日至27日在北京举行"); the closing
# day is the event day that carries the communiqué.
_MEETING_DATE_RANGE = re.compile(
    r"(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日至(?:(\d{1,2})月)?(\d{1,2})日"
    r"[^。；\n]{0,12}?(?:召开|主持召开|举行|举办|主持)"
)
_DATELINE = re.compile(r"(?:新华社|新华网)[^\d，。；\s]{0,16}\s*(\d{1,2})月(\d{1,2})日电")
_CHINESE_DATE = re.compile(r"(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日")
_ISO_DATE = re.compile(r"(20\d{2})-(\d{1,2})-(\d{1,2})")
_DOCUMENT_HEADER = re.compile(r"[（(]([^）)]{0,500}?(?:发布|印发|批准)[^）)]{0,200})[）)]")
_FULL_DATE = re.compile(r"(20\d{2})年(\d{1,2})月(\d{1,2})日")


def clean_title(title: str) -> str:
    """Remove site suffixes and common wire-service decorations."""

    if not isinstance(title, str):
        return ""
    text = _SITE_SUFFIX.sub("", title.strip())
    return _DECORATIVE_PREFIX.sub("", text).strip()


def normalized_text(value: str) -> str:
    """Normalize punctuation and whitespace for conservative comparison."""

    return _NOISE.sub("", value).casefold()


def policy_event_signature(title: str) -> tuple[str, str]:
    """Return a stable event kind and signature for a policy title.

    Meeting reports use the text through the first ``会议``/``全会`` marker,
    so a short alert and a long communiqué of the same meeting match while
    different meetings still differ (the occurrence date is compared too).
    Central documents use the document subject from ``《…》`` or the title
    remainder after the issuing bodies; everything else uses the full
    normalized title.
    """

    text = clean_title(title)
    if not text:
        return ("title", "")

    meeting_positions = [text.find(marker) for marker in _MEETING_MARKERS if text.find(marker) >= 0]
    if meeting_positions:
        position = min(meeting_positions)
        head = text[: position + 2]
        stripped = _LEADING_ACTOR_VERB.sub("", head)
        if len(normalized_text(stripped)) >= 6:
            head = stripped
        return ("meeting", normalized_text(head))

    subject = _document_subject(text)
    if subject is not None:
        return ("document", subject)
    return ("title", normalized_text(text))


def _document_subject(text: str) -> str | None:
    if not any(marker in text for marker in _DOCUMENT_MARKERS):
        return None
    bracketed = _BRACKETED_SUBJECT.search(text)
    if bracketed is not None:
        subject = normalized_text(bracketed.group(1))
        return subject if len(subject) >= 6 else None

    stripped = _ISSUER_PREFIX.sub("", text)
    stripped = _DOCUMENT_VERB.sub("", stripped)
    stripped = _ISSUER_PREFIX.sub("", stripped).strip()
    subject = normalized_text(stripped)
    return subject if len(subject) >= 6 else None


def derive_occurred_on(
    title: str,
    content: str,
    published_at: datetime,
) -> date:
    """Derive the meeting/document date, falling back to the publication date.

    For meeting reports the date immediately before ``召开/主持/举行`` wins
    over the wire dateline, so an article published the next morning still
    records the date the meeting actually took place. Documents and other
    policies use the lead dateline, then the first date in the content, then
    the Beijing publication date.
    """

    published = published_at.astimezone(BEIJING)
    published_date = published.date()
    lead = unicodedata.normalize("NFKC", (content or "")[:600])
    cleaned_title = clean_title(title)
    is_meeting = any(marker in cleaned_title for marker in _MEETING_MARKERS)

    if is_meeting:
        single = _MEETING_DATE.search(lead)
        ranged = _MEETING_DATE_RANGE.search(lead)
        dateline = _DATELINE.search(lead)

        dateline_date = None
        if dateline is not None:
            dateline_date = _resolve_date((None, *dateline.groups()), published_date)

        single_date = None
        if single is not None:
            single_date = _resolve_date(single.groups(), published_date)
            # A date inside a range ("10月15日至18日召开") is the closing day of
            # that range, not a separate meeting date.
            if ranged is not None and ranged.start() <= single.start() < ranged.end():
                single_date = None

        # A date mentioned far from the wire dateline belongs to another
        # meeting quoted in the body (e.g. an April meeting mentioned in a
        # September readout), not to this report.
        if single_date is not None and (
            dateline_date is None or abs((single_date - dateline_date).days) <= 7
        ):
            return single_date

        if ranged is not None:
            year, month, _start_day, end_month, end_day = ranged.groups()
            range_end = _resolve_date((year, end_month or month, end_day), published_date)
            # A range ending on/before the dateline is the meeting being
            # reported (a plenum that already closed); a range after the
            # dateline is a future meeting the report announces.
            if range_end is not None and (dateline_date is None or range_end <= dateline_date):
                return range_end

        if dateline_date is not None:
            return dateline_date

    if policy_event_signature(title)[0] == "document":
        resolved = _document_header_date(content, published_date)
        if resolved is not None:
            return resolved

    match = _DATELINE.search(lead)
    if match is not None:
        resolved = _resolve_date((None, *match.groups()), published_date)
        if resolved is not None:
            return resolved

    match = _CHINESE_DATE.search(lead)
    if match is not None and match.group(1) is not None:
        resolved = _resolve_date(match.groups(), published_date)
        if resolved is not None:
            return resolved

    match = _ISO_DATE.search(lead)
    if match is not None:
        resolved = _resolve_date(match.groups(), published_date)
        if resolved is not None:
            return resolved

    if not is_meeting:
        match = _CHINESE_DATE.search(lead)
        if match is not None:
            resolved = _resolve_date(match.groups(), published_date)
            if resolved is not None:
                return resolved

    return published_date


def _document_header_date(content: str, published: date) -> date | None:
    """Choose the latest release date from a document header parenthetical.

    Revised regulations carry the original, revision and latest release dates
    in one header, e.g. ``（2009年…发布 2026年…修订 2026年…发布）``. The
    occurrence date is the latest release, not the first historical date.
    """

    header = _DOCUMENT_HEADER.search((content or "")[:1200])
    if header is None:
        return None
    candidates: list[date] = []
    for match in _FULL_DATE.finditer(header.group(1)):
        resolved = _resolve_date(match.groups(), published)
        if resolved is not None and resolved <= published:
            candidates.append(resolved)
    return max(candidates) if candidates else None


def _resolve_date(groups: tuple[str | None, ...], published: date) -> date | None:
    values = [int(value) if value is not None else None for value in groups]
    if len(values) < 3 or values[1] is None or values[2] is None:
        return None
    year, month, day = values[0], values[1], values[2]
    if year is not None:
        try:
            return date(year, month, day)
        except ValueError:
            return None
    candidates: list[date] = []
    for candidate_year in (published.year - 1, published.year, published.year + 1):
        try:
            candidates.append(date(candidate_year, month, day))
        except ValueError:
            continue
    if not candidates:
        return None
    return min(candidates, key=lambda candidate: abs((candidate - published).days))


__all__ = [
    "BEIJING",
    "clean_title",
    "derive_occurred_on",
    "normalized_text",
    "policy_event_signature",
]
