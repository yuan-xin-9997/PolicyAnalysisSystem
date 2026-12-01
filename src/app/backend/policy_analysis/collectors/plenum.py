"""Read the article body and date from official plenary-session archive layouts."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time
from html.parser import HTMLParser
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from policy_analysis.collectors.base import ExtractedArticle
from policy_analysis.collectors.encoding import has_corrupted_text
from policy_analysis.collectors.xinhua import Classification

_TITLE = re.compile(
    r"(?:中国共产党|中共)第(?:十六|十七|十八|十九|二十)届中央委员会第[一二三四五六七]次全体会议公报"
)
_DATE = re.compile(r"(20\d{2})\s*[-年]\s*(\d{1,2})\s*[-月]\s*(\d{1,2})\s*日?")
_CLOCK = re.compile(r"^\s*(\d\d?):(\d\d)(?::(\d\d))?")
# The communiqué itself is dated in a parenthetical line such as
# "（2008年10月12日中国共产党第十七届中央委员会第三次全体会议通过）".
# That date is the event date, which can differ from the page's republication
# timestamp by days or years on archive mirrors.
_COMMUNIQUE_DATE = re.compile(
    r"[（(]\s*(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日[^）)]{0,120}?通过[^）)]*[）)]"
)
_VOID = frozenset(
    (
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    )
)
_BLOCK = frozenset(("address", "br", "div", "h1", "h2", "li", "p", "td", "tr"))
_SKIP = frozenset(("script", "style", "noscript", "nav", "footer"))
_BODY_IDS = frozenset(
    (
        "zoom",
        "wbcpc_l_mainbody",
        "detail",
        "font_area",
        "artibody",
        "rm_txt_zw",
        "zoomcon",
        "news_body_txt_a",
    )
)
_BODY_CLASSES = frozenset(
    (
        "article-content",
        "article_content",
        "custom_unionstyle",
        "detail_content",
        "gjwen",
        "hei12",
        "moe-detail-box",
        "show_text",
        "text_show",
        "word",
        "content",
        "trs_editor",
    )
)
_BODY_TRAIL = re.compile(r"^(?:相关阅读|责任编辑[:：]|编辑[:：]|人民网版权所有|共产党员网 版权所有)")
_TEASER_LINK = re.compile(r"\[\s*(?:查看)?详情\s*\]")
_BEIJING = ZoneInfo("Asia/Shanghai")


@dataclass(slots=True)
class _Scope:
    priority: int
    parts: list[str] = field(default_factory=list)


class _ArchiveMarkup(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.metadata: list[str] = []
        self.scopes: list[_Scope] = []
        self._active: list[_Scope] = []
        self._stack: list[tuple[str, _Scope | None]] = []
        self._skip_depth = 0
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        if tag in _BLOCK:
            self._write("\n")
        if tag == "meta":
            name = values.get("name", values.get("property", "")).casefold()
            if name in {"publishdate", "article:published_time", "pubdate", "source"}:
                self.metadata.append(values.get("content", ""))
        if tag in _VOID:
            return
        scope = None
        if tag in _SKIP:
            self._skip_depth += 1
        elif not self._skip_depth:
            identity = values.get("id", "").casefold()
            classes = set(values.get("class", "").casefold().split())
            if identity in _BODY_IDS or classes & _BODY_CLASSES:
                scope = _Scope(2)
            elif tag == "td" and not attrs:
                scope = _Scope(1)
            if scope is not None:
                self.scopes.append(scope)
                self._active.append(scope)
        self._stack.append((tag, scope))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCK:
            self._write("\n")
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                for opened, scope in reversed(self._stack[index:]):
                    if scope is not None:
                        self._active.pop()
                    if opened in _SKIP:
                        self._skip_depth -= 1
                del self._stack[index:]
                break

    def handle_data(self, data: str) -> None:
        self._write(data)

    def _write(self, data: str) -> None:
        if self._skip_depth:
            return
        self.text.append(data)
        for scope in self._active:
            scope.parts.append(data)


def _comparable(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).replace("中共第", "中国共产党第")


def _body_text(parts: list[str]) -> str:
    lines = []
    for raw_line in "".join(parts).splitlines():
        line = " ".join(raw_line.split()).strip()
        if not line:
            continue
        if _BODY_TRAIL.match(line):
            break
        lines.append(line)
    return "\n".join(lines)


def _communique_date(text: str) -> date | None:
    match = _COMMUNIQUE_DATE.search(unicodedata.normalize("NFKC", text))
    if match is None:
        return None
    try:
        return date(*(int(value) for value in match.groups()))
    except ValueError:
        return None


def _publication(
    source: str,
    metadata: list[str],
    body: str,
    expected: date,
) -> datetime | None:
    normalized_source = unicodedata.normalize("NFKC", source)
    declared = _communique_date(body) or _communique_date(normalized_source)
    if declared is not None and declared != expected:
        return datetime.combine(declared, time(), _BEIJING)
    for text in (*metadata, source, body[:500]):
        normalized = unicodedata.normalize("NFKC", text)
        for found in _DATE.finditer(normalized):
            if tuple(map(int, found.groups())) != (expected.year, expected.month, expected.day):
                continue
            clock = _CLOCK.match(normalized[found.end() :])
            if clock is not None:
                try:
                    return datetime.combine(
                        expected, time(*(int(value or 0) for value in clock.groups())), _BEIJING
                    )
                except ValueError:
                    continue
    if declared is not None or any(
        tuple(map(int, found.groups())) == (expected.year, expected.month, expected.day)
        for text in (*metadata, body[:500], source)
        for found in _DATE.finditer(unicodedata.normalize("NFKC", text))
    ):
        return datetime.combine(expected, time(), _BEIJING)
    return None


def classify_packaged_plenum(
    html: str,
    article: ExtractedArticle,
    url: str,
    expected_title: str,
    expected_date: date,
    minimum_chars: int,
) -> Classification:
    """Validate independently extracted identity before returning a full archive body."""
    parser = _ArchiveMarkup()
    parser.feed(html)
    parser.close()
    raw_text = "".join(parser.text)
    expected = _comparable(expected_title)
    meeting = expected.removesuffix("公报")
    observed_titles = {_comparable(match.group()) for match in _TITLE.finditer(_comparable(raw_text))}
    bodies = []
    for scope in parser.scopes:
        body = _body_text(scope.parts)
        if (
            len(body) >= minimum_chars
            and meeting in _comparable(body[:500])
            and not has_corrupted_text(body)
            and _TEASER_LINK.search(unicodedata.normalize("NFKC", body)) is None
        ):
            # Prefer a content container, then the most complete article copy.
            bodies.append((scope.priority, len(body), body))
    body = max(bodies, default=(0, 0, ""))[2]
    published_at = _publication(raw_text, parser.metadata, body, expected_date)

    if expected not in observed_titles:
        reason = "TITLE_NOT_MATCHED"
    elif not body:
        reason = "PLENUM_BODY_UNAVAILABLE"
    elif published_at is None:
        reason = "PUBLISHED_AT_MISSING"
    else:
        reason = "ACCEPTED"

    agencies = ("新华社", "新华网")
    if any(term in raw_text or any(term in meta for meta in parser.metadata) for term in agencies):
        publisher = "新华社"
    else:
        host = urlsplit(url).hostname
        publisher = {
            "cpc.people.com.cn": "人民网",
            "www.ccphistory.org.cn": "上海党史网",
            "www.12371.cn": "共产党员网",
            "news.12371.cn": "共产党员网",
            "fuwu.12371.cn": "共产党员网",
            "kp.china-embassy.gov.cn": "中国驻朝鲜大使馆",
            "www.moe.gov.cn": "教育部",
            "www.wzdj.gov.cn": "温州党建网",
        }.get(host, "官方发布机构")

    return Classification(
        accepted=reason == "ACCEPTED",
        reason_code=reason,
        canonical_url=url,
        title=expected_title,
        content=body,
        publisher=publisher,
        published_at=published_at,
        artifact_id=article.artifact_id,
    )
