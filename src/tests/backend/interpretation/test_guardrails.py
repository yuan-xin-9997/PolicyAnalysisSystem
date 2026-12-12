from __future__ import annotations

from datetime import date

from policy_analysis.interpretation.differ import load_lexicon
from policy_analysis.interpretation.guardrails import apply_guardrails, summarize_guard

TODAY = date(2026, 12, 8)
TEXTS = {
    "current": (
        "会议强调，实施积极有为的宏观政策。会议指出，促进投资止跌回稳。会议指出，完善资本市场稳市机制。"
    ),
    "baseline": "会议强调，实施更加积极有为的宏观政策。会议指出，加大逆周期和跨周期调节力度。",
}
LEXICON = load_lexicon()


def base_payload(**overrides):
    payload = {
        "headline": "基调微调",
        "one_liner": "两件事",
        "sections": [],
        "readings": [],
        "institutional": [],
        "predictions": [],
        "caveats": [],
    }
    payload.update(overrides)
    return payload


def test_verified_quote_is_kept_and_tagged() -> None:
    payload = base_payload(
        sections=[
            {
                "key": "positioning",
                "title": "总判断",
                "text": "投资是短板。",
                "color": "fact",
                "confidence": "high",
                "quote": "促进投资止跌回稳",
            }
        ]
    )
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    assert report.verified_quotes == 1
    assert result["sections"][0]["color"] == "fact"
    assert result["sections"][0]["quote_source"] == "current"


def test_quote_from_baseline_is_accepted() -> None:
    payload = base_payload(
        sections=[
            {
                "key": "baseline",
                "title": "去年表述",
                "text": "去年用的是更大力度。",
                "color": "fact",
                "confidence": "medium",
                "quote": "加大逆周期和跨周期调节力度",
            }
        ]
    )
    _, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    assert report.verified_quotes == 1
    assert not report.rejected_quotes


def test_fabricated_quote_is_dropped_and_fact_demoted() -> None:
    payload = base_payload(
        sections=[
            {
                "key": "positioning",
                "title": "总判断",
                "text": "政策全面转向宽松。",
                "color": "fact",
                "confidence": "high",
                "quote": "实施超大规模刺激计划",  # 原文里没有
            }
        ]
    )
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    assert report.rejected_quotes
    assert result["sections"][0]["color"] == "inference"
    assert result["sections"][0]["quote"] == ""
    assert any("引文" in item for item in report.violations)


def test_fact_without_quote_is_demoted() -> None:
    payload = base_payload(
        sections=[{"key": "x", "title": "t", "text": "无引文的事实", "color": "fact", "confidence": "high"}]
    )
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    assert result["sections"][0]["color"] == "inference"
    assert report.violations


def test_reading_with_single_hypothesis_is_flagged() -> None:
    payload = base_payload(
        readings=[
            {
                "change_id": "delete-1",
                "translation": "政策退场",
                "translations": [{"hypothesis": "逆周期退场", "basis": "policy", "confidence": "high"}],
            }
        ]
    )
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    assert result["readings"][0]["risk"] == "high"
    assert report.over_interpretation[0]["reason"] == "解释少于两条"


def test_reading_with_only_policy_basis_is_flagged() -> None:
    payload = base_payload(
        readings=[
            {
                "change_id": "delete-2",
                "translation": "政策退场",
                "translations": [
                    {"hypothesis": "A", "basis": "policy", "confidence": "high"},
                    {"hypothesis": "B", "basis": "policy", "confidence": "medium"},
                ],
            }
        ]
    )
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    assert result["readings"][0]["risk"] == "high"
    assert report.over_interpretation[0]["reason"] == "只有政策性解释"


def test_reading_with_competing_hypotheses_passes() -> None:
    payload = base_payload(
        readings=[
            {
                "change_id": "delete-3",
                "translation": "可能是退场，也可能只是行文取舍",
                "translations": [
                    {"hypothesis": "政策退场", "basis": "policy", "confidence": "medium"},
                    {"hypothesis": "篇幅压缩所致", "basis": "rhetoric", "confidence": "medium"},
                ],
            }
        ]
    )
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    assert result["readings"][0]["risk"] != "high"
    assert not report.over_interpretation


def test_absolute_language_is_downgraded() -> None:
    payload = base_payload(
        one_liner="这是史无前例的经济刺激，必将带来暴涨",
        sections=[],
    )
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    assert "史无前例" not in result["one_liner"]
    assert "必将" not in result["one_liner"]
    assert report.tone_flags
    assert report.repairs >= 1


def test_predictions_require_deadline_and_falsification() -> None:
    payload = base_payload(
        predictions=[
            {
                "claim": "投资将回升",
                "verify_indicator": "统计局固投同比",
                "verify_by": "2027-06-30",
                "falsified_if": "固投同比仍为负",
                "confidence": "medium",
            },
            {
                "claim": "缺少证伪条件",
                "verify_indicator": "某个指标",
                "verify_by": "2027-06-30",
                "falsified_if": "",
                "confidence": "medium",
            },
            {
                "claim": "时间点太近",
                "verify_indicator": "某个指标",
                "verify_by": "2026-12-10",
                "falsified_if": "出现 X",
                "confidence": "medium",
            },
            {
                "claim": "时间点太远",
                "verify_indicator": "某个指标",
                "verify_by": "2035-01-01",
                "falsified_if": "出现 X",
                "confidence": "medium",
            },
        ]
    )
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    assert len(result["predictions"]) == 1
    assert len(report.rejected_predictions) == 3


def test_historical_meeting_anchors_predictions_on_the_meeting_date() -> None:
    payload = base_payload(
        predictions=[
            {
                "claim": "次年两会前会有一次降准",
                "verify_indicator": "央行公告",
                "verify_by": "2019-03-31",
                "falsified_if": "两会前没有降准",
                "confidence": "medium",
            }
        ]
    )
    result, report = apply_guardrails(
        payload,
        texts=TEXTS,
        lexicon=LEXICON,
        today=TODAY,
        meeting_date=date(2018, 12, 21),
    )
    assert len(result["predictions"]) == 1
    assert result["guard"]["thresholds"]["prediction_anchor"] == "2018-12-21"
    assert report.rejected_predictions == []

    far = base_payload(
        predictions=[
            {
                "claim": "两年半后才验证的判断",
                "verify_indicator": "某指标",
                "verify_by": "2021-06-30",
                "falsified_if": "出现 X",
                "confidence": "low",
            }
        ]
    )
    _, far_report = apply_guardrails(
        far,
        texts=TEXTS,
        lexicon=LEXICON,
        today=TODAY,
        meeting_date=date(2018, 12, 21),
    )
    assert far_report.rejected_predictions


def test_high_confidence_share_is_capped() -> None:
    sections = [
        {"key": f"s{i}", "title": "t", "text": "文本", "color": "inference", "confidence": "high"}
        for i in range(6)
    ]
    payload = base_payload(sections=sections)
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    levels = [item["confidence"] for item in result["sections"]]
    assert levels.count("high") <= 3
    assert any("高置信度" in item for item in report.violations)


def test_guard_report_summary_mentions_each_defence() -> None:
    payload = base_payload(
        one_liner="史无前例的暴涨",
        sections=[{"key": "a", "title": "t", "text": "x", "color": "fact", "confidence": "high"}],
        readings=[{"change_id": "c1", "translations": []}],
        predictions=[{"claim": "x", "verify_indicator": "", "verify_by": "bad", "falsified_if": ""}],
    )
    _, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)
    summary = summarize_guard(report)
    assert "引文" in summary
    assert "绝对化" in summary or "解释" in summary


def test_reported_guard_is_embedded_in_payload() -> None:
    result, report = apply_guardrails(base_payload(), texts=TEXTS, lexicon=LEXICON, today=TODAY)
    assert result["guard"]["verified_quotes"] == report.verified_quotes
    assert "thresholds" in result["guard"]


def test_rotation_needs_quotes_from_two_years() -> None:
    payload = base_payload(
        rotations=[
            {
                "domain": "capital_market",
                "from": "为募资服务",
                "to": "为稳定服务",
                "mechanism": "一级市场交给国资，二级市场改为稳波动。",
                "evidence": [
                    {"year": 2026, "quote": "完善资本市场稳市机制"},
                    {"year": 2025, "quote": "加大逆周期和跨周期调节力度"},
                ],
                "winners": "社保与险资",
                "losers": "靠 IPO 抽血的发行主体",
                "signal": "看社保、险资权益投资比例调整文件",
                "confidence": "high",
            }
        ]
    )
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)

    assert report.verified_quotes == 2
    assert result["rotations"][0]["confidence"] == "high"
    assert result["rotations"][0]["evidence"][1]["quote_source"] == "baseline"
    assert "risk" not in result["rotations"][0]


def test_rotation_with_invented_quote_is_thinned_out() -> None:
    payload = base_payload(
        rotations=[
            {
                "domain": "housing",
                "from": "土地财政",
                "to": "现房销售",
                "mechanism": "锁死新增供给。",
                "evidence": [
                    {"year": 2026, "quote": "促进投资止跌回稳"},
                    {"year": 2025, "quote": "这句话通稿里没有"},
                ],
                "confidence": "high",
            }
        ]
    )
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)

    rotation = result["rotations"][0]
    assert len(report.rejected_quotes) == 1
    assert len(rotation["evidence"]) == 1
    assert rotation["confidence"] == "medium"
    assert rotation["risk"] == "evidence_thin"
    assert any("覆盖" in violation for violation in report.violations)


def test_rotation_without_domain_is_dropped() -> None:
    payload = base_payload(rotations=[{"from": "A", "to": "B", "evidence": []}])
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY)

    assert result["rotations"] == []
    assert report.violations


def test_rotation_quotes_must_be_about_the_domain() -> None:
    payload = base_payload(
        rotations=[
            {
                "domain": "capital_market",
                "from": "为募资服务",
                "to": "为稳定服务",
                "mechanism": "一级市场交给国资，二级市场改为稳波动。",
                "evidence": [
                    {"year": 2026, "quote": "完善资本市场稳市机制"},
                    {"year": 2025, "quote": "加大逆周期和跨周期调节力度"},
                ],
                "winners": "社保与险资",
                "losers": "靠 IPO 抽血的发行主体",
                "signal": "看社保、险资权益投资比例调整文件",
                "confidence": "high",
            }
        ]
    )
    rotation = {
        "candidates": [
            {
                "domain": "capital_market",
                "evidence_previous": [{"term": "IPO 注册", "year": 2025}],
                "evidence_current": [{"term": "交易所做市", "year": 2026}],
            }
        ]
    }
    result, report = apply_guardrails(payload, texts=TEXTS, lexicon=LEXICON, today=TODAY, rotation=rotation)

    entry = result["rotations"][0]
    assert entry["risk"] == "quote_off_topic"
    assert entry["confidence"] == "medium"
    assert any("取向词表无交集" in item for item in report.violations)
