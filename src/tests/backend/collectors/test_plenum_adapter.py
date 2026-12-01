from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from policy_analysis.collectors.base import ExtractedArticle
from policy_analysis.collectors.plenum import classify_packaged_plenum

URL = "https://example.test/plenum/20151029.html"
TITLE = "中国共产党第十八届中央委员会第五次全体会议公报"
MEETING = "中国共产党第十八届中央委员会第五次全体会议"


def _article() -> ExtractedArticle:
    return ExtractedArticle(
        request_id="req",
        artifact_id="artifact-plenum",
        title="",
        content="",
        author="",
        published_hint="",
    )


def test_longest_archive_body_and_communique_date_win() -> None:
    html = f"""
    <html><head><meta name="publishdate" content="2015-11-02 08:00"></head><body>
      <div class="news-summary"><p>{MEETING}在京举行，会议通过建议。</p></div>
      <div id="zoom">
        <p>{TITLE}</p>
        <p>（２０１５年１０月２９日{MEETING}通过）</p>
        <p>{MEETING}，于２０１５年１０月２６日至２９日在北京举行。</p>
        <p>出席这次全会的有，中央委员１９９人，候补中央委员１５６人。</p>
        <p>全会由中央政治局主持。中央委员会总书记习近平作了重要讲话。</p>
      </div>
    </body></html>
    """

    result = classify_packaged_plenum(html, _article(), URL, TITLE, date(2015, 10, 29), minimum_chars=50)

    assert result.accepted is True
    assert result.reason_code == "ACCEPTED"
    assert result.published_at is not None
    assert result.published_at.date() == date(2015, 10, 29)
    assert result.title == TITLE
    assert result.canonical_url == URL
    assert result.publisher == "官方发布机构"
    assert "出席这次全会的有" in result.content
    assert len(result.content) > len(f"{MEETING}在京举行，会议通过建议。")


def test_archive_timestamp_is_used_when_the_communique_has_no_parenthetical() -> None:
    html = f"""
    <html><head><meta name="publishdate" content="2002-11-15 10:30"></head><body>
      <div id="zoom">
        <p>{TITLE}</p>
        <p>{MEETING}，于２００２年１１月１５日在北京举行。</p>
        <p>出席会议的有中央委员１９８人。</p>
      </div>
    </body></html>
    """

    result = classify_packaged_plenum(html, _article(), URL, TITLE, date(2002, 11, 15), minimum_chars=20)

    assert result.accepted is True
    assert result.published_at is not None
    assert result.published_at.date() == date(2002, 11, 15)


def test_archive_keeps_published_clock_on_the_same_day_as_the_communique() -> None:
    html = f"""
    <h1>{TITLE}</h1>
    <div>2015年10月29日16:35 来源：新华网</div>
    <div id="zoom">
      <p>{TITLE}</p><p>（２０１５年１０月２９日{MEETING}通过）</p>
      <p>{MEETING}，于２０１５年１０月２６日至２９日在北京举行。</p>
    </div>
    """
    result = classify_packaged_plenum(html, _article(), URL, TITLE, date(2015, 10, 29), minimum_chars=20)

    assert result.accepted
    assert result.published_at == datetime(2015, 10, 29, 16, 35, tzinfo=ZoneInfo("Asia/Shanghai"))


def test_archive_rejects_a_teaser_and_its_parent_aggregation() -> None:
    html = f"""
    <h1>{TITLE}</h1>
    <div class="content">
      <p>{TITLE}</p><p>（２０１５年１０月２９日{MEETING}通过）</p>
      <p>{MEETING}，于２０１５年１０月２６日至２９日在北京举行。</p>
      <a href="/full">[详情]</a>
      <p>与公报无关的现场报道及采访内容。</p>
    </div>
    """
    result = classify_packaged_plenum(html, _article(), URL, TITLE, date(2015, 10, 29), minimum_chars=20)

    assert not result.accepted
    assert result.reason_code == "PLENUM_BODY_UNAVAILABLE"


def test_unmatched_title_and_missing_body_are_rejected() -> None:
    mismatched = classify_packaged_plenum(
        f"<div id='zoom'><p>{MEETING}，于2015年10月26日至29日在北京举行。</p></div>",
        _article(),
        URL,
        TITLE,
        date(2015, 10, 29),
        minimum_chars=10,
    )
    missing = classify_packaged_plenum(
        f"<div id='zoom'><p>{TITLE}</p><p>{MEETING}在京举行。</p></div>",
        _article(),
        URL,
        TITLE,
        date(2015, 10, 29),
        minimum_chars=500,
    )

    assert mismatched.reason_code == "TITLE_NOT_MATCHED"
    assert missing.reason_code == "PLENUM_BODY_UNAVAILABLE"
