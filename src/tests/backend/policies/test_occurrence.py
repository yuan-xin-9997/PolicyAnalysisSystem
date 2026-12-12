from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from policy_analysis.policies.occurrence import (
    derive_occurred_on,
    policy_event_signature,
)

SHANGHAI = ZoneInfo("Asia/Shanghai")


def test_wire_prefix_and_subtitle_share_one_meeting_signature() -> None:
    alert = "新华社消息丨中共中央政治局召开会议 审议《关于二十届中央第七轮巡视情况的综合报告》"
    full = (
        "中共中央政治局召开会议 审议《关于二十届中央第七轮巡视情况的综合报告》 中共中央总书记习近平主持会议"
    )

    assert policy_event_signature(alert) == policy_event_signature(full)
    assert policy_event_signature(alert) == ("meeting", "中共中央政治局召开会议")


def test_headline_leading_with_the_speaker_shares_the_communique_signature() -> None:
    communique = "中央经济工作会议在北京举行 习近平发表重要讲话"
    reposted = "习近平出席中央经济工作会议并发表重要讲话"

    assert policy_event_signature(reposted) == policy_event_signature(communique)
    assert policy_event_signature(communique) == ("meeting", "中央经济工作会议")


def test_speaker_prefix_does_not_collapse_two_different_meetings() -> None:
    politburo = "习近平主持中共中央政治局会议"
    cewc = "习近平出席中央经济工作会议并发表重要讲话"

    assert policy_event_signature(politburo) != policy_event_signature(cewc)


def test_document_full_text_and_summary_share_one_subject() -> None:
    full = "受权发布丨中共中央 国务院关于发展新质生产力的意见"
    summary = "中共中央、国务院印发《关于发展新质生产力的意见》"

    assert policy_event_signature(full) == ("document", "关于发展新质生产力的意见")
    assert policy_event_signature(summary) == policy_event_signature(full)


def test_different_documents_on_the_same_day_do_not_share_a_signature() -> None:
    left = "中共中央办公厅 国务院办公厅印发《乡村振兴责任制实施办法》"
    right = "中共中央 国务院印发《扩大内需战略规划纲要（2022－2035年）》"

    assert policy_event_signature(left) != policy_event_signature(right)


def test_meeting_date_wins_over_next_day_dateline() -> None:
    occurred = derive_occurred_on(
        "中共中央政治局召开会议",
        "新华社北京10月24日电 中共中央政治局10月23日召开会议。",
        datetime(2026, 10, 24, 8, tzinfo=SHANGHAI),
    )

    assert occurred == date(2026, 10, 23)


def test_year_is_resolved_to_the_nearest_new_year_boundary() -> None:
    occurred = derive_occurred_on(
        "中共中央政治局召开会议",
        "新华社北京1月2日电 中共中央政治局12月31日召开会议。",
        datetime(2027, 1, 2, 8, tzinfo=SHANGHAI),
    )

    assert occurred == date(2026, 12, 31)


def test_document_dateline_and_publication_fallback() -> None:
    document = derive_occurred_on(
        "受权发布丨中共中央 国务院关于发展新质生产力的意见",
        "新华社北京10月9日电 中共中央 国务院关于发展新质生产力的意见。",
        datetime(2026, 10, 9, 18, tzinfo=SHANGHAI),
    )
    fallback = derive_occurred_on(
        "某政策文件",
        "正文没有日期。",
        datetime(2026, 10, 9, 23, 30, tzinfo=SHANGHAI),
    )

    assert document == date(2026, 10, 9)
    assert fallback == date(2026, 10, 9)


def test_document_issue_date_precedes_article_dateline() -> None:
    occurred = derive_occurred_on(
        "中共中央办公厅 国务院办公厅印发《乡村振兴责任制实施办法》",
        (
            "新华社北京12月13日电 近日，中共中央办公厅、国务院办公厅印发了"
            "《乡村振兴责任制实施办法》。（2022年11月28日中共中央批准 "
            "2022年11月28日中共中央办公厅、国务院办公厅发布）"
        ),
        datetime(2022, 12, 13, 16, 55, tzinfo=SHANGHAI),
    )

    assert occurred == date(2022, 11, 28)


def test_revised_document_uses_latest_release_date() -> None:
    occurred = derive_occurred_on(
        "受权发布丨中共中央办公厅 国务院办公厅印发《党政领导干部生态环境损害责任追究办法》",
        (
            "新华社北京8月25日电 近日，中共中央办公厅、国务院办公厅印发了"
            "《党政领导干部生态环境损害责任追究办法》。（2015年8月9日中共中央批准 "
            "2015年8月9日中共中央办公厅、国务院办公厅发布 "
            "2026年7月9日中共中央政治局常委会会议修订 "
            "2026年8月3日中共中央办公厅、国务院办公厅发布）"
        ),
        datetime(2026, 8, 25, 9, 24, tzinfo=SHANGHAI),
    )

    assert occurred == date(2026, 8, 3)


def test_dateline_with_beijing_city_keeps_two_digit_month() -> None:
    occurred = derive_occurred_on(
        "某政策文件",
        "新华社北京12月14日电 正文。",
        datetime(2022, 12, 14, 18, tzinfo=SHANGHAI),
    )

    assert occurred == date(2022, 12, 14)


def test_multi_day_meeting_uses_its_closing_day() -> None:
    occurred = derive_occurred_on(
        "中国共产党第十八届中央委员会第六次全体会议公报",
        "中国共产党第十八届中央委员会第六次全体会议，于2016年10月24日至27日在北京举行。",
        datetime(2016, 10, 27, 0, tzinfo=SHANGHAI),
    )

    assert occurred == date(2016, 10, 27)


def test_full_width_meeting_date_beats_archive_republication_date() -> None:
    occurred = derive_occurred_on(
        "中国共产党第十六届中央委员会第一次全体会议公报",
        (
            "中国共产党第十六届中央委员会第一次全体会议公报\n"
            "2014-11-14\n"
            "中国共产党第十六届中央委员会第一次全体会议，于２００２年１１月１５日在北京举行。"
        ),
        datetime(2002, 11, 15, 0, tzinfo=SHANGHAI),
    )

    assert occurred == date(2002, 11, 15)


def test_politburo_meeting_date_beats_announced_plenum_range() -> None:
    occurred = derive_occurred_on(
        "中共中央政治局召开会议 讨论拟提请十八届三中全会审议的文件",
        (
            "中共中央政治局10月29日召开会议，讨论十八届二中全会以来中央政治局工作，"
            "研究全面深化改革重大问题。会议决定，中国共产党第十八届中央委员会第三次"
            "全体会议于11月9日至12日在北京召开。"
        ),
        datetime(2013, 10, 30, 8, tzinfo=SHANGHAI),
    )

    assert occurred == date(2013, 10, 29)


def test_announced_plenum_range_does_not_override_earlier_dateline() -> None:
    occurred = derive_occurred_on(
        "中共中央政治局召开会议 讨论拟提请十七届六中全会审议的文件",
        (
            "中共中央政治局召开会议 讨论拟提请十七届六中全会审议的文件\n"
            "新华网北京9月26日电 中共中央政治局今天召开会议，讨论十七届五中全会以来"
            "中央政治局的工作。会议决定，中国共产党第十七届中央委员会第六次全体会议"
            "于10月15日至18日在北京召开。"
        ),
        datetime(2011, 9, 26, 8, tzinfo=SHANGHAI),
    )

    assert occurred == date(2011, 9, 26)


def test_plenum_range_closing_day_wins_over_publication_dateline() -> None:
    occurred = derive_occurred_on(
        "中国共产党第十八届中央委员会第六次全体会议公报",
        (
            "新华社北京10月27日电 中国共产党第十八届中央委员会第六次全体会议，"
            "于2016年10月24日至27日在北京举行。"
        ),
        datetime(2016, 10, 27, 8, tzinfo=SHANGHAI),
    )

    assert occurred == date(2016, 10, 27)


def test_quoted_old_meeting_date_does_not_override_dateline() -> None:
    occurred = derive_occurred_on(
        "中共中央决定给予薄熙来开除党籍、开除公职处分",
        (
            "新华网北京9月28日电 9月28日，中共中央政治局会议审议并通过中共中央纪律"
            "检查委员会《关于薄熙来严重违纪案的审查报告》。2012年4月10日，中共中央"
            "政治局召开会议，听取有关案件复查情况的汇报。"
        ),
        datetime(2012, 9, 28, 8, tzinfo=SHANGHAI),
    )

    assert occurred == date(2012, 9, 28)
