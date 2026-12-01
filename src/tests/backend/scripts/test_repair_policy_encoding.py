from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from policy_analysis.collectors.base import ExtractedArticle, WebFetchClientError

PROJECT_ROOT = Path(__file__).resolve().parents[4]
PUBLISHED = "2024-07-18T08:35:00+00:00"
TITLE = "中国共产党第二十届中央委员会第三次全体会议公报"
ORIGINAL = (
    "新华社北京7月18日电\n"
    "会议审议通过了关于进一步全面深化改革、推进中国式现代化的决定。"
    "会议指出，要贯彻新发展理念，推进高质量发展，完善宏观经济治理。"
)
BROKEN = ORIGINAL.encode("gb18030").decode("utf-8", errors="replace")
URL = "https://politics.people.com.cn/n1/2024/0718/c1001-40280318.html"


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.fixture
def encoding_db(tmp_path, monkeypatch):
    path = tmp_path / "encoding.sqlite3"
    monkeypatch.setenv("POLICY_ANALYSIS_DATABASE__PATH", str(path))
    command.upgrade(Config(str(PROJECT_ROOT / "alembic.ini")), "head")
    with sqlite3.connect(path) as db:
        db.execute(
            """INSERT INTO sources
            (id, code, name, organization, base_url, adapter_type, allowed_domains_json, is_active)
            VALUES (1, 'people', '人民网', '人民网', 'https://politics.people.com.cn/', 'xinhua',
                    '["politics.people.com.cn"]', 1)""",
        )
        db.execute(
            """INSERT INTO policy_categories
            (id, code, name, is_active) VALUES (1, 'communique', '中央委员会公报', 1)""",
        )
        for policy_id, title, url, body in (
            (73, TITLE, URL, BROKEN),
            (74, "另一篇干净政策", URL + "?other=1", "区域经济工作座谈会召开。"),
            (75, "元数据标题�损坏", URL + "?other=2", "正文仍然完好。"),
        ):
            db.execute(
                """INSERT INTO policies
                (id, source_id, category_id, title, canonical_url, publisher, published_at,
                 content_text, content_hash, webfetch_artifact_id, created_at, updated_at,
                 first_crawled_at, last_crawled_at)
                VALUES (?, 1, 1, ?, ?, '新华社', ?, ?, ?, 'before', ?, ?, ?, ?)""",
                (policy_id, title, url, PUBLISHED, body, _hash(body), *([PUBLISHED] * 4)),
            )
        db.execute(
            """INSERT INTO analysis_tasks
            (id, status, policy_count, request_snapshot_json, created_at)
            VALUES (1, 'succeeded', 1, '{}', ?)""",
            (PUBLISHED,),
        )
        db.execute(
            "INSERT INTO analysis_task_policies(task_id, policy_id, created_at) VALUES (1, 73, ?)",
            (PUBLISHED,),
        )
        db.execute(
            """INSERT INTO analysis_tasks
            (id, status, policy_count, request_snapshot_json, created_at)
            VALUES (2, 'succeeded', 1, '{}', ?)""",
            (PUBLISHED,),
        )
        db.execute(
            """INSERT INTO analysis_word_results
            (task_id, policy_id, word, frequency, tfidf, created_at)
            VALUES (2, 74, '错误�词', 1, 1.0, ?)""",
            (PUBLISHED,),
        )
    return path


def _history(path: Path, body: str, artifact: str, hash_override: str | None = None) -> None:
    with sqlite3.connect(path) as db:
        db.execute(
            """INSERT INTO policy_revisions
            (policy_id, content_text, content_hash, webfetch_artifact_id, replaced_at)
            VALUES (73, ?, ?, ?, ?)""",
            (body, hash_override or _hash(body), artifact, PUBLISHED),
        )


def _policy(path: Path) -> tuple:
    with sqlite3.connect(path) as db:
        return db.execute(
            """SELECT title, canonical_url, content_text, content_hash, webfetch_artifact_id,
                      updated_at, last_crawled_at FROM policies WHERE id = 73"""
        ).fetchone()


class _WebFetch:
    def __init__(self, title: str = TITLE, content: str = ORIGINAL, html: str | None = None):
        self.title = title
        self.content = content
        self.html = (
            html
            if html is not None
            else (
                '<div id="rm_txt_zw">'
                + "".join(f"<p>{part}</p>" for part in ORIGINAL.splitlines())
                + "</div>"
            )
        )
        self.calls = []

    def fetch_artifact_text(self, artifact_id: str) -> str:
        self.calls.append(("artifact", artifact_id))
        raise WebFetchClientError(code="WEBFETCH_NOT_FOUND", message="simulated", retryable=False)

    def extract_article(self, url: str) -> ExtractedArticle:
        self.calls.append(("extract", url))
        return ExtractedArticle("request", "fresh", self.title, self.content, "新华社", PUBLISHED)

    def fetch_text(self, url: str) -> str:
        self.calls.append(("html", url))
        return self.html


def test_default_audit_reports_stored_corruption_without_writing(encoding_db, capsys) -> None:
    from scripts.repair_policy_encoding import main

    _history(encoding_db, ORIGINAL, "usable")
    before = encoding_db.read_bytes()

    assert main(["--db", str(encoding_db)]) == 0

    report = json.loads(capsys.readouterr().out)
    assert report["scanned_policies"] == 3
    assert report["corrupted_body_ids"] == [73]
    assert report["metadata_issues"] == [{"policy_id": 75, "fields": ["title"]}]
    assert report["analysis_task_ids"] == [1, 2]
    assert report["repairs"] == [{"policy_id": 73, "source": "revision", "status": "preview"}]
    assert encoding_db.read_bytes() == before
    assert _policy(encoding_db)[2] == BROKEN


def test_restores_latest_valid_revision_keeps_audit_and_syncs_fts(encoding_db, capsys) -> None:
    from scripts.repair_policy_encoding import main

    _history(encoding_db, ORIGINAL, "usable")
    _history(encoding_db, "正文已损坏" + BROKEN, "corrupt")
    _history(encoding_db, "这段正文看起来正确，实际校验不通过。", "wrong-hash", "wrong")
    options = ["--db", str(encoding_db), "--policy-id", "73", "--apply"]

    assert main(options) == 0
    assert json.loads(capsys.readouterr().out)["repairs"] == [
        {"policy_id": 73, "source": "revision", "status": "updated"}
    ]
    row = _policy(encoding_db)
    assert row[:5] == (TITLE, URL, ORIGINAL, _hash(ORIGINAL), "usable")
    assert datetime.fromisoformat(row[5]) > datetime.fromisoformat(PUBLISHED)
    assert row[6] == PUBLISHED
    with sqlite3.connect(encoding_db) as db:
        assert db.execute(
            "SELECT rowid FROM policies_fts WHERE policies_fts MATCH ?", ("宏观经济治理",)
        ).fetchall() == [(73,)]
        assert db.execute(
            "SELECT content_text, webfetch_artifact_id FROM policy_revisions ORDER BY id DESC LIMIT 1"
        ).fetchone() == (BROKEN, "before")
        other_body = db.execute("SELECT content_text FROM policies WHERE id = 74").fetchone()[0]
        assert other_body == "区域经济工作座谈会召开。"

    assert main(options) == 0
    assert json.loads(capsys.readouterr().out)["corrupted_body_ids"] == []
    with sqlite3.connect(encoding_db) as db:
        assert db.execute("SELECT count(*) FROM policy_revisions").fetchone() == (4,)


def test_refetch_accepts_only_matching_article_and_clean_paragraphs(encoding_db, capsys) -> None:
    from scripts.repair_policy_encoding import main

    options = ["--db", str(encoding_db), "--refetch", "--policy-id", "73", "--apply"]
    wrong_page = _WebFetch(title="另一个页面的标题")
    assert main(options, webfetch=wrong_page) == 2
    assert _policy(encoding_db)[2] == BROKEN
    assert json.loads(capsys.readouterr().out)["unresolved_body_ids"] == [73]

    expected_page = _WebFetch(content=ORIGINAL.replace("\n", " "))
    assert main(options, webfetch=expected_page) == 0
    assert _policy(encoding_db)[2:5] == (ORIGINAL, _hash(ORIGINAL), "fresh")
    assert datetime.fromisoformat(_policy(encoding_db)[6]) > datetime.fromisoformat(PUBLISHED)
    assert expected_page.calls == [
        ("artifact", "before"),
        ("extract", URL),
        ("artifact", "fresh"),
        ("html", URL),
    ]


def test_refetch_rejects_corrupted_html_and_uses_matching_clean_extract(encoding_db, capsys) -> None:
    from scripts.repair_policy_encoding import main

    clean_extract = ORIGINAL.replace("\n", " ")
    source = _WebFetch(content=clean_extract, html=f'<div id="rm_txt_zw"><p>{BROKEN}</p></div>')
    options = ["--db", str(encoding_db), "--refetch", "--policy-id", "73", "--apply"]
    assert main(options, webfetch=source) == 0
    assert _policy(encoding_db)[2] == clean_extract
    assert json.loads(capsys.readouterr().out)["repairs"][0]["source"] == "webfetch-extract"


def test_refetch_uses_saved_raw_artifact_before_fetching_a_new_article(encoding_db, capsys) -> None:
    from scripts.repair_policy_encoding import main

    class RawArtifact(_WebFetch):
        def fetch_artifact_text(self, artifact_id):
            self.calls.append(("artifact", artifact_id))
            return self.html

    source = RawArtifact()
    options = ["--db", str(encoding_db), "--refetch", "--policy-id", "73", "--apply"]
    assert main(options, webfetch=source) == 0
    assert _policy(encoding_db)[2:5] == (ORIGINAL, _hash(ORIGINAL), "before")
    assert _policy(encoding_db)[6] == PUBLISHED
    assert source.calls == [("artifact", "before")]
    assert json.loads(capsys.readouterr().out)["repairs"][0]["source"] == "webfetch-artifact"


@pytest.mark.parametrize("use_artifact", [False, True])
def test_restores_verified_source_when_mojibake_inflates_stored_length(
    encoding_db, capsys, use_artifact
) -> None:
    from scripts.repair_policy_encoding import main

    original = "新华社北京报道，会议强调推动经济持续健康发展。" * 20
    broken = original.encode().decode("cp1252", errors="replace")
    assert len(broken) == 3 * len(original)
    with sqlite3.connect(encoding_db) as db:
        db.execute(
            "UPDATE policies SET content_text = ?, content_hash = ? WHERE id = 73",
            (broken, _hash(broken)),
        )

    class RawArtifact(_WebFetch):
        def fetch_artifact_text(self, artifact_id):
            self.calls.append(("artifact", artifact_id))
            return f'<div id="rm_txt_zw"><p>{original}</p></div>'

    options = ["--db", str(encoding_db), "--policy-id", "73", "--apply"]
    if use_artifact:
        source = RawArtifact()
        assert main([*options, "--refetch"], webfetch=source) == 0
        assert json.loads(capsys.readouterr().out)["repairs"][0]["source"] == "webfetch-artifact"
        assert source.calls == [("artifact", "before")]
    else:
        _history(encoding_db, original, "verified-revision")
        assert main(options) == 0
        assert json.loads(capsys.readouterr().out)["repairs"][0]["source"] == "revision"
    assert _policy(encoding_db)[2:4] == (original, _hash(original))


def test_apply_preserves_newer_content_after_refetch_race(encoding_db, capsys) -> None:
    from scripts.repair_policy_encoding import main

    newer = ORIGINAL + "出版方补充修订。"

    class ConcurrentFetch(_WebFetch):
        def fetch_text(self, url):
            with sqlite3.connect(encoding_db) as db:
                db.execute(
                    "UPDATE policies SET content_text = ?, content_hash = ? WHERE id = 73",
                    (newer, _hash(newer)),
                )
            return super().fetch_text(url)

    options = ["--db", str(encoding_db), "--refetch", "--policy-id", "73", "--apply"]
    assert main(options, webfetch=ConcurrentFetch()) == 2
    assert json.loads(capsys.readouterr().out)["repairs"][0]["status"] == "concurrent-change"
    assert _policy(encoding_db)[2] == newer
    with sqlite3.connect(encoding_db) as db:
        assert db.execute("SELECT count(*) FROM policy_revisions").fetchone() == (0,)
