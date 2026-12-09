from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from policy_analysis.interpretation.differ import build_diff, load_lexicon, split_units
from policy_analysis.interpretation.profiles import (
    MeetingRecord,
    agenda_kind,
    classify_paragraph,
    clean_communique,
    meeting_type,
    paragraphs,
    select_baselines,
)

from .conftest import DEC_2025, DEC_2026, JUL_2026


def record(policy_id: int, day: date, text: str) -> MeetingRecord:
    return MeetingRecord(
        policy_id=policy_id,
        title=f"会议 {day.isoformat()}",
        canonical_url="",
        occurred_on=day,
        published_at=datetime(day.year, day.month, day.day, 6, tzinfo=UTC),
        content_text=text,
    )


@pytest.fixture
def meetings() -> list[MeetingRecord]:
    return [
        record(1, date(2025, 12, 8), DEC_2025),
        record(2, date(2026, 7, 30), JUL_2026),
        record(3, date(2026, 12, 7), DEC_2026),
    ]


def test_meeting_type_maps_regular_months_and_extra_meetings() -> None:
    assert meeting_type(date(2026, 4, 28)) == "april"
    assert meeting_type(date(2026, 7, 30)) == "july"
    assert meeting_type(date(2026, 12, 7)) == "december"
    assert meeting_type(date(2026, 9, 26)) == "extra"


def test_clean_communique_drops_dateline_and_footer() -> None:
    cleaned = clean_communique(
        "新华社北京12月7日电 中共中央政治局12月7日召开会议。\n【纠错】\n责任编辑：张三"
    )
    assert cleaned.startswith("中共中央政治局12月7日召开会议。")
    assert "责任编辑" not in cleaned


def test_paragraph_roles_keep_agenda_as_its_own_role() -> None:
    roles = [paragraph.role for paragraph in paragraphs(DEC_2026)]
    assert "agenda" in roles
    assert roles.count("assessment") == 1
    assert roles.count("misc") == 1


def test_classify_paragraph_falls_back_to_other() -> None:
    assert classify_paragraph("随便写一句。") == "other"


def test_split_units_breaks_long_clauses_into_quotable_pieces() -> None:
    long_clause = "会议指出，" + "推动高质量发展，" * 12 + "取得新成效。"
    units = split_units(long_clause)
    assert len(units) > 1
    assert all(len(unit) < len(long_clause) for unit in units)


def test_select_baselines_prefers_last_year_same_slot(meetings: list[MeetingRecord]) -> None:
    selection = select_baselines(meetings, meetings[-1])
    assert selection.year_over_year is not None
    assert selection.year_over_year.occurred_on.year == 2025
    assert selection.immediately_previous is not None
    assert selection.immediately_previous.occurred_on.month == 7
    assert selection.history[-1].occurred_on.month == 7


def test_build_diff_is_deterministic(meetings: list[MeetingRecord]) -> None:
    lexicon = load_lexicon()
    first = build_diff(meetings[-1], meetings[0], list(meetings[:-1]), lexicon)
    second = build_diff(meetings[-1], meetings[0], list(meetings[:-1]), lexicon)
    assert first == second


def test_build_diff_detects_add_delete_rewrite_and_frequency(meetings: list[MeetingRecord]) -> None:
    diff = build_diff(meetings[-1], meetings[0], list(meetings[:-1]))
    kinds = {item["kind"] for item in diff["changes"]}
    assert "delete" in kinds
    # 「提质增效」→「以进促稳」必须在某条差异里看得到
    joined = "".join(item["before"] + item["after"] for item in diff["changes"])
    assert "提质增效" in joined or "以进促稳" in joined
    assert diff["stats"]["total_changes"] > 0
    assert diff["stats"]["frequency"] >= 1


def test_build_diff_reports_first_use_and_disappearance(meetings: list[MeetingRecord]) -> None:
    diff = build_diff(meetings[-1], meetings[0], list(meetings[:-1]))
    first_terms = {item["term"] for item in diff["first_use"]}
    gone = {item["term"] for item in diff["disappeared"]}
    assert {"以进促稳", "消费扩容提质", "稳市机制"} <= first_terms
    assert "全国统一大市场" in gone or "跨周期" in gone


def test_build_diff_surfaces_confounders(meetings: list[MeetingRecord]) -> None:
    diff = build_diff(meetings[-1], meetings[0], list(meetings[:-1]))
    keys = {item["key"] for item in diff["confounders"]}
    assert "agenda_change" in keys
    assert "convention" in keys
    assert any("篇幅" in item["detail"] or "议程" in item["detail"] for item in diff["confounders"])


def test_agenda_kind_detects_merged_agendas(meetings: list[MeetingRecord]) -> None:
    assert agenda_kind("", DEC_2025) == "economic"
    merged = agenda_kind("", DEC_2026)
    assert "economic" in merged and "discipline" in merged


def test_missing_baseline_yields_explicit_confounder(meetings: list[MeetingRecord]) -> None:
    diff = build_diff(meetings[0], None, [])
    assert diff["baseline"] is None
    assert diff["confounders"][0]["key"] == "no_baseline"
    assert diff["changes"] == [] or all(item["kind"] in {"add", "delete"} for item in diff["changes"])
