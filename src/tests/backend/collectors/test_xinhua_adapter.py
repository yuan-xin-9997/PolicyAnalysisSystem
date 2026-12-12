from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from policy_analysis.collectors.base import DiscoveredLink, ExtractedArticle
from policy_analysis.collectors.xinhua import (
    XinhuaCollector,
    _clean_content,
    extract_paragraphs,
    strip_site_suffix,
)

FIXTURES = Path(__file__).with_name("fixtures")
INCLUDE = ("中共中央政治局召开会议",)
BEIJING_OFFSET_SECONDS = 8 * 60 * 60
CURRENT_ARTICLE_URL = "https://www.news.cn/politics/leaders/20260227/a8b27b1b8c7442be9678ff6e530cdd18/c.html"
VIDEO_ARTICLE_URL = "https://www.news.cn/20260130/e9daba7d39a040b2b52eb85cc1bf894a/c.html"


def _load_fixture(name: str) -> ExtractedArticle:
    payload: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert {"request_id", "adapter", "adapter_version", "artifact_id", "data"} <= payload.keys()
    assert payload["adapter"] == "generic.article"
    data = payload["data"]
    assert isinstance(data, dict)
    assert {"title", "content", "author", "date"} <= data.keys()
    return ExtractedArticle(
        request_id=payload["request_id"],
        artifact_id=payload["artifact_id"],
        title=data["title"],
        content=data["content"],
        author=data["author"],
        published_hint=data["date"],
    )


def _collector(*, minimum_content_chars: int = 80) -> XinhuaCollector:
    return XinhuaCollector(
        allowed_domains={
            "news.cn",
            "www.news.cn",
            "xinhuanet.com",
            "www.xinhuanet.com",
            "chinanews.com",
            "www.chinanews.com",
        },
        include_keywords=INCLUDE,
        exclude_keywords=("视频",),
        minimum_content_chars=minimum_content_chars,
    )


def _article(**changes: str) -> ExtractedArticle:
    content = (
        "新华社北京7月30日电 中共中央政治局召开会议。"
        "会议分析研究当前形势，并审议有关文件。"
        "会议还研究了其他事项，并对下一阶段工作作出明确部署。"
        "这是为适配器判定保留的简短测试文本，不包含公开报道全文。"
    )
    values = {
        "title": "中共中央政治局召开会议 中共中央总书记习近平主持会议",
        "content": content,
        "author": "新华网",
        "published_hint": "2026-07-30T14:00:00+08:00",
    }
    values.update(changes)
    return replace(_load_fixture("xinhua_current_article.json"), **values)


def test_contract_fixtures_map_to_real_extracted_articles_and_ignore_unknown_fields() -> None:
    old = _load_fixture("xinhua_old_article.json")
    current = _load_fixture("xinhua_current_article.json")
    video = _load_fixture("xinhua_video_article.json")

    assert (old.artifact_id, current.artifact_id, video.artifact_id) == (
        "test-xinhua-old-artifact",
        "test-xinhua-current-artifact",
        "test-xinhua-video-artifact",
    )
    assert all(isinstance(article, ExtractedArticle) for article in (old, current, video))


def test_accepts_old_and_current_official_articles_and_rejects_video_only_article() -> None:
    collector = _collector()
    cutoff = datetime(2021, 7, 31, tzinfo=UTC)

    old = collector.classify(
        "https://WWW.NEWS.CN:443/2021-10/18/c_1127969449.htm?utm_source=test#top",
        _load_fixture("xinhua_old_article.json"),
        cutoff,
    )
    current = collector.classify(
        CURRENT_ARTICLE_URL,
        _load_fixture("xinhua_current_article.json"),
        cutoff,
    )
    video = collector.classify(
        VIDEO_ARTICLE_URL,
        _load_fixture("xinhua_video_article.json"),
        cutoff,
    )

    assert old.accepted is True
    assert old.reason_code == "ACCEPTED"
    assert old.canonical_url == "https://www.news.cn/2021-10/18/c_1127969449.htm"
    assert old.published_at == datetime(2021, 10, 18, 15, 3, 24, tzinfo=old.published_at.tzinfo)
    assert current.accepted is True
    assert current.canonical_url == CURRENT_ARTICLE_URL
    assert current.published_at == datetime(2026, 2, 27, 13, 27, 37, tzinfo=current.published_at.tzinfo)
    assert video.accepted is False
    assert video.reason_code == "VIDEO_ONLY"


def test_canonicalize_removes_only_tracking_data_and_is_idempotent() -> None:
    collector = _collector()
    original = (
        "HTTPS://WWW.News.CN:443/path/to/c.html?utm_source=x&A=1&a=2&FROM=feed&empty=&spm=s"
        "&article_id=7#section"
    )

    canonical = collector.canonicalize(original)

    assert canonical == "https://www.news.cn/path/to/c.html?A=1&a=2&empty=&article_id=7"
    assert collector.canonicalize(canonical) == canonical
    assert collector.canonicalize("http://news.cn:80") == "http://news.cn/"
    assert collector.canonicalize("https://news.cn:8443/a") == "https://news.cn:8443/a"
    assert collector.canonicalize("http://www.xinhuanet.com/a") == "http://www.xinhuanet.com/a"


@pytest.mark.parametrize(
    "url",
    [
        "ftp://www.news.cn/private?token=secret",
        "https://user:password@www.news.cn/private",
        "https://www.news.cn\\@evil.test/private",
        "https://www.news.cn/a\x00b",
        "https://www.news.cn:bad/private",
        "https://\ud800.news.cn/private",
        "https:///missing-host",
    ],
)
def test_canonicalize_rejects_unsafe_urls_with_one_sanitized_error(url: str) -> None:
    with pytest.raises(ValueError) as caught:
        _collector().canonicalize(url)

    assert str(caught.value) == "URL_INVALID"
    assert "secret" not in str(caught.value)
    assert "password" not in str(caught.value)


def test_rss_discovery_resolves_filters_deduplicates_and_preserves_first_order() -> None:
    xml = """<?xml version="1.0"?>
    <rss><channel>
      <item><title> 中共中央政治局召开会议 </title>
        <link>https://WWW.NEWS.CN:443/2021-10/18/a.htm?utm_source=rss</link></item>
      <item><title>中共中央政治局召开会议 重复项</title>
        <link>https://www.news.cn/2021-10/18/a.htm#again</link></item>
      <item><title>中共中央政治局召开会议 当前稿</title>
        <link>../20260227/id/c.html?article_id=2&amp;spm=feed</link></item>
      <item><title>中共中央政治局召开会议 视频</title>
        <link>https://www.news.cn/video/c.html</link></item>
      <item><title>中共中央政治局召开会议 跨域</title>
        <link>https://evil.test/a</link></item>
      <item><title>无关标题</title><link>https://www.news.cn/unrelated</link></item>
      <item><title></title><link>https://www.news.cn/empty-title</link></item>
      <item><title>中共中央政治局召开会议</title><link>javascript:alert(1)</link></item>
    </channel></rss>"""
    origin = "https://www.news.cn/politics/index.html"

    assert _collector().discover_from_rss(xml, origin) == [
        DiscoveredLink(
            "https://www.news.cn/2021-10/18/a.htm",
            "中共中央政治局召开会议",
            origin,
        ),
        DiscoveredLink(
            "https://www.news.cn/20260227/id/c.html?article_id=2",
            "中共中央政治局召开会议 当前稿",
            origin,
        ),
    ]


@pytest.mark.parametrize(
    "xml",
    [
        "<rss><channel><item></rss>",
        '<!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><rss><channel>&xxe;</channel></rss>',
    ],
)
def test_rss_discovery_rejects_malformed_or_entity_xml_with_stable_error(xml: str) -> None:
    with pytest.raises(ValueError) as caught:
        _collector().discover_from_rss(xml, "https://www.news.cn/index.html")

    assert str(caught.value) == "RSS_INVALID"
    assert xml not in str(caught.value)


def test_link_discovery_handles_relative_absolute_and_dirty_items_without_leaking_errors() -> None:
    origin = "https://www.news.cn/politics/index.html"
    links: list[Any] = [
        {
            "href": "/20260227/id/c.html?utm_medium=column",
            "text": " 中共中央政治局召开会议   重要稿 ",
        },
        {"href": "https://www.news.cn/20260227/id/c.html#dup", "text": "中共中央政治局召开会议"},
        {"href": "//www.news.cn/20260301/id/c.html#top", "text": "中共中央政治局召开会议 同域稿"},
        {"href": "//evil.test/c.html", "text": "中共中央政治局召开会议"},
        {"href": "#section", "text": "中共中央政治局召开会议 栏目锚点"},
        {"href": "?page=2", "text": "中共中央政治局召开会议 栏目翻页"},
        {"href": "javascript:alert(1)", "text": "中共中央政治局召开会议"},
        {"href": "https://www.news.cn/video", "text": "中共中央政治局召开会议 视频"},
        {"href": "https://evil.test/a", "text": "中共中央政治局召开会议"},
        {"href": "https://www.news.cn:bad/a", "text": "中共中央政治局召开会议 坏端口"},
        {"href": None, "text": "中共中央政治局召开会议"},
        {"href": "https://www.news.cn/no-text", "text": None},
        {"text": "中共中央政治局召开会议"},
        None,
    ]

    assert _collector().discover_from_links(links, origin) == [
        DiscoveredLink(
            "https://www.news.cn/20260227/id/c.html",
            "中共中央政治局召开会议 重要稿",
            origin,
        ),
        DiscoveredLink(
            "https://www.news.cn/20260301/id/c.html",
            "中共中央政治局召开会议 同域稿",
            origin,
        ),
    ]
    assert (
        _collector().discover_from_links(
            [{"href": "/relative", "text": "中共中央政治局召开会议"}],
            "not-a-valid-origin",
        )
        == []
    )


@pytest.mark.parametrize(
    ("expected_reason", "url", "article", "cutoff"),
    [
        (
            "DOMAIN_NOT_ALLOWED",
            "https://example.test/20260730/a.html",
            _article(),
            datetime(2021, 1, 1, tzinfo=UTC),
        ),
        (
            "TITLE_NOT_MATCHED",
            "https://www.news.cn/20260730/a.html",
            _article(title="其他会议 视频"),
            datetime(2021, 1, 1, tzinfo=UTC),
        ),
        (
            "EXCLUDED_KEYWORD",
            "https://www.news.cn/20260730/a.html",
            _article(title="中共中央政治局召开会议 视频"),
            datetime(2021, 1, 1, tzinfo=UTC),
        ),
        (
            "VIDEO_ONLY",
            "https://www.news.cn/20260730/a.html",
            _article(content="编导：测试人员 新华社音视频部制作"),
            datetime(2021, 1, 1, tzinfo=UTC),
        ),
        (
            "LEAD_NOT_MATCHED",
            "https://www.news.cn/20260730/a.html",
            _article(content=("无关内容。" * 220) + "中共中央政治局召开会议。来源：新华网"),
            datetime(2021, 1, 1, tzinfo=UTC),
        ),
        (
            "SOURCE_NOT_OFFICIAL",
            "https://www.chinanews.com/20260730/a.html",
            _article(
                content="中共中央政治局召开会议。" + ("会议研究有关工作。" * 20),
                author="",
            ),
            datetime(2021, 1, 1, tzinfo=UTC),
        ),
        (
            "PUBLISHED_AT_MISSING",
            "https://www.news.cn/politics/a.html",
            _article(published_hint="", content="新华社北京电 中共中央政治局召开会议。" + ("内容。" * 30)),
            datetime(2021, 1, 1, tzinfo=UTC),
        ),
        (
            "OUTSIDE_WINDOW",
            "https://www.news.cn/20200730/a.html",
            _article(published_hint="2020-07-30T14:00:00+08:00"),
            datetime(2021, 1, 1, tzinfo=UTC),
        ),
        (
            "CONTENT_TOO_SHORT",
            "https://www.news.cn/20260730/a.html",
            _article(content="新华社北京电 中共中央政治局召开会议。"),
            datetime(2021, 1, 1, tzinfo=UTC),
        ),
    ],
)
def test_classification_rejection_reasons_are_stable_and_keep_context(
    expected_reason: str,
    url: str,
    article: ExtractedArticle,
    cutoff: datetime,
) -> None:
    result = _collector().classify(url, article, cutoff)

    assert result.accepted is False
    assert result.reason_code == expected_reason
    assert result.canonical_url
    assert result.title == article.title
    assert result.content == _clean_content(article.content)
    assert result.artifact_id == article.artifact_id


@pytest.mark.parametrize(
    ("expected_reason", "url", "article", "cutoff"),
    [
        pytest.param(
            "DOMAIN_NOT_ALLOWED",
            "https://outside.test/20260730/a.html",
            _article(title="无关标题"),
            datetime(2020, 1, 1, tzinfo=UTC),
            id="domain-before-title",
        ),
        pytest.param(
            "TITLE_NOT_MATCHED",
            "https://www.news.cn/20260730/a.html",
            _article(title="无关标题 视频"),
            datetime(2020, 1, 1, tzinfo=UTC),
            id="title-before-excluded",
        ),
        pytest.param(
            "EXCLUDED_KEYWORD",
            "https://www.news.cn/20260730/a.html",
            _article(
                title="中共中央政治局召开会议 视频",
                content="新华社北京电 中共中央政治局召开会议。编导：测试人员 新华社音视频部制作",
            ),
            datetime(2020, 1, 1, tzinfo=UTC),
            id="excluded-before-video",
        ),
        pytest.param(
            "VIDEO_ONLY",
            "https://www.news.cn/20260730/a.html",
            _article(content="编导：测试人员 新华社音视频部制作"),
            datetime(2020, 1, 1, tzinfo=UTC),
            id="video-before-lead",
        ),
        pytest.param(
            "LEAD_NOT_MATCHED",
            "https://www.news.cn/20260730/a.html",
            _article(content="无关内容。" * 30, author=""),
            datetime(2020, 1, 1, tzinfo=UTC),
            id="lead-before-source",
        ),
        pytest.param(
            "SOURCE_NOT_OFFICIAL",
            "https://www.chinanews.com/politics/a.html",
            _article(
                content="中共中央政治局召开会议。" + ("会议内容。" * 20),
                author="",
                published_hint="",
            ),
            datetime(2020, 1, 1, tzinfo=UTC),
            id="source-before-published-missing",
        ),
        pytest.param(
            "PUBLISHED_AT_MISSING",
            "https://www.news.cn/politics/a.html",
            _article(
                content="中共中央政治局召开会议。",
                author="新华网",
                published_hint="",
            ),
            datetime(2020, 1, 1, tzinfo=UTC),
            id="published-missing-before-content-short",
        ),
        pytest.param(
            "OUTSIDE_WINDOW",
            "https://www.news.cn/20200730/a.html",
            _article(
                content="中共中央政治局召开会议。",
                author="新华网",
                published_hint="2020-07-30T14:00:00+08:00",
            ),
            datetime(2021, 1, 1, tzinfo=UTC),
            id="outside-window-before-content-short",
        ),
    ],
)
def test_classification_uses_documented_reason_priority_when_adjacent_conditions_both_fail(
    expected_reason: str,
    url: str,
    article: ExtractedArticle,
    cutoff: datetime,
) -> None:
    assert _collector().classify(url, article, cutoff).reason_code == expected_reason


@pytest.mark.parametrize(
    ("published_hint", "content", "url", "expected"),
    [
        (
            "2026-07-30T01:02:03Z",
            "2025-01-02 03:04:05 新华社北京电 中共中央政治局召开会议。" + ("内容。" * 30),
            "https://www.news.cn/20240101/a.html",
            datetime(2026, 7, 30, 9, 2, 3),
        ),
        (
            "not-a-date",
            "2025年1月2日 新华社北京电 中共中央政治局召开会议。" + ("内容。" * 30),
            "https://www.news.cn/20240101/a.html",
            datetime(2025, 1, 2),
        ),
        (
            "not-a-date",
            "发布时间：2025-01-02T23:04:05-05:00 新华社北京电 中共中央政治局召开会议。" + ("内容。" * 30),
            "https://www.news.cn/20240101/a.html",
            datetime(2025, 1, 3, 12, 4, 5),
        ),
        (
            "2026-02-30 12:00:00",
            "2025-02-30 新华社北京电 中共中央政治局召开会议。" + ("内容。" * 30),
            "https://www.news.cn/20240131/a.html",
            datetime(2024, 1, 31),
        ),
        (
            "",
            "新华社北京7月30日电 中共中央政治局召开会议。" + ("内容。" * 30),
            "https://www.news.cn/2021-10/18/a.html",
            datetime(2021, 10, 18),
        ),
    ],
)
def test_published_time_uses_hint_then_full_body_date_then_url(
    published_hint: str,
    content: str,
    url: str,
    expected: datetime,
) -> None:
    result = _collector().classify(
        url,
        _article(published_hint=published_hint, content=content),
        datetime(2020, 1, 1),
    )

    assert result.accepted is True
    assert result.published_at is not None
    assert result.published_at.tzinfo is not None
    assert result.published_at.utcoffset().total_seconds() == BEIJING_OFFSET_SECONDS
    assert result.published_at.replace(tzinfo=None) == expected


def test_body_date_selection_uses_earliest_valid_text_match_across_supported_formats() -> None:
    article = _article(
        published_hint="",
        content=(
            "2020年1月1日 新华社北京电 中共中央政治局召开会议。"
            "这是达到正文长度要求的会议文字通报测试内容。"
            "后文引用另一时间 2026-07-30T01:02:03Z，但不得覆盖开头日期。"
        ),
    )

    result = _collector().classify(
        "https://www.news.cn/politics/a.html",
        article,
        datetime(2021, 1, 1, tzinfo=UTC),
    )

    assert result.reason_code == "OUTSIDE_WINDOW"
    assert result.published_at == datetime(2020, 1, 1, tzinfo=result.published_at.tzinfo)


def test_cutoff_is_inclusive_and_naive_values_are_interpreted_as_beijing_time() -> None:
    article = _article(published_hint="2026-07-30 14:00:00")

    result = _collector().classify(
        "https://www.news.cn/20260730/a.html",
        article,
        datetime(2026, 7, 30, 14, 0, 0),
    )

    assert result.accepted is True
    assert result.published_at is not None
    assert result.published_at.utcoffset().total_seconds() == BEIJING_OFFSET_SECONDS


def test_author_and_source_marker_set_publisher_but_incidental_tail_lead_does_not_match() -> None:
    collector = _collector()
    by_author = collector.classify(
        "https://www.news.cn/20260730/a.html",
        _article(
            author="新华社",
            content="中共中央政治局召开会议。" + ("会议内容。" * 20),
        ),
        datetime(2020, 1, 1, tzinfo=UTC),
    )
    by_marker = collector.classify(
        "https://www.news.cn/20260730/b.html",
        _article(
            author="",
            content="来源：新华社 中共中央政治局召开会议。" + ("会议内容。" * 20),
        ),
        datetime(2020, 1, 1, tzinfo=UTC),
    )
    incidental_tail = collector.classify(
        "https://www.news.cn/20260730/c.html",
        _article(content=("其他报道。" * 220) + "新华社北京电 中共中央政治局召开会议。"),
        datetime(2020, 1, 1, tzinfo=UTC),
    )

    assert by_author.accepted is True
    assert by_author.publisher == "新华社"
    assert by_marker.accepted is True
    assert by_marker.publisher == "新华社"
    assert incidental_tail.reason_code == "LEAD_NOT_MATCHED"


def test_archive_page_without_author_falls_back_to_domain_publisher() -> None:
    collector = _collector()
    body = "中共中央政治局召开会议。" + ("会议内容。" * 30)
    cases = (
        ("https://www.xinhuanet.com/politics/leaders/2018-04/02/c_1.htm", "新华社"),
        ("https://www.news.cn/politics/leaders/2019-04/22/c_2.htm", "新华社"),
        ("https://cpc.people.com.cn/n1/2020/1031/c64094-1.html", "人民网"),
        ("http://www.npc.gov.cn/zgrdw/npc/wbgwyz/hyhd/2006-12/08/content_354845.htm", "中国人大网"),
        ("https://www.12371.cn/2020/12/31/ARTI1.shtml", "共产党员网"),
        ("https://www.gov.cn/guowuyuan/2020-12/31/content_1.htm", "中国政府网"),
    )

    for url, expected in cases:
        result = collector.classify(
            url,
            _article(author="", content=body),
            datetime(2020, 1, 1, tzinfo=UTC),
        )
        assert result.publisher == expected, url


def test_source_line_with_blank_after_colon_sets_publisher() -> None:
    collector = _collector()
    body = "新华社北京12月15日电 中央经济工作会议在北京举行。" + ("会议内容。" * 30)
    cases = (
        ("来源： 人民日报;2011-12-15 08:49:52", "人民日报"),
        ("来源：新华社", "新华社"),
        ("来源: 人民网", "人民网"),
    )

    for source_line, expected in cases:
        result = collector.classify(
            "http://www.npc.gov.cn/zgrdw/npc/xinwen/syxw/2011-12/15/content_1682023.htm",
            _article(author="", content=f"{source_line} {body}"),
            datetime(2020, 1, 1, tzinfo=UTC),
        )
        assert result.publisher == expected, source_line


def test_long_text_mentioning_video_is_not_treated_as_video_only() -> None:
    article = _article(
        content="新华社北京电 中共中央政治局召开会议。会议播放了视频材料。" + ("会议内容。" * 30)
    )

    result = _collector().classify(
        "https://www.news.cn/20260730/a.html",
        article,
        datetime(2020, 1, 1, tzinfo=UTC),
    )

    assert result.accepted is True


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"allowed_domains": set()}, "ALLOWED_DOMAINS_INVALID"),
        ({"allowed_domains": {"bad_domain.example"}}, "ALLOWED_DOMAINS_INVALID"),
        ({"include_keywords": ()}, "INCLUDE_KEYWORDS_INVALID"),
        ({"include_keywords": ("",)}, "KEYWORD_INVALID"),
        ({"exclude_keywords": ("   ",)}, "KEYWORD_INVALID"),
        ({"minimum_content_chars": True}, "MINIMUM_CONTENT_CHARS_INVALID"),
        ({"minimum_content_chars": 0}, "MINIMUM_CONTENT_CHARS_INVALID"),
        ({"minimum_content_chars": 2.5}, "MINIMUM_CONTENT_CHARS_INVALID"),
    ],
)
def test_constructor_rejects_invalid_direct_calls_with_sanitized_errors(
    changes: dict[str, object], expected: str
) -> None:
    kwargs: dict[str, object] = {
        "allowed_domains": {"www.news.cn"},
        "include_keywords": INCLUDE,
        "exclude_keywords": ("视频",),
        "minimum_content_chars": 80,
    }
    kwargs.update(changes)

    with pytest.raises(ValueError) as caught:
        XinhuaCollector(**kwargs)  # type: ignore[arg-type]

    assert str(caught.value) == expected
    assert "bad_domain" not in str(caught.value)


def test_constructor_copies_and_normalizes_mutable_configuration() -> None:
    domains = {"WWW.NEWS.CN."}
    collector = XinhuaCollector(domains, INCLUDE, (" 视频 ",), 80)
    domains.clear()

    assert collector.allowed_domains == frozenset({"www.news.cn"})
    assert collector.include_keywords == INCLUDE
    assert collector.exclude_keywords == ("视频",)
    assert (
        collector.classify(
            "https://www.news.cn/20260730/a.html",
            _article(),
            datetime(2020, 1, 1, tzinfo=UTC),
        ).accepted
        is True
    )


def test_clean_strips_inline_breadcrumb_timestamp_and_source_header() -> None:
    content = (
        "新华网 > 时政 > 正文 2026 07/30 14:36:12 来源：新华网 "
        "新华社北京7月30日电 中共中央政治局召开会议。会议分析研究当前经济形势。"
    )

    assert _clean_content(content) == (
        "新华社北京7月30日电 中共中央政治局召开会议。会议分析研究当前经济形势。"
    )


def test_clean_strips_header_on_its_own_line() -> None:
    content = (
        "新华网 > 时政 > 正文 2026 07/30 14:36:12 来源：新华网\n新华社北京7月30日电 中共中央政治局召开会议。"
    )

    assert _clean_content(content) == "新华社北京7月30日电 中共中央政治局召开会议。"


def test_clean_strips_header_after_leading_blank_line() -> None:
    content = (
        "\n新华网 > 时政 > 正文 2026 07/30 14:36:12 来源：新华网\n"
        "新华社北京7月30日电 中共中央政治局召开会议。"
    )

    assert _clean_content(content) == "新华社北京7月30日电 中共中央政治局召开会议。"


def test_clean_strips_inline_header_after_leading_blank_line() -> None:
    content = (
        "\n新华网 > 时政 > 正文 2026 07/30 14:36:12 来源：新华网 新华社北京7月30日电 中共中央政治局召开会议。"
    )

    assert _clean_content(content) == "新华社北京7月30日电 中共中央政治局召开会议。"


def test_clean_strips_read_next_footer_block() -> None:
    content = (
        "新华社北京7月30日电 中共中央政治局召开会议。\n"
        "阅读下一篇： 37 中共中央政治局召开会议 决定召开二十届五中全会 "
        "分析研究当前经济形势和经济工作"
    )

    assert _clean_content(content) == "新华社北京7月30日电 中共中央政治局召开会议。"


def test_clean_preserves_body_paragraph_separation() -> None:
    content = (
        "新华社北京7月30日电 中共中央政治局召开会议。\n\n"
        "会议分析研究当前经济形势。\n\n\n"
        "会议还研究了其他事项。"
    )

    assert _clean_content(content) == (
        "新华社北京7月30日电 中共中央政治局召开会议。\n\n会议分析研究当前经济形势。\n\n会议还研究了其他事项。"
    )


def test_clean_leaves_undecorated_body_unchanged() -> None:
    content = "新华社北京7月30日电 中共中央政治局召开会议。会议分析研究当前形势。"

    assert _clean_content(content) == content


def test_clean_preserves_body_leading_date_without_source_marker() -> None:
    content = "2025年1月2日 新华社北京电 中共中央政治局召开会议。" + "内容。" * 5

    assert _clean_content(content) == content


def test_classify_returns_cleaned_content_for_accepted_article() -> None:
    collector = _collector()
    article = _article(
        content=(
            "2026年7月30日 14:36:12 来源：新华网 "
            "新华社北京7月30日电 中共中央政治局召开会议。"
            + "会议部署。" * 30
            + "\n阅读下一篇： 37 其他推荐标题"
        )
    )

    result = collector.classify(
        "https://www.news.cn/20260730/a.html",
        article,
        datetime(2020, 1, 1, tzinfo=UTC),
    )

    assert result.accepted is True
    assert result.content.startswith("新华社北京7月30日电 中共中央政治局召开会议。")
    assert "来源：新华网" not in result.content
    assert "阅读下一篇" not in result.content


def test_extract_paragraphs_recovers_p_blocks_from_detail_div() -> None:
    html = (
        "<html><body>"
        '<div class="nav"><p>导航段落不应被收录</p></div>'
        '<div id="detail">'
        "<p>第一段政策正文。</p>"
        "<p>第二段政策正文，含<b>内联标签</b>与<i>嵌套</i>。</p>"
        "<p>第三段政策正文。</p>"
        "</div></body></html>"
    )

    assert extract_paragraphs(html) == (
        "第一段政策正文。\n第二段政策正文，含内联标签与嵌套。\n第三段政策正文。"
    )


def test_extract_paragraphs_falls_back_to_all_p_when_no_detail_div() -> None:
    html = "<html><body><p>唯一段落正文。</p></body></html>"

    assert extract_paragraphs(html) == "唯一段落正文。"


def test_extract_paragraphs_prefers_people_show_text_container() -> None:
    html = (
        "<html><body>"
        '<div class="nav"><p>登录人民网通行证 立即注册</p><p>忘记密码？</p></div>'
        '<div class="text_con">'
        '<p class="sou">2026年10月29日17:48 来源：新华社222</p>'
        '<p class="dyue">订阅取消订阅已收藏收藏大字号</p>'
        '<div class="show_text" id="rm_txt_zw">'
        "<p>新华社北京10月29日电</p>"
        "<p>全会号召，全党更加紧密地团结。</p>"
        "</div></div>"
        "<footer><p>人民日报社概况 | 关于人民网</p>"
        "<p>人 民 网 版 权 所 有</p></footer>"
        "</body></html>"
    )

    assert extract_paragraphs(html) == ("新华社北京10月29日电\n全会号召，全党更加紧密地团结。")


def test_clean_strips_people_login_toolbar_and_footer_from_flat_body() -> None:
    content = (
        "登录人民网通行证 立即注册 忘记密码？ 2026年10月29日17:48 来源：新华社222 "
        "订阅取消订阅已收藏收藏大字号 点击播报本文，约 "
        "新华社北京10月29日电 全会号召，全党更加紧密地团结。 "
        "学习路上 时习之 习近平系列重要讲话数据库 微信“扫一扫”添加“学习大国” "
        "人民日报社概况 | 关于人民网 | 报社招聘"
    )

    assert _clean_content(content) == "新华社北京10月29日电 全会号召，全党更加紧密地团结。"


def test_extract_paragraphs_returns_empty_when_no_p_blocks() -> None:
    assert extract_paragraphs("<html><body><div>无段落</div></body></html>") == ""
    assert extract_paragraphs("") == ""


def test_extract_paragraphs_br_split_reads_br_separated_container() -> None:
    html = (
        "<html><body>"
        '<div class="nav">导航文本<br/>不应被收录</div>'
        '<div class="text" id="Zoom">'
        "　　第一段政策正文。<br/>"
        "　　第二段政策正文。<br/>"
        "　　第三段政策正文。"
        "</div></body></html>"
    )

    assert extract_paragraphs(html) == ""
    assert extract_paragraphs(html, br_split=True) == ("第一段政策正文。\n第二段政策正文。\n第三段政策正文。")


def test_paragraph_body_falls_back_to_br_layout_only_when_no_p_blocks() -> None:
    collector = _collector()
    br_only = '<div id="Zoom">　　第一段正文。<br/>　　第二段正文。</div>'
    with_p = '<div id="Zoom"><p>第一段正文。</p><p>第二段正文。</p></div>'

    assert collector.paragraph_body(br_only) == "第一段正文。\n第二段正文。"
    assert collector.paragraph_body(with_p) == "第一段正文。\n第二段正文。"


def test_classify_accepts_official_host_without_source_markers() -> None:
    collector = XinhuaCollector(
        allowed_domains={"npc.gov.cn", "www.npc.gov.cn"},
        include_keywords=INCLUDE,
        exclude_keywords=("视频",),
        minimum_content_chars=80,
    )
    article = _article(
        content="中共中央政治局召开会议。" + ("会议研究了经济工作。" * 10),
        author="",
        published_hint="2026-07-30T14:00:00+08:00",
    )

    result = collector.classify(
        "https://www.npc.gov.cn/2026-07/30/content_1.htm", article, datetime(2026, 1, 1, tzinfo=UTC)
    )

    assert result.accepted is True
    assert result.reason_code == "ACCEPTED"


def test_strip_site_suffix_removes_npc_decorations() -> None:
    assert strip_site_suffix("中央经济工作会议在北京召开_中国人大网") == "中央经济工作会议在北京召开"


def test_clean_strips_real_double_arrow_header_with_spaced_timestamp() -> None:
    content = "新华网 > > 正文 2022 12/ 14 11:37:37 来源：新华社 新时代的中国，日新月异。" + "内容。" * 5

    assert _clean_content(content) == "新时代的中国，日新月异。" + "内容。" * 5


def test_clean_strips_inline_editor_credits_and_correction_footer() -> None:
    content = (
        "新华社北京电 中共中央政治局召开会议。"
        + "内容。" * 5
        + " 策划：孙承斌 监制：孙志平 新华社音视频部制作 新华通讯社出品"
        + " 【纠错】 【责任编辑:吴咏玲】"
    )

    assert _clean_content(content) == ("新华社北京电 中共中央政治局召开会议。" + "内容。" * 5)


def test_clean_strips_credit_lines_in_paragraph_body() -> None:
    content = (
        "新华社北京电 中共中央政治局召开会议。\n"
        "会议分析研究当前经济形势。\n"
        "策划：孙承斌 监制：孙志平\n"
        "新华通讯社出品"
    )

    assert _clean_content(content) == ("新华社北京电 中共中央政治局召开会议。\n会议分析研究当前经济形势。")


def test_clean_strips_trailing_numeric_tracking_id() -> None:
    content = (
        "新华社北京电 中共中央政治局召开会议。"
        + "内容。" * 5
        + "\n010020020110000000000000011100001129207254"
    )

    assert _clean_content(content) == ("新华社北京电 中共中央政治局召开会议。" + "内容。" * 5)


def test_clean_source_marker_glued_to_body_does_not_eat_body() -> None:
    content = "来源：新华社中共中央政治局召开会议。" + "内容。" * 5

    assert _clean_content(content) == "中共中央政治局召开会议。" + "内容。" * 5


def test_paragraph_body_excludes_header_and_strips_residual_footer() -> None:
    html = (
        "<html><body>"
        "新华网 > > 正文 2022 12/ 14 11:37:37 来源：新华社"
        '<div id="detail">'
        "<p>中共中央政治局召开会议，分析研究当前经济形势。</p>"
        "<p>会议还研究了其他事项。</p>"
        "</div>"
        "策划：孙承斌 新华通讯社出品 阅读下一篇： 37 其他推荐"
        "</body></html>"
    )

    body = _collector().paragraph_body(html)

    assert body == ("中共中央政治局召开会议，分析研究当前经济形势。\n会议还研究了其他事项。")
    assert "新华网 >" not in body
    assert "来源：" not in body
    assert "策划：" not in body
    assert "阅读下一篇" not in body


def test_paragraph_body_returns_empty_when_no_p_blocks() -> None:
    assert _collector().paragraph_body("<html><body>无段落正文</body></html>") == ""


@pytest.mark.parametrize(
    ("raw_title", "expected"),
    [
        ("中共中央政治局召开会议-新华网", "中共中央政治局召开会议"),
        ("中共中央政治局召开会议_新华网", "中共中央政治局召开会议"),
        ("中共中央政治局召开会议--人民网", "中共中央政治局召开会议"),
        ("中共中央政治局召开会议_央视网", "中共中央政治局召开会议"),
        ("中共中央政治局召开会议", "中共中央政治局召开会议"),
        ("中美经贸磋商-联合声明", "中美经贸磋商-联合声明"),
        (
            "中共中央政治局召开会议  中共中央总书记习近平主持会议",
            "中共中央政治局召开会议 中共中央总书记习近平主持会议",
        ),
    ],
)
def test_classify_strips_official_site_suffix_from_extracted_title(raw_title: str, expected: str) -> None:
    result = _collector().classify(
        CURRENT_ARTICLE_URL,
        _article(title=raw_title),
        datetime(2021, 7, 31, tzinfo=UTC),
    )

    assert result.title == expected


def test_title_from_html_restores_full_people_daily_headline() -> None:
    collector = XinhuaCollector(
        allowed_domains={"cpc.people.com.cn"},
        include_keywords=("中央政治局会议",),
        exclude_keywords=(),
        minimum_content_chars=1,
    )
    html = (
        "<html><head><title>中共中央政治局召开会议&nbsp;决定召开二十届三中全会"
        "&nbsp;中共中央总书记习近平主持会议--时政--人民网</title></head>"
        "<body><p>正文</p></body></html>"
    )

    assert collector.title_from_html(html) == (
        "中共中央政治局召开会议 决定召开二十届三中全会 中共中央总书记习近平主持会议"
    )


def test_classification_accepts_people_daily_article_and_publisher() -> None:
    collector = XinhuaCollector(
        allowed_domains={"cpc.people.com.cn"},
        include_keywords=("中央政治局召开会议", "中央政治局会议"),
        exclude_keywords=(),
        minimum_content_chars=80,
    )
    article = _article(
        title="习近平主持中共中央政治局会议 分析研究经济形势",
        content=(
            "习近平主持中共中央政治局会议 分析研究经济形势\n"
            "中共中央政治局7月30日召开会议，分析研究当前经济形势和经济工作，"
            "并对下半年经济工作作出部署。会议还研究了其他事项。"
            "来源：人民网－人民日报"
        ),
        author="2768",
        published_hint="2013-07-30T08:00:00+08:00",
    )

    result = collector.classify(
        "https://cpc.people.com.cn/n/2013/0730/c64094-22383865.html",
        article,
        datetime(2008, 1, 1, tzinfo=UTC),
    )

    assert result.accepted is True
    assert result.publisher == "人民日报"
    assert result.published_at is not None
    assert result.published_at.date().isoformat() == "2013-07-30"


def test_clean_content_drops_people_summary_bullets_before_dateline() -> None:
    content = (
        "■ 第一段会议要点摘要。\n"
        "■ 第二段会议要点摘要。\n"
        "新华社北京7月30日电 中共中央政治局7月30日召开会议。\n"
        "会议研究了有关工作。"
    )

    assert _clean_content(content) == (
        "新华社北京7月30日电 中共中央政治局7月30日召开会议。\n会议研究了有关工作。"
    )
    assert _clean_content("■ 文件条款一\n■ 文件条款二") == "■ 文件条款一\n■ 文件条款二"


def test_strip_site_suffix_removes_cn12371_decoration() -> None:
    assert (
        strip_site_suffix("中央经济工作会议在北京举行 习近平发表重要讲话_共产党员网")
        == "中央经济工作会议在北京举行 习近平发表重要讲话"
    )


def test_clean_strips_cn12371_navigation_prefix_up_to_dateline() -> None:
    content = (
        "共产党员网首页 手机版 欢迎使用手机浏览 组工软件下载 用户中心 我的投稿 "
        "思想理论 党章党规 党的历史 先进典型 培训工作 观摩交流 课件资源 专题课件 "
        "新华社北京12月12日电 中央经济工作会议在北京举行。会议认为，今年经济运行总体平稳。"
    )

    assert _clean_content(content) == (
        "新华社北京12月12日电 中央经济工作会议在北京举行。会议认为，今年经济运行总体平稳。"
    )


def test_clean_leaves_body_that_merely_mentions_party_site_unchanged() -> None:
    content = "中央经济工作会议在北京举行。共产党员网首页同步转载了会议通稿全文。"

    assert _clean_content(content) == content


def test_clean_cuts_cn12371_extended_reading_tail_block() -> None:
    content = (
        "中央经济工作会议12月12日在北京举行。会议认为，今年经济运行总体平稳。\n"
        "延伸阅读\n"
        "抓重点 补短板 强弱项——专家学者深入解析中央经济工作会议精神\n"
        "人民日报社论：坚决夺取全面建成小康社会伟大胜利"
    )

    assert _clean_content(content) == "中央经济工作会议12月12日在北京举行。会议认为，今年经济运行总体平稳。"


def test_clean_cuts_cn12371_related_reading_tail_with_fullwidth_colon() -> None:
    content = (
        "中央经济工作会议12月13日在北京闭幕。会议提出了明年经济工作的主要任务。\n"
        "中共中央政治局委员、中央书记处书记等出席会议。\n"
        "延伸阅读：\n"
        "保持政策定力 打开改革新局——中央经济工作会议精神解读\n"
        "中国保持财政“定力”巩固企稳成果"
    )

    assert _clean_content(content) == (
        "中央经济工作会议12月13日在北京闭幕。会议提出了明年经济工作的主要任务。\n"
        "中共中央政治局委员、中央书记处书记等出席会议。"
    )
