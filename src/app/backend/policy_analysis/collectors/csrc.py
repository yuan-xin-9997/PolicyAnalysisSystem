"""Discovery and classification for CSRC party committee meeting reports."""

from __future__ import annotations

import re
from datetime import datetime

from policy_analysis.collectors.base import ExtractedArticle
from policy_analysis.collectors.xinhua import (
    BEIJING,
    Classification,
    XinhuaCollector,
    _as_beijing,
    _clean_content,
    _collapsed,
    _strip_site_suffix,
)
from policy_analysis.sources.url_validation import normalized_http_hostname

_DATE_LINE = re.compile(
    r"日期：\s*(20\d{2})-(\d{1,2})-(\d{1,2})"
    r"(?:\s+(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?"
)
_TITLE_WITH_SECTION = re.compile(
    r"当前位置：.*?(?:证监会要闻|时政要闻|新闻发布)\s+(.+?)\s+日期：\s*20\d{2}-\d{1,2}-\d{1,2}",
    re.S,
)
_SITE_SUFFIX = re.compile(r"\s*_中国证券监督管理委员会.*$")
_SOURCE_TOOLBAR = re.compile(r"^\s*来源：.*?【字号：\s*[^】]*】", re.S)
_SOURCE_MARKER = re.compile(r"^\s*来源：\s*(?:中国证监会|证监会)?\s*")
_SHARE_TOOLBAR = re.compile(r"^\s*(?:分享到[:：]|QQ空间|豆瓣网|微信|微博).*?【字号：\s*[^】]*】", re.S)
_FONT_TOOLBAR = re.compile(r"^\s*【字号：\s*[^】]*】", re.S)
_FOOTER_MARKERS = ("链接：", "主办单位：", "版权所有：")
_LEAD_LIMIT = 1000


class CsrcCollector(XinhuaCollector):
    """Xinhua collector variant for the CSRC website's party meeting pages."""

    def canonicalize(self, url: str) -> str:
        canonical = super().canonicalize(url)
        if canonical.startswith("http://"):
            canonical = "https://" + canonical[7:]
        return canonical

    def classify(
        self,
        url: str,
        article: ExtractedArticle,
        cutoff: datetime,
    ) -> Classification:
        canonical = self.canonicalize(url)
        host = normalized_http_hostname(canonical)
        title, published_at = _title_and_date(article.content)
        if not title:
            title = _collapsed(_strip_site_suffix(article.title))
        content = _clean_csrc_content(article.content)
        lead = content[:_LEAD_LIMIT]
        cutoff_at = _as_beijing(cutoff)

        if host not in self.allowed_domains:
            reason = "DOMAIN_NOT_ALLOWED"
        elif not any(keyword in title for keyword in self.include_keywords):
            reason = "TITLE_NOT_MATCHED"
        elif any(keyword in title for keyword in self.exclude_keywords):
            reason = "EXCLUDED_KEYWORD"
        elif not any(keyword in lead for keyword in self.include_keywords):
            reason = "LEAD_NOT_MATCHED"
        elif not (_is_official_source(article.content) or host in self.allowed_domains):
            reason = "SOURCE_NOT_OFFICIAL"
        elif published_at is None:
            reason = "PUBLISHED_AT_MISSING"
        elif published_at < cutoff_at:
            reason = "OUTSIDE_WINDOW"
        elif len(content) < self.minimum_content_chars:
            reason = "CONTENT_TOO_SHORT"
        else:
            reason = "ACCEPTED"

        return Classification(
            accepted=reason == "ACCEPTED",
            reason_code=reason,
            canonical_url=canonical,
            title=title,
            content=content,
            publisher="中国证监会",
            published_at=published_at,
            artifact_id=article.artifact_id,
        )


def _title_and_date(content: str) -> tuple[str, datetime | None]:
    text = content or ""
    title = ""
    match = _TITLE_WITH_SECTION.search(text)
    if match is not None:
        title = match.group(1).strip()
    date_match = _DATE_LINE.search(text)
    if not title and date_match is not None:
        prefix = text[: date_match.start()]
        for marker in ("证监会要闻", "时政要闻", "新闻发布"):
            if marker in prefix:
                prefix = prefix.rsplit(marker, 1)[-1]
                break
        title = prefix.strip(" >|_")
    title = _SITE_SUFFIX.sub("", title).strip()
    title = _collapsed(title)
    if date_match is None:
        return title, None
    parts = [int(value) if value is not None else 0 for value in date_match.groups()]
    try:
        published = datetime(
            parts[0],
            parts[1],
            parts[2],
            parts[3],
            parts[4],
            parts[5],
            tzinfo=BEIJING,
        )
    except ValueError:
        return title, None
    return title, published


def _clean_csrc_content(content: str) -> str:
    text = content or ""
    date_match = _DATE_LINE.search(text)
    if date_match is not None:
        text = text[date_match.end() :]
    text = _SOURCE_MARKER.sub("", text, count=1)
    text = _SOURCE_TOOLBAR.sub("", text, count=1)
    text = _SHARE_TOOLBAR.sub("", text, count=1)
    text = _FONT_TOOLBAR.sub("", text, count=1)
    for marker in _FOOTER_MARKERS:
        if marker in text:
            text = text.split(marker, 1)[0]
    return _clean_content(text)


def _is_official_source(content: str) -> bool:
    return bool(
        re.search(r"来源：\s*(?:中国证监会|证监会)", content or "")
        or "中国证券监督管理委员会" in (content or "")
    )


__all__ = ["CsrcCollector"]
