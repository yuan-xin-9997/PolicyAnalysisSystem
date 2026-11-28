from __future__ import annotations

from datetime import UTC, datetime

from policy_analysis.collectors.base import ExtractedArticle
from policy_analysis.collectors.csrc import CsrcCollector

INCLUDE = (
    "中国证监会党委",
    "证监会党委",
    "中国证监会传达",
    "证监会传达",
    "中国证监会召开党委",
    "证监会召开党委",
)
TARGET_URL = "https://www.csrc.gov.cn/csrc/c100028/c7673674/content.shtml"
TARGET_TITLE = "中国证监会传达学习贯彻国务院常务会议精神"
TARGET_CONTENT = (
    "中国证监会传达学习贯彻国务院常务会议精神_中国证券监督管理委员会 | 首页 新闻发布 "
    "当前位置： 首页>新闻发布>证监会要闻 中国证监会传达学习贯彻国务院常务会议精神 "
    "日期：2026-11-27 来源：证监会 分享到： QQ空间 豆瓣网 【字号： 大 中 小】 "
    "11月27日，中国证监会党委书记、主席吴清主持召开党委（扩大）会议，传达学习上午国务院常务会议精神，"
    "研究部署贯彻落实举措。会议认为，党中央、国务院高度重视资本市场改革发展稳定工作。"
    "会议强调，要坚持目标导向、问题导向，落实落细各项存量政策，会同有关方面抓紧研究出台相关增量政策。"
    "中国证监会党委班子成员，会机关相关司局和上海、深圳证券交易所主要负责同志参加会议。 "
    "链接： 中国政府网 主办单位：中国证券监督管理委员会 版权所有：中国证券监督管理委员会"
)


def _collector() -> CsrcCollector:
    return CsrcCollector(
        allowed_domains={"csrc.gov.cn", "www.csrc.gov.cn"},
        include_keywords=INCLUDE,
        exclude_keywords=("视频",),
        minimum_content_chars=100,
    )


def _article(content: str = TARGET_CONTENT, title: str = "政府网站年度报表") -> ExtractedArticle:
    return ExtractedArticle("request", "artifact", title, content, "", "")


def test_accepts_target_article_and_parses_title_date_and_clean_body() -> None:
    result = _collector().classify(TARGET_URL, _article(), datetime(2016, 11, 28, tzinfo=UTC))

    assert result.accepted is True
    assert result.reason_code == "ACCEPTED"
    assert result.canonical_url == TARGET_URL
    assert result.title == TARGET_TITLE
    assert result.published_at == datetime(2026, 11, 27, tzinfo=result.published_at.tzinfo)
    assert result.publisher == "中国证监会"
    assert result.content.startswith("11月27日，中国证监会党委书记")
    assert "来源：" not in result.content
    assert "字号" not in result.content
    assert "主办单位" not in result.content


def test_canonicalizes_csrc_http_and_protocol_relative_links() -> None:
    collector = _collector()

    assert collector.canonicalize("http://www.csrc.gov.cn/csrc/c100028/c7673674/content.shtml") == TARGET_URL
    links = collector.discover_from_links(
        [
            {
                "href": "//www.csrc.gov.cn/csrc/c100028/c7673674/content.shtml",
                "text": TARGET_TITLE,
            }
        ],
        "https://www.csrc.gov.cn/guestweb4/s?searchWord=test",
    )
    assert [(item.url, item.text) for item in links] == [(TARGET_URL, TARGET_TITLE)]


def test_rejects_non_meeting_title_and_old_article_outside_window() -> None:
    collector = _collector()
    outside = collector.classify(
        TARGET_URL,
        _article(
            TARGET_CONTENT.replace(TARGET_TITLE, "中国证监会新闻发言人就市场情况答记者问"),
            title="中国证监会新闻发言人就市场情况答记者问",
        ),
        datetime(2016, 11, 28, tzinfo=UTC),
    )
    old = collector.classify(
        TARGET_URL,
        _article(
            TARGET_CONTENT.replace("2026-11-27", "2015-11-27").replace("11月27日", "11月27日"),
            title="中国证监会党委传达学习中央经济工作会议精神",
        ),
        datetime(2016, 11, 28, tzinfo=UTC),
    )

    assert outside.reason_code == "TITLE_NOT_MATCHED"
    assert old.reason_code == "OUTSIDE_WINDOW"


def test_paragraph_body_uses_csrc_detail_container_and_drops_footer() -> None:
    html = (
        "<html><body><div class='detail-news'>"
        "<p>11月27日，中国证监会党委书记、主席吴清主持召开党委（扩大）会议。</p>"
        "<p>会议传达学习国务院常务会议精神。</p>"
        "</div><footer><p>主办单位：中国证券监督管理委员会</p></footer></body></html>"
    )

    body = _collector().paragraph_body(html)

    assert body.startswith("11月27日")
    assert "会议传达学习" in body
    assert "主办单位" not in body
