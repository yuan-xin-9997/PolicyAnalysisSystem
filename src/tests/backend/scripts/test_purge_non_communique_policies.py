from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from policy_analysis.core.database import build_engine, session_factory
from policy_analysis.sources.bootstrap import CEWC_SPEC, bootstrap_default_catalog

PROJECT_ROOT = Path(__file__).resolve().parents[4]
CREDENTIAL_URL = "https://www.12371.cn/2026/12/10/ARTI1765333333333333.shtml"
SIDE_STORY_TITLE = (
    "聚焦中央经济工作会议·现场丨稳中求进真抓实干 奋力开创高质量发展新局面"
    "——与会同志谈贯彻落实中央经济工作会议精神"
)
CAPTION_TEXT = "12月9日至10日，中央经济工作会议在北京举行。新华社记者 燕雁 摄"
COMMUNIQUE_TEXT = "中央经济工作会议在北京举行\n\n" + "会议强调，做好明年经济工作。" * 150


@pytest.fixture
def cewc_db(tmp_path: Path) -> Path:
    path = tmp_path / "cewc.sqlite3"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["database_path"] = path
    command.upgrade(config, "head")
    engine = build_engine(path)
    try:
        bootstrap_default_catalog(session_factory(engine))
    finally:
        engine.dispose()
    with sqlite3.connect(path) as db:
        rule, category, source = db.execute(
            """SELECT r.id, r.category_id, s.id FROM collection_rules r
               JOIN sources s ON s.id = r.source_id WHERE r.name = ?""",
            (CEWC_SPEC.rule_name,),
        ).fetchone()
        for title, content, occurred in (
            ("中央经济工作会议在北京举行 习近平发表重要讲话", COMMUNIQUE_TEXT, "2026-12-10"),
            ("习近平出席中央经济工作会议并发表重要讲话", CAPTION_TEXT, "2026-12-10"),
            (SIDE_STORY_TITLE, "与会者表示。" * 400, "2026-12-10"),
        ):
            db.execute(
                """INSERT INTO policies
                   (source_id, category_id, title, canonical_url, publisher, occurred_on, published_at,
                    content_text, content_hash, webfetch_artifact_id, first_crawled_at, last_crawled_at,
                    created_at, updated_at)
                   VALUES (?, ?, ?, ?, '新华社', ?, '2026-12-10T12:00:00+00:00',
                           ?, ?, 'before',
                           '2026-12-10T12:00:00+00:00', '2026-12-10T12:00:00+00:00',
                           '2026-12-10T12:00:00+00:00', '2026-12-10T12:00:00+00:00')""",
                (
                    source,
                    category,
                    title,
                    f"{CREDENTIAL_URL}#{hashlib.sha256(title.encode()).hexdigest()[:8]}",
                    occurred,
                    content,
                    hashlib.sha256(content.encode()).hexdigest(),
                ),
            )
        _ = rule
    return path


def _ids(path: Path) -> list[tuple[int, str]]:
    with sqlite3.connect(path) as db:
        return db.execute("SELECT id, title FROM policies ORDER BY id").fetchall()


def test_purge_previews_then_deletes_only_non_communiques(cewc_db: Path) -> None:
    from scripts import purge_non_communique_policies

    assert purge_non_communique_policies.main(["--db", str(cewc_db)]) == 0
    assert len(_ids(cewc_db)) == 3

    backup = cewc_db.with_name("purged.json")
    assert purge_non_communique_policies.main(["--db", str(cewc_db), "--apply", "--backup", str(backup)]) == 0

    remaining = _ids(cewc_db)
    assert [title for _, title in remaining] == ["中央经济工作会议在北京举行 习近平发表重要讲话"]
    assert json.loads(backup.read_text(encoding="utf-8"))[0]["reason"].startswith("该篇正文仅")
    assert len(json.loads(backup.read_text(encoding="utf-8"))) == 2


def test_purge_is_idempotent(cewc_db: Path) -> None:
    from scripts import purge_non_communique_policies

    assert purge_non_communique_policies.main(["--db", str(cewc_db), "--apply"]) == 0
    assert purge_non_communique_policies.main(["--db", str(cewc_db), "--apply"]) == 0
    assert len(_ids(cewc_db)) == 1


def test_purge_detaches_rows_merged_into_a_purged_parent(cewc_db: Path) -> None:
    from scripts import purge_non_communique_policies

    with sqlite3.connect(cewc_db) as db:
        parent = db.execute("SELECT id FROM policies ORDER BY id LIMIT 1").fetchone()[0]
        child = db.execute("SELECT id FROM policies ORDER BY id LIMIT 1 OFFSET 2").fetchone()[0]
        db.execute("UPDATE policies SET merged_into_policy_id = ? WHERE id = ?", (parent, child))

    assert purge_non_communique_policies.main(["--db", str(cewc_db), "--apply"]) == 0

    with sqlite3.connect(cewc_db) as db:
        child = db.execute("SELECT id, merged_into_policy_id FROM policies ORDER BY id").fetchall()
    assert len(child) == 2
