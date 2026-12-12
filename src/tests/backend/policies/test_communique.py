from __future__ import annotations

import pytest
from policy_analysis.policies.communique import (
    MIN_CEWC_COMMUNIQUE_HAN,
    secondary_coverage_reason,
)

CEWC = ("central_economic_work_conference", "中央经济工作会议")
POLITBURO = ("politburo_meeting", "中央政治局会议")
PLENUM = ("central_committee_plenum", "中国共产党中央委员会公报")
COMMUNIQUE_BODY = "会议强调，做好明年经济工作。" * 120


@pytest.mark.parametrize(
    "title",
    [
        "坚定信心凝聚共识 推动经济持续向新向优向好发展——与会同志谈贯彻落实中央经济工作会议精神",
        (
            "聚焦中央经济工作会议·现场丨稳中求进真抓实干 奋力开创高质量发展新局面"
            "——与会同志谈贯彻落实中央经济工作会议精神"
        ),
        "中央经济工作会议侧记：会场内外的高频词",
        "新华社评论员：深刻领会中央经济工作会议精神",
    ],
)
def test_cewc_side_pieces_are_refused_with_a_reason(title: str) -> None:
    reason = secondary_coverage_reason(*CEWC, title, COMMUNIQUE_BODY)

    assert reason is not None
    assert "不是会议通稿" in reason


def test_cewc_photo_caption_is_refused_by_the_length_gate() -> None:
    title = "习近平出席中央经济工作会议并发表重要讲话"
    caption = "12月9日至10日，中央经济工作会议在北京举行。新华社记者 燕雁 摄"

    reason = secondary_coverage_reason(*CEWC, title, caption)

    assert reason is not None
    assert str(MIN_CEWC_COMMUNIQUE_HAN) in reason


def test_communique_headlines_pass() -> None:
    assert (
        secondary_coverage_reason(*CEWC, "中央经济工作会议在北京举行 习近平发表重要讲话", COMMUNIQUE_BODY)
        is None
    )
    assert (
        secondary_coverage_reason(*POLITBURO, "中共中央政治局召开会议 审议《关于…的报告》", "会议指出。" * 80)
        is None
    )


def test_politburo_meeting_about_study_and_implementation_is_kept() -> None:
    title = "中共中央政治局召开会议 研究部署学习宣传贯彻党的十九大精神"

    assert secondary_coverage_reason(*POLITBURO, title, "会议指出。" * 80) is None


def test_non_meeting_categories_are_not_filtered() -> None:
    title = "中共中央关于制定国民经济和社会发展第十五个五年规划的建议"

    assert secondary_coverage_reason(*PLENUM, title, "正文。" * 40) is None
