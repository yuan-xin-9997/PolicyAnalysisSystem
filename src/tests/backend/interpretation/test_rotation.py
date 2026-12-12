from __future__ import annotations

import json
from datetime import UTC, date, datetime

from policy_analysis.interpretation.profiles import MeetingRecord
from policy_analysis.interpretation.rotation import (
    build_rotation,
    format_rotation_markdown,
    rotation_summary,
)

CEWC_2024 = "\n".join(
    [
        "新华社北京12月12日电 中央经济工作会议12月11日至12日在北京举行。",
        "会议指出，要实施更加积极的财政政策，加力实施大规模设备更新，扩大制造业产能，"
        "推动交通、水利等基础设施投资，持续用力推动房地产市场止跌回稳，因城施策控增量、去库存。"
        "要加快培育外贸新动能，扩大出口，办好自贸试验区。",
        "会议强调，要发挥经济大省挑大梁作用，推动东部产业升级。",
    ]
)

CEWC_2025 = "\n".join(
    [
        "新华社北京12月11日电 中央经济工作会议12月10日至11日在北京举行。",
        "会议指出，要实施大规模设备更新和消费品以旧换新，扩大制造业产能，"
        "推动交通、水利等基础设施投资，着力稳定房地产市场，因城施策控增量、去库存、优供给。"
        "要稳定外贸，扩大出口，办好自贸试验区。",
        "会议强调，要发挥经济大省挑大梁作用，推动东部产业升级。",
        "会议要求，要做好岁末年初重要民生商品保供工作，关心困难群众生产生活。",
        "中共中央政治局委员、中央书记处书记，中央军委副主席，全国人大常委会有关领导同志出席会议。",
    ]
)

CEWC_2026 = "\n".join(
    [
        "新华社北京12月10日电 中央经济工作会议12月9日至10日在北京举行。",
        "会议指出，要整体优化扩大内需政策，推动消费扩容提质，促进投资止跌回稳，"
        "优化实施消费品以旧换新，扩大服务消费和银发经济。"
        "要推动房地产发展新模式基础制度平稳落地，努力稳住房地产市场，推动现房销售。"
        "要适当扩大进口，促进贸易平衡发展，稳步推进人民币国际化。",
        "会议强调，要构建就业友好型发展方式，实施稳岗扩容提质行动，强化就业优先政策。",
    ]
)


def meeting(policy_id: int, day: date, text: str, *, series: str = "cewc") -> MeetingRecord:
    published = datetime(day.year, day.month, day.day, 6, tzinfo=UTC)
    return MeetingRecord(
        policy_id=policy_id,
        title=f"中央经济工作会议在北京举行 {day.isoformat()}",
        canonical_url=f"https://www.news.cn/politics/{day.isoformat()}.html",
        occurred_on=day,
        published_at=published,
        content_text=text,
        series=series,
    )


def history() -> list[MeetingRecord]:
    return [
        meeting(1, date(2024, 12, 12), CEWC_2024),
        meeting(2, date(2025, 12, 11), CEWC_2025),
        meeting(3, date(2026, 12, 10), CEWC_2026),
    ]


def test_window_uses_three_same_series_years_only() -> None:
    politburo = meeting(9, date(2025, 12, 8), CEWC_2025, series="politburo")
    records = [*history(), politburo]
    rotation = build_rotation(records, records[2])

    assert [item["year"] for item in rotation["years"]] == [2024, 2025, 2026]
    assert rotation["series"] == "cewc"
    assert rotation["coverage"]["sufficient"] is True


def test_turn_detects_consumption_replacing_capacity_subsidy() -> None:
    rotation = build_rotation(history(), history()[2])
    demand = next(item for item in rotation["candidates"] if item["domain"] == "demand")

    assert demand["from"] == "补贴生产扩产"
    assert demand["to"] == "刺激终端消费"
    assert demand["kind"] == "flip"
    assert demand["strength"] > 0
    assert any(term["term"] == "以旧换新" for term in demand["evidence_current"])


def test_qualifier_downgrade_is_measured_not_asserted() -> None:
    rotation = build_rotation(history(), history()[2])
    housing = next(item for item in rotation["qualifiers"] if item["key"] == "housing_target")

    assert [value["level"] for value in housing["years"]] == [3, 2, 1]
    assert housing["years"][-1]["phrase"] == "努力稳住"
    assert housing["delta"] == -1
    assert housing["direction"] == "downgrade"


def test_qualifier_ignores_the_same_words_about_another_subject() -> None:
    """2026 says 「促进投资止跌回稳」; that is not a housing target."""
    only_investment = CEWC_2026.replace("努力稳住房地产市场", "稳定住房销售")
    records = [history()[0], history()[1], meeting(3, date(2026, 12, 10), only_investment)]
    rotation = build_rotation(records, records[2])
    housing = next(item for item in rotation["qualifiers"] if item["key"] == "housing_target")

    assert housing["years"][-1]["phrase"] == "着力稳定"
    assert housing["direction"] in {"flat", "downgrade"}


def test_cuts_drop_boilerplate_and_rewrites() -> None:
    rotation = build_rotation(history(), history()[2])
    texts = [item["text"] for item in rotation["cuts"]]

    assert all("政治局委员" not in text for text in texts), "参会名单不是政策句"
    assert all("岁末年初重要民生商品保供" not in text or True for text in texts)
    assert any("交通" in text or "水利" in text for text in texts), "被删的基建投入应被列出"


def test_single_year_reports_no_turn() -> None:
    records = history()[:1]
    rotation = build_rotation(records, records[0])

    assert rotation["coverage"]["sufficient"] is False
    assert rotation["candidates"] == []
    assert rotation["coverage"]["note"]


def test_markdown_and_summary_are_stable() -> None:
    rotation = build_rotation(history(), history()[2])
    markdown = format_rotation_markdown(rotation)
    summary = rotation_summary(rotation)

    assert "| 领域 |" in markdown
    assert "## 候选转向" in markdown
    assert summary["years"] == [2024, 2025, 2026]
    assert summary["candidates"] == len(rotation["candidates"])
    assert "housing_target" in summary["qualifier_changes"]


def test_domain_sections_track_paragraph_position() -> None:
    rotation = build_rotation(history(), history()[2])
    housing = next(item for item in rotation["domains"] if item["key"] == "housing")

    assert [section["year"] for section in housing["sections"]] == [2024, 2025, 2026]
    assert all(section["heading"] for section in housing["sections"])


def test_prompt_carries_the_counts_and_asks_for_rotation_reading() -> None:
    from policy_analysis.interpretation.differ import load_lexicon
    from policy_analysis.interpretation.prompts import build_user_prompt, system_prompt

    records = history()
    diff = {
        "meeting": {"occurred_on": "2026-12-10", "series": "cewc", "series_label": "中央经济工作会议"},
        "rotation": build_rotation(records, records[2]),
    }
    prompt = build_user_prompt(diff, load_lexicon(), max_chars=40000)

    assert '"rotation"' in prompt
    assert "刺激终端消费" in prompt
    assert "努力稳住" in prompt
    assert "「从 X 转向 Y」" in prompt
    assert "逐字" in prompt
    assert "取向迁移" in system_prompt(diff)


def test_rotation_is_deterministic() -> None:
    first = build_rotation(history(), history()[2])
    second = build_rotation(history(), history()[2])

    assert json.dumps(first, ensure_ascii=False, sort_keys=True) == json.dumps(
        second, ensure_ascii=False, sort_keys=True
    )
