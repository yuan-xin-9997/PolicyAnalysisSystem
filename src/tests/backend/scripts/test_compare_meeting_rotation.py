from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from policy_analysis.core.database import build_engine, session_factory
from policy_analysis.sources.bootstrap import bootstrap_default_catalog

PROJECT_ROOT = Path(__file__).resolve().parents[4]

# The CEWC gate only accepts real communiqués (>= 600 汉字), so the fixtures are
# padded with neutral prose that carries no tracked domain term.
NEUTRAL = "要坚持稳中求进工作总基调，完整准确全面贯彻新发展理念，加快构建新发展格局，着力推动高质量发展。"

TEXT_2025 = "\n".join(
    [
        "新华社北京12月11日电 中央经济工作会议12月10日至11日在北京举行。",
        "会议指出，加力实施大规模设备更新，扩大制造业产能，推动交通、水利等基础设施投资，"
        "着力稳定房地产市场，因城施策控增量、去库存、优供给，扩大出口，办好自贸试验区。"
        "要发挥经济大省挑大梁作用。",
        NEUTRAL * 14,
    ]
)

TEXT_2026 = "\n".join(
    [
        "新华社北京12月10日电 中央经济工作会议12月9日至10日在北京举行。",
        "会议指出，优化实施消费品以旧换新，扩大服务消费，推动现房销售，努力稳住房地产市场，"
        "适当扩大进口，稳步推进人民币国际化，构建就业友好型发展方式。"
        "要推动消费扩容提质，促进投资止跌回稳。",
        NEUTRAL * 14,
    ]
)


@pytest.fixture
def cewc_db(tmp_path: Path) -> Path:
    path = tmp_path / "rotation.sqlite3"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["database_path"] = path
    command.upgrade(config, "head")
    engine = build_engine(path)
    try:
        bootstrap_default_catalog(session_factory(engine))
    finally:
        engine.dispose()
    category = _category_id(path)
    with sqlite3.connect(path) as db:
        source = db.execute("SELECT id FROM sources WHERE code = 'xinhua'").fetchone()[0]
        for day, text in (("2025-12-11", TEXT_2025), ("2026-12-10", TEXT_2026)):
            db.execute(
                """INSERT INTO policies
                   (source_id, category_id, title, canonical_url, publisher, occurred_on, published_at,
                    content_text, content_hash, webfetch_artifact_id, first_crawled_at, last_crawled_at,
                    created_at, updated_at)
                   VALUES (?, ?, ?, ?, '新华社', ?, ?, ?, ?, 'art',
                           ?, ?, ?, ?)""",
                (
                    source,
                    category,
                    f"中央经济工作会议在北京举行 {day}",
                    f"https://www.news.cn/politics/{day}.html",
                    day,
                    f"{day}T12:00:00+00:00",
                    text,
                    hashlib.sha256(text.encode()).hexdigest(),
                    f"{day}T12:00:00+00:00",
                    f"{day}T12:00:00+00:00",
                    f"{day}T12:00:00+00:00",
                    f"{day}T12:00:00+00:00",
                ),
            )
    return path


def _category_id(path: Path) -> int:
    with sqlite3.connect(path) as db:
        row = db.execute("SELECT id FROM policy_categories WHERE name = '中央经济工作会议'").fetchone()
    assert row is not None
    return int(row[0])


def test_cli_prints_the_rotation_table(cewc_db: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from scripts import compare_meeting_rotation

    assert compare_meeting_rotation.main(["--db", str(cewc_db), "--series", "cewc"]) == 0

    out = capsys.readouterr().out
    assert "| 领域 |" in out
    assert "消费与产能" in out
    assert "定向" not in out


def test_cli_json_output_has_candidates(cewc_db: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from scripts import compare_meeting_rotation

    assert compare_meeting_rotation.main(["--db", str(cewc_db), "--series", "cewc", "--json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert [item["year"] for item in payload["years"]] == [2025, 2026]
    assert any(item["domain"] == "demand" for item in payload["candidates"])


def test_cli_reports_a_missing_year(cewc_db: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from scripts import compare_meeting_rotation

    assert compare_meeting_rotation.main(["--db", str(cewc_db), "--series", "cewc", "--year", "2019"]) == 1

    assert "2019" in capsys.readouterr().err
