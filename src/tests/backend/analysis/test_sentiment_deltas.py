from __future__ import annotations

import pytest
from policy_analysis.analysis.service import AnalysisService
from policy_analysis.sources.models import PolicyCategory
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker


def service(sessions: sessionmaker[Session]) -> AnalysisService:
    return AnalysisService(sessions)


def test_non_economic_meeting_is_excluded_from_the_axis(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    result = service(database_sessions).sentiment_deltas(sentiment_policies["category"], "year_over_year")

    assert result.excluded == 1
    policy_ids = {item.policy_id for item in result.items}
    assert sentiment_policies["jun2026"] not in policy_ids
    assert sentiment_policies["dec2026"] in policy_ids


def test_score_ignores_the_discipline_block(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    result = service(database_sessions).sentiment_deltas(sentiment_policies["category"], "year_over_year")
    point = next(item for item in result.items if item.policy_id == sentiment_policies["dec2026"])

    # 纪检段落里的「腐败/纪律/巡视」不得进入安全词统计
    full = service(database_sessions).policy_sentiment(sentiment_policies["category"])
    detail = next(item for item in full.items if item.policy_id == sentiment_policies["dec2026"])
    terms = {term.term for term in detail.security_terms}
    assert not ({"腐败", "巡视", "纪律"} & terms)
    assert detail.scored is True
    assert detail.agenda_kind == "economic"
    assert point.score > 0


def test_year_over_year_uses_the_same_month_last_year(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    result = service(database_sessions).sentiment_deltas(sentiment_policies["category"], "year_over_year")
    point = next(item for item in result.items if item.policy_id == sentiment_policies["dec2026"])

    assert point.baseline_policy_id == sentiment_policies["dec2025"]
    assert point.baseline_occurred_on is not None
    assert point.baseline_occurred_on.month == 12
    assert point.delta is not None
    assert point.delta == pytest.approx(point.score - (point.baseline_score or 0), abs=0.1)


def test_previous_comparison_uses_the_immediately_preceding_meeting(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    result = service(database_sessions).sentiment_deltas(sentiment_policies["category"], "previous")
    point = next(item for item in result.items if item.policy_id == sentiment_policies["dec2026"])

    # 6 月那场是防汛会，被排除；因此「上一场」应是 7 月
    assert point.baseline_policy_id == sentiment_policies["jul2026"]


def test_disappeared_terms_carry_history_depth(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    result = service(database_sessions).sentiment_deltas(sentiment_policies["category"], "year_over_year")
    point = next(item for item in result.items if item.policy_id == sentiment_policies["dec2026"])
    gone = {item.term: item for item in point.disappeared}

    assert "逆周期" in gone
    assert gone["逆周期"].consecutive_before == 2
    assert "全国统一大市场" in gone


def test_earliest_meeting_has_no_baseline(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    result = service(database_sessions).sentiment_deltas(sentiment_policies["category"], "year_over_year")
    first = result.items[0]

    assert first.baseline_policy_id is None
    assert first.delta is None
    assert first.disappeared == []


def test_unknown_category_is_rejected(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    from policy_analysis.core.errors import APIError

    with pytest.raises(APIError) as error:
        service(database_sessions).sentiment_deltas(999, "year_over_year")
    assert error.value.code == "POLICY_CATEGORY_NOT_FOUND"


def test_non_politburo_categories_keep_scoring_the_full_text(
    database_sessions: sessionmaker[Session], sentiment_policies: dict[str, int]
) -> None:
    with database_sessions.begin() as db:
        other = db.scalar(select(PolicyCategory).where(PolicyCategory.code == "politburo_meeting"))
        assert other is not None
        other.code = "state_council_executive_meeting"
    db_result = service(database_sessions).sentiment_deltas(None, "previous")

    assert db_result.excluded == 0
    assert len(db_result.items) == 4
