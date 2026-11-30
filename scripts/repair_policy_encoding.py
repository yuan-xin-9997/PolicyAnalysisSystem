"""Audit stored policy text and restore damaged bodies from authoritative copies."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

from policy_analysis.collectors.base import ExtractedArticle, WebFetchClientError
from policy_analysis.collectors.csrc import CsrcCollector
from policy_analysis.collectors.encoding import has_corrupted_text
from policy_analysis.collectors.webfetch import WebFetchClient
from policy_analysis.collectors.xinhua import BEIJING, XinhuaCollector
from policy_analysis.core.settings import AppSettings, load_settings
from policy_analysis.policies.occurrence import clean_title, normalized_text
from policy_analysis.sources.url_validation import normalized_http_hostname

from scripts.deployment import environment

PROJECT_ROOT = Path(__file__).resolve().parents[1]
HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
ADAPTERS = {"xinhua": XinhuaCollector, "csrc": CsrcCollector}


class WebFetch(Protocol):
    def fetch_artifact_text(self, artifact_id: str) -> str: ...
    def extract_article(self, url: str) -> ExtractedArticle: ...
    def fetch_text(self, url: str) -> str: ...


@dataclass(frozen=True)
class Recovery:
    body: str
    artifact_id: str
    source: str
    fetched_at: str | None = None


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _metadata_issues(policies: list[sqlite3.Row]) -> list[dict[str, object]]:
    issues = []
    for policy in policies:
        fields = [
            field for field in ("title", "publisher", "canonical_url") if has_corrupted_text(policy[field])
        ]
        if fields:
            issues.append({"policy_id": policy["id"], "fields": fields})
    return issues


def _usable_body(candidate: str, broken: str) -> bool:
    # A valid short error/consent page can contain Han characters. Reject very
    # short substitutes for the original, even when their encoding is sound.
    minimum = max(20, len(normalized_text(broken)) * 0.4)
    return len(HAN.findall(candidate)) >= minimum and not has_corrupted_text(candidate)


def _history_recovery(revisions: list[sqlite3.Row], broken: str) -> Recovery | None:
    for revision in revisions:
        body = revision["content_text"]
        if _usable_body(body, broken) and _sha256(body) == revision["content_hash"]:
            return Recovery(body, revision["webfetch_artifact_id"], "revision")
    return None


def _artifact_paragraphs(webfetch: WebFetch, collector: XinhuaCollector, artifact_id: str) -> str:
    try:
        return collector.paragraph_body(webfetch.fetch_artifact_text(artifact_id))
    except (WebFetchClientError, ValueError):
        return ""


def _network_recovery(webfetch: WebFetch, policy: sqlite3.Row) -> Recovery | None:
    collector_type = ADAPTERS.get(policy["adapter_type"])
    if collector_type is None:
        return None
    try:
        allowed_domains = set(json.loads(policy["allowed_domains_json"]))
        url = policy["canonical_url"]
        collector = collector_type(allowed_domains, (policy["title"],), (), 1)
        if normalized_http_hostname(url) not in collector.allowed_domains:
            return None
        published = datetime.fromisoformat(policy["published_at"]).astimezone(BEIJING)
    except (TypeError, ValueError):
        return None

    broken = policy["content_text"]
    artifact_id = policy["webfetch_artifact_id"]
    historical = _artifact_paragraphs(webfetch, collector, artifact_id)
    if _usable_body(historical, broken):
        return Recovery(historical, artifact_id, "webfetch-artifact")

    try:
        article = webfetch.extract_article(url)
        extracted = collector.classify(url, article, published - timedelta(days=1))
    except (WebFetchClientError, ValueError):
        return None
    if (
        has_corrupted_text(extracted.title)
        or normalized_text(clean_title(extracted.title)) != normalized_text(clean_title(policy["title"]))
        or extracted.published_at is None
        or extracted.published_at.date() != published.date()
    ):
        return None

    fetched_at = datetime.now(UTC).isoformat()
    paragraphs = _artifact_paragraphs(webfetch, collector, article.artifact_id)
    if _usable_body(paragraphs, broken):
        return Recovery(paragraphs, article.artifact_id, "webfetch-raw", fetched_at)
    try:
        paragraphs = collector.paragraph_body(webfetch.fetch_text(url))
    except (WebFetchClientError, ValueError):
        paragraphs = ""
    if _usable_body(paragraphs, broken) and normalized_text(paragraphs) in normalized_text(extracted.content):
        return Recovery(paragraphs, article.artifact_id, "webfetch-paragraphs", fetched_at)
    if _usable_body(extracted.content, broken):
        return Recovery(extracted.content, article.artifact_id, "webfetch-extract", fetched_at)
    return None


def _write_recovery(db: sqlite3.Connection, policy: sqlite3.Row, recovery: Recovery) -> bool:
    now = datetime.now(UTC).isoformat()
    crawled_at = max(policy["last_crawled_at"], recovery.fetched_at or policy["last_crawled_at"])
    with db:
        updated = db.execute(
            """
            UPDATE policies
            SET content_text = ?, content_hash = ?, webfetch_artifact_id = ?,
                updated_at = ?, last_crawled_at = ?
            WHERE id = ? AND source_id = ? AND canonical_url = ? AND title = ? AND published_at = ?
              AND content_text = ? AND content_hash = ? AND webfetch_artifact_id = ?
              AND updated_at = ? AND last_crawled_at = ?
            """,
            (
                recovery.body,
                _sha256(recovery.body),
                recovery.artifact_id,
                now,
                crawled_at,
                policy["id"],
                policy["source_id"],
                policy["canonical_url"],
                policy["title"],
                policy["published_at"],
                policy["content_text"],
                policy["content_hash"],
                policy["webfetch_artifact_id"],
                policy["updated_at"],
                policy["last_crawled_at"],
            ),
        )
        if updated.rowcount != 1:
            return False
        db.execute(
            """
            INSERT INTO policy_revisions
                (policy_id, content_text, content_hash, webfetch_artifact_id, replaced_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                policy["id"],
                policy["content_text"],
                policy["content_hash"],
                policy["webfetch_artifact_id"],
                now,
            ),
        )
    return True


def _analysis_issues(
    db: sqlite3.Connection,
    *,
    policy_id: int | None,
    affected: set[int],
) -> dict[str, list[int]]:
    linked_tasks = {
        row["task_id"]
        for row in db.execute("SELECT task_id, policy_id FROM analysis_task_policies")
        if row["policy_id"] in affected
    }
    related_tasks = linked_tasks if policy_id is not None else None
    tables = {
        "analysis_word_results": ("word",),
        "analysis_word_relations": ("word1", "word2"),
        "analysis_comparison_reports": ("report_json",),
    }
    corrupted_results = {
        row["task_id"]
        for table, columns in tables.items()
        for row in db.execute(f"SELECT task_id, {', '.join(columns)} FROM {table}")
        if (related_tasks is None or row["task_id"] in related_tasks)
        and any(has_corrupted_text(row[column]) for column in columns)
    }
    issues = {
        "analysis_task_ids": sorted(linked_tasks | corrupted_results),
        "corrupted_analysis_task_ids": sorted(corrupted_results),
    }
    if policy_id is None:
        for table in ("analysis_task_logs", "crawl_task_logs"):
            issues[f"corrupted_{table}_ids"] = [
                row["id"]
                for row in db.execute(f"SELECT id, message, context_json FROM {table} ORDER BY id")
                if has_corrupted_text(row["message"]) or has_corrupted_text(row["context_json"])
            ]
    return issues


def _scan(
    db: sqlite3.Connection,
    policy_id: int | None,
) -> tuple[list[sqlite3.Row], dict[int, list[sqlite3.Row]], dict[str, object]]:
    clauses = ("", ()) if policy_id is None else ("WHERE policies.id = ?", (policy_id,))
    policies = db.execute(
        """SELECT policies.*, sources.adapter_type, sources.allowed_domains_json
           FROM policies JOIN sources ON sources.id = policies.source_id
        """
        + clauses[0]
        + " ORDER BY policies.id",
        clauses[1],
    ).fetchall()
    revisions_clause = "" if policy_id is None else "WHERE policy_id = ?"
    revisions: dict[int, list[sqlite3.Row]] = {}
    for row in db.execute(
        f"SELECT * FROM policy_revisions {revisions_clause} ORDER BY replaced_at DESC, id DESC",
        clauses[1],
    ):
        revisions.setdefault(row["policy_id"], []).append(row)

    broken_bodies = [policy for policy in policies if has_corrupted_text(policy["content_text"])]
    metadata_issues = _metadata_issues(policies)
    damaged_revisions = [
        row for history in revisions.values() for row in history if has_corrupted_text(row["content_text"])
    ]
    affected = {policy["id"] for policy in broken_bodies}
    related = affected | {row["policy_id"] for row in damaged_revisions}
    report = {
        "scanned_policies": len(policies),
        "scanned_revisions": sum(map(len, revisions.values())),
        "corrupted_body_ids": sorted(affected),
        "metadata_issues": metadata_issues,
        "corrupted_revision_ids": sorted(row["id"] for row in damaged_revisions),
        **_analysis_issues(db, policy_id=policy_id, affected=related),
    }
    return broken_bodies, revisions, report


def _settings(args: argparse.Namespace) -> AppSettings:
    root = args.project_root.resolve()
    config = args.config or root / "src/config/app.json"
    return load_settings(config, root, environment(root))


def main(argv: list[str] | None = None, *, webfetch: WebFetch | None = None) -> int:
    parser = argparse.ArgumentParser(description="盘点政策文字乱码并恢复有可靠原稿的正文。默认只读。")
    parser.add_argument("--db", type=Path, help="直接指定 SQLite 文件，默认使用应用配置。")
    parser.add_argument("--config", type=Path, help="应用配置文件，默认从项目根目录加载。")
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--policy-id", type=int, help="只检查指定政策及相关历史记录。")
    parser.add_argument("--refetch", action="store_true", help="允许通过 WebFetch 读取存档或重新抓取。")
    parser.add_argument("--apply", action="store_true", help="将确认可恢复的正文写入数据库。")
    args = parser.parse_args(argv)
    if args.policy_id is not None and args.policy_id <= 0:
        parser.error("--policy-id 必须是正整数")

    settings = None if args.db else _settings(args)
    db_path = args.db.expanduser().resolve() if args.db else settings.database.path.resolve()
    if not db_path.is_file():
        print(f"数据库不存在: {db_path}", file=sys.stderr)
        return 1

    mode = "rw" if args.apply else "ro"
    try:
        with ExitStack() as stack:
            db = sqlite3.connect(f"{db_path.as_uri()}?mode={mode}", uri=True)
            stack.callback(db.close)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            broken, revisions, report = _scan(db, args.policy_id)
            if args.policy_id is not None and not report["scanned_policies"]:
                print("指定政策不存在。", file=sys.stderr)
                return 1
            if args.refetch and broken and webfetch is None:
                settings = settings or _settings(args)
                key = settings.webfetch.api_key.get_secret_value().strip()
                if not settings.webfetch.base_url.strip() or not key:
                    print("WebFetch 服务未配置，无法执行 --refetch。", file=sys.stderr)
                    return 1
                webfetch = stack.enter_context(
                    WebFetchClient(
                        settings.webfetch.base_url,
                        key,
                        timeout_seconds=settings.webfetch.timeout_seconds,
                        max_attempts=settings.tasks.retry_attempts,
                    )
                )

            repairs = []
            unresolved = []
            for policy in broken:
                policy_id = policy["id"]
                recovery = _network_recovery(webfetch, policy) if args.refetch and webfetch else None
                recovery = recovery or _history_recovery(revisions.get(policy_id, []), policy["content_text"])
                if recovery is None:
                    unresolved.append(policy_id)
                    continue
                status = "preview"
                if args.apply:
                    status = "updated" if _write_recovery(db, policy, recovery) else "concurrent-change"
                    if status != "updated":
                        unresolved.append(policy_id)
                repairs.append({"policy_id": policy_id, "source": recovery.source, "status": status})

            print(
                json.dumps(
                    {
                        "mode": "apply" if args.apply else "audit",
                        **report,
                        "repairs": repairs,
                        "unresolved_body_ids": unresolved,
                    },
                    ensure_ascii=False,
                )
            )
            return 2 if args.apply and (unresolved or report["metadata_issues"]) else 0
    except sqlite3.Error as error:
        print(f"SQLite 盘点/修复失败：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
