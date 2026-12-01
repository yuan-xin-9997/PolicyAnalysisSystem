from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from policy_analysis.collectors.base import ExtractedArticle
from policy_analysis.core.database import build_engine, session_factory
from policy_analysis.sources.bootstrap import PLENUM_OFFICIAL_ARCHIVE_SPEC, bootstrap_default_catalog

PROJECT_ROOT = Path(__file__).resolve().parents[4]
LEGACY_URL = "https://www.jjckb.cn/wzpd/2007-10/23/content_70963.htm"
NEW_URL = "https://www.wzdj.gov.cn/system/2007/10/23/100424362.shtml"
BODY_TITLE = "中国共产党第十七届中央委员会第一次全体会议公报"
TIME_URL = "https://cpc.people.com.cn/n1/2024/0718/c64094-40280555.html"
TIME_TITLE = "中国共产党第二十届中央委员会第三次全体会议公报"
ORIGINAL_CONTENT = f"{BODY_TITLE}\n公报报道摘要及现场采访内容[详情]"
NEW_CONTENT = "中央军事委员会组成人员、中央纪律检查委员会书记及常务委员会委员蔡继华。"
TIME_BEFORE = "2024-07-17T16:00:00+00:00"
TIME_AFTER = "2024-07-18T08:35:00+00:00"


class _WebFetch:
    def __init__(self, *, reliable_clock: bool = True) -> None:
        self.reliable_clock = reliable_clock

    def extract_article(self, url: str) -> ExtractedArticle:
        return ExtractedArticle("request", "new-artifact", "", "", "", "")

    def fetch_artifact_text(self, artifact: str) -> str:
        raise ValueError("use HTTP page fixture")

    def fetch_text(self, url: str, *, mode: str = "auto") -> str:
        if url == NEW_URL:
            return (
                f'<div id="zoom"><p>{BODY_TITLE}</p>'
                f"<p>（2007年10月22日{BODY_TITLE.removesuffix('公报')}通过）</p>"
                f"<p>{NEW_CONTENT * 2}</p></div>"
            )
        clock = "16:35" if self.reliable_clock else ""
        return (
            f"<header>2024年7月18日{clock}来源：新华社</header>"
            f'<div id="zoom"><p>{TIME_TITLE}</p>'
            f"<p>（2024年7月18日{TIME_TITLE.removesuffix('公报')}通过）</p>"
            f"<p>{'政策正文已经恢复并保持不变。' * 4}</p></div>"
        )


@pytest.fixture
def archive_db(tmp_path: Path) -> Path:
    path = tmp_path / "archive.sqlite3"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["database_path"] = path
    command.upgrade(config, "head")
    engine = build_engine(path)
    try:
        bootstrap_default_catalog(session_factory(engine))
    finally:
        engine.dispose()
    with sqlite3.connect(path) as db:
        rule, category, archive_source = db.execute(
            """SELECT r.id, r.category_id, s.id FROM collection_rules r
               JOIN sources s ON s.id = r.source_id WHERE s.code = ?""",
            (PLENUM_OFFICIAL_ARCHIVE_SPEC.source_code,),
        ).fetchone()
        people_source = db.execute("SELECT id FROM sources WHERE code = 'people'").fetchone()[0]
        for policy_id, source, title, url, occurred, published, content in (
            (
                419,
                archive_source,
                BODY_TITLE,
                LEGACY_URL,
                "2007-10-22",
                "2007-10-21T16:00:00+00:00",
                ORIGINAL_CONTENT,
            ),
            (73, people_source, TIME_TITLE, TIME_URL, "2024-07-18", TIME_BEFORE, "已恢复正文。"),
        ):
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            db.execute(
                """INSERT INTO policies
                   (id, source_id, category_id, title, canonical_url, publisher, occurred_on, published_at,
                    content_text, content_hash, webfetch_artifact_id, first_crawled_at, last_crawled_at,
                    created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, '新华社', ?, ?, ?, ?, 'before',
                           '2026-11-30T12:00:00+00:00', '2026-11-30T12:00:00+00:00',
                           '2026-11-30T12:00:00+00:00', '2026-11-30T12:00:00+00:00')""",
                (policy_id, source, category, title, url, occurred, published, content, digest),
            )
        db.execute(
            """INSERT INTO seed_urls
               (rule_id, url, expected_title, expected_published_date, is_verified, created_at)
               VALUES (?, ?, ?, '2007-10-22', 1, '2026-11-30T12:00:00+00:00')""",
            (rule, LEGACY_URL, BODY_TITLE),
        )
    return path


def test_repair_previews_and_applies_without_changing_policy_ids(archive_db: Path) -> None:
    from scripts import repair_plenum_archive

    args = ["--db", str(archive_db)]
    webfetch = _WebFetch()

    assert repair_plenum_archive.main(args, webfetch=webfetch) == 0
    with sqlite3.connect(archive_db) as db:
        assert db.execute("SELECT canonical_url FROM policies WHERE id=419").fetchone() == (LEGACY_URL,)
        assert db.execute("SELECT published_at FROM policies WHERE id=73").fetchone() == (TIME_BEFORE,)
        assert db.execute("SELECT 1 FROM seed_urls WHERE url=?", (LEGACY_URL,)).fetchone()

    assert repair_plenum_archive.main([*args, "--apply"], webfetch=webfetch) == 0
    assert repair_plenum_archive.main([*args, "--apply"], webfetch=webfetch) == 0
    with sqlite3.connect(archive_db) as db:
        canonical, content, digest = db.execute(
            "SELECT canonical_url, content_text, content_hash FROM policies WHERE id=419"
        ).fetchone()
        assert canonical == NEW_URL
        assert NEW_CONTENT in content and "[详情]" not in content
        assert digest == hashlib.sha256(content.encode("utf-8")).hexdigest()
        assert db.execute(
            "SELECT published_at, occurred_on, content_text FROM policies WHERE id=73"
        ).fetchone() == (
            TIME_AFTER,
            "2024-07-18",
            "已恢复正文。",
        )
        assert db.execute("SELECT policy_id, content_text FROM policy_revisions").fetchall() == [
            (419, ORIGINAL_CONTENT)
        ]
        assert db.execute("SELECT 1 FROM seed_urls WHERE url=?", (LEGACY_URL,)).fetchone() is None
        assert db.execute("SELECT 1 FROM seed_urls WHERE url=?", (NEW_URL,)).fetchone()
        assert db.execute("SELECT rowid FROM policies_fts WHERE policies_fts MATCH '蔡继华'").fetchall() == [
            (419,)
        ]
        assert (
            db.execute("SELECT rowid FROM policies_fts WHERE policies_fts MATCH '现场采访'").fetchall() == []
        )


def test_repair_leaves_both_records_when_source_timestamp_cannot_be_verified(archive_db: Path) -> None:
    from scripts import repair_plenum_archive

    assert (
        repair_plenum_archive.main(
            ["--db", str(archive_db), "--apply"], webfetch=_WebFetch(reliable_clock=False)
        )
        != 0
    )
    with sqlite3.connect(archive_db) as db:
        assert db.execute("SELECT canonical_url FROM policies WHERE id=419").fetchone() == (LEGACY_URL,)
        assert db.execute("SELECT published_at FROM policies WHERE id=73").fetchone() == (TIME_BEFORE,)
        assert db.execute("SELECT 1 FROM seed_urls WHERE url=?", (LEGACY_URL,)).fetchone()
