from __future__ import annotations

from policy_analysis.analysis.axes import (
    MIN_AXIS_EVIDENCE,
    axis_definitions,
    count_subjects,
    per_thousand,
    rejected_axis_notes,
    score_axes,
    subject_definitions,
)
from policy_analysis.analysis.service import AnalysisService
from sqlalchemy.orm import Session, sessionmaker


def test_axis_definitions_ship_the_development_axis_first() -> None:
    axes = axis_definitions()
    assert [axis.key for axis in axes] == ["development_security", "demand_supply"]


def test_rejected_axes_are_documented_rather_than_silently_dropped() -> None:
    rejected = {item["key"] for item in rejected_axis_notes()}
    assert {"defense_offense", "fairness_efficiency"} <= rejected


def test_axis_score_is_signed_and_length_invariant() -> None:
    demand_heavy = "扩大内需、提振消费。" * 10
    supply_heavy = "产业链、现代化产业体系。" * 10

    assert score_axes(demand_heavy)[1].score == 100.0
    assert score_axes(supply_heavy)[1].score == -100.0


def test_axis_reports_no_score_when_evidence_is_thin() -> None:
    result = score_axes("会议指出，要保障民生。")[1]

    assert result.left_count + result.right_count < MIN_AXIS_EVIDENCE
    assert result.score is None
    assert result.has_evidence is False


def test_long_terms_are_not_double_counted() -> None:
    # 「扩大内需」contains 「内需」; longest-match must count it once.
    counts = dict(score_axes("扩大内需。")[1].left_terms)

    assert counts.get("扩大内需") == 1
    assert "内需" not in counts


def test_subject_counting_is_longest_match() -> None:
    subjects = {item.key: item for item in count_subjects("民营企业与民营经济都要发展，民营企业家。")}
    terms = dict(subjects["private_economy"].terms)

    # 三处都按最长词命中，短词「民营」不再重复计数
    assert subjects["private_economy"].count == 3
    assert terms == {"民营企业": 2, "民营经济": 1}


def test_subject_order_matches_definitions() -> None:
    assert [item.key for item in count_subjects("")] == [item.key for item in subject_definitions()]


def test_per_thousand_normalises_by_chinese_characters() -> None:
    assert per_thousand(5, "字" * 500) == 10.0
    assert per_thousand(5, "") == 0.0


def test_service_returns_axes_and_subjects_with_baseline_deltas(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    service = AnalysisService(database_sessions)
    result = service.sentiment_axes(sentiment_policies["category"], "year_over_year")

    assert result.excluded == 1  # 防汛会
    latest = next(item for item in result.items if item.occurred_on.isoformat() == "2026-12-07")

    development = next(axis for axis in latest.axes if axis.key == "development_security")
    assert development.score is not None
    assert development.baseline_score is not None
    assert development.delta == round(development.score - development.baseline_score, 1)
    assert {term.term for term in development.left_terms}

    # 2026-12 把「扩大内需」摆在突出位置，需求侧应压过 2025-12
    demand = next(axis for axis in latest.axes if axis.key == "demand_supply")
    assert demand.score is not None and demand.baseline_score is not None
    assert demand.score > demand.baseline_score

    housing = next(subject for subject in latest.subjects if subject.key == "housing")
    assert housing.count >= 1
    assert housing.baseline_count == 0
    assert housing.delta_per_thousand is not None and housing.delta_per_thousand > 0


def test_first_meeting_has_no_baseline_values(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    service = AnalysisService(database_sessions)
    first = service.sentiment_axes(sentiment_policies["category"], "year_over_year").items[0]

    assert first.baseline_policy_id is None
    assert all(axis.baseline_score is None and axis.delta is None for axis in first.axes)
    assert all(subject.baseline_count is None for subject in first.subjects)


def test_previous_comparison_walks_back_one_scored_meeting(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    service = AnalysisService(database_sessions)
    result = service.sentiment_axes(sentiment_policies["category"], "previous")
    latest = next(item for item in result.items if item.occurred_on.isoformat() == "2026-12-07")

    # 6 月的防汛会被排除，因此上一场应是 7 月
    assert latest.baseline_policy_id == sentiment_policies["jul2026"]


def test_unknown_category_is_rejected(database_sessions: sessionmaker[Session]) -> None:
    from policy_analysis.core.errors import APIError

    service = AnalysisService(database_sessions)
    try:
        service.sentiment_axes(999, "year_over_year")
    except APIError as error:
        assert error.code == "POLICY_CATEGORY_NOT_FOUND"
    else:  # pragma: no cover - defensive
        raise AssertionError("expected APIError")


def test_sentiment_axes_endpoint_returns_definitions_and_items(
    admin_client, sentiment_policies: dict[str, int]
) -> None:
    response = admin_client.get(
        "/api/v1/analysis/sentiment-axes",
        params={"category_id": sentiment_policies["category"], "comparison": "year_over_year"},
    )

    assert response.status_code == 200
    body = response.json()
    assert [axis["key"] for axis in body["axes"]] == ["development_security", "demand_supply"]
    assert len(body["subjects"]) == 10
    assert body["rejected_axes"]
    assert body["excluded"] == 1
    latest = body["items"][-1]
    assert latest["occurred_on"] == "2026-12-07"
    assert latest["baseline_occurred_on"] and latest["baseline_occurred_on"].startswith("2025-12")
    assert all("delta" in axis for axis in latest["axes"])


def test_sentiment_axes_endpoint_requires_analysis_permission(client) -> None:
    response = client.get("/api/v1/analysis/sentiment-axes")
    assert response.status_code in {401, 403}
