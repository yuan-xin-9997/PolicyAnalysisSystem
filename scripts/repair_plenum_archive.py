"""Restore the verified source of one archived communiqué and one publication timestamp."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from contextlib import ExitStack, closing
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Protocol

from policy_analysis.collectors.base import ExtractedArticle, WebFetchClientError
from policy_analysis.collectors.plenum import classify_packaged_plenum
from policy_analysis.collectors.webfetch import WebFetchClient
from policy_analysis.collectors.xinhua import BEIJING, Classification
from policy_analysis.core.settings import load_settings
from policy_analysis.sources.bootstrap import (
    PLENUM_CATEGORY_CODE,
    PLENUM_CATEGORY_NAME,
    PLENUM_OFFICIAL_ARCHIVE_SPEC,
    PLENUM_PEOPLE_SPEC,
    load_seed_manifest,
)
from policy_analysis.sources.schemas import SeedUrlImport

from scripts.deployment import environment

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OLD_BODY_URL = "https://www.jjckb.cn/wzpd/2007-10/23/content_70963.htm"
BODY_TITLE = "中国共产党第十七届中央委员会第一次全体会议公报"
CLOCK_TITLE = "中国共产党第二十届中央委员会第三次全体会议公报"
SOURCE_CLOCK = time(16, 35)


class WebFetch(Protocol):
    def extract_article(self, url: str) -> ExtractedArticle: ...
    def fetch_artifact_text(self, artifact_id: str) -> str: ...
    def fetch_text(self, url: str, *, mode: str) -> str: ...


def _row(db: sqlite3.Connection, title: str, source: str) -> sqlite3.Row:
    rows = db.execute(
        """
        SELECT p.* FROM policies p
        JOIN policy_categories c ON c.id = p.category_id
        JOIN sources s ON s.id = p.source_id
        WHERE p.title = ? AND (c.code = ? OR c.name = ?) AND s.code = ?
          AND p.merged_into_policy_id IS NULL
        """,
        (title, PLENUM_CATEGORY_CODE, PLENUM_CATEGORY_NAME, source),
    ).fetchall()
    if len(rows) != 1:
        raise ValueError("无法唯一确认待修复政策。")
    return rows[0]


def _confirmation(client: WebFetch, seed: SeedUrlImport) -> Classification:
    article = client.extract_article(seed.url)
    try:
        html = client.fetch_artifact_text(article.artifact_id)
    except (WebFetchClientError, ValueError):
        html = client.fetch_text(seed.url, mode="http")
    result = classify_packaged_plenum(
        html, article, seed.url, seed.expected_title, seed.expected_published_date, 100
    )
    if (
        not result.accepted
        or result.published_at is None
        or result.published_at.date() != seed.expected_published_date
        or not result.artifact_id
    ):
        raise ValueError("无法通过官方来源核验正文或日期。")
    return result


def _body_repair_needed(policy: sqlite3.Row, seed: SeedUrlImport) -> bool:
    if policy["canonical_url"] == seed.url:
        return False
    if policy["canonical_url"] == OLD_BODY_URL and "[详情]" in policy["content_text"]:
        return True
    raise ValueError("待替换正文已变化，请人工核查。")


def _clock_repair_needed(policy: sqlite3.Row, seed: SeedUrlImport) -> bool:
    stamp = datetime.fromisoformat(policy["published_at"]).astimezone(BEIJING)
    if policy["canonical_url"] != seed.url or stamp.date() != seed.expected_published_date:
        raise ValueError("待修复发布时间的记录身份已变化，请人工核查。")
    if stamp.time() == SOURCE_CLOCK:
        return False
    if stamp.time() == time():
        return True
    raise ValueError("待修复发布时间已变化，请人工核查。")


def _checked_update(
    db: sqlite3.Connection, assignments: str, values: tuple[str, ...], policy: sqlite3.Row
) -> None:
    result = db.execute(
        f"""
        UPDATE policies SET {assignments}
        WHERE id = ? AND canonical_url = ? AND content_hash = ? AND published_at = ? AND updated_at = ?
          AND merged_into_policy_id IS NULL
        """,
        (
            *values,
            *(
                policy[field]
                for field in ("id", "canonical_url", "content_hash", "published_at", "updated_at")
            ),
        ),
    )
    if result.rowcount != 1:
        raise ValueError("检测到并发政策变更，已撤销本次修复。")


def _old_seed_ids(db: sqlite3.Connection, entry: SeedUrlImport) -> list[int]:
    return [
        row[0]
        for row in db.execute(
            """
            SELECT su.id FROM seed_urls su
            JOIN collection_rules cr ON cr.id = su.rule_id
            JOIN sources s ON s.id = cr.source_id
            JOIN policy_categories c ON c.id = cr.category_id
            WHERE s.code = ? AND cr.name = ? AND (c.code = ? OR c.name = ?)
              AND su.url = ? AND su.expected_title = ?
              AND su.expected_published_date = ? AND su.is_verified = 1
            """,
            (
                PLENUM_OFFICIAL_ARCHIVE_SPEC.source_code,
                PLENUM_OFFICIAL_ARCHIVE_SPEC.rule_name,
                PLENUM_CATEGORY_CODE,
                PLENUM_CATEGORY_NAME,
                OLD_BODY_URL,
                entry.expected_title,
                entry.expected_published_date.isoformat(),
            ),
        )
    ]


def _apply(
    db: sqlite3.Connection,
    body: sqlite3.Row,
    body_proof: Classification | None,
    clock: sqlite3.Row,
    clock_proof: Classification | None,
    old_seed_ids: list[int],
) -> None:
    now = datetime.now(UTC).isoformat()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if body_proof is not None:
            _checked_update(
                db,
                "canonical_url = ?, publisher = ?, content_text = ?, content_hash = ?, "
                "webfetch_artifact_id = ?, updated_at = ?, last_crawled_at = max(last_crawled_at, ?)",
                (
                    body_proof.canonical_url,
                    body_proof.publisher,
                    body_proof.content,
                    hashlib.sha256(body_proof.content.encode("utf-8")).hexdigest(),
                    body_proof.artifact_id,
                    now,
                    now,
                ),
                body,
            )
            db.execute(
                """
                INSERT INTO policy_revisions
                    (policy_id, content_text, content_hash, webfetch_artifact_id, replaced_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (body["id"], body["content_text"], body["content_hash"], body["webfetch_artifact_id"], now),
            )
        if clock_proof is not None and clock_proof.published_at is not None:
            _checked_update(
                db,
                "published_at = ?, updated_at = ?",
                (clock_proof.published_at.astimezone(UTC).isoformat(), now),
                clock,
            )
        db.executemany(
            "DELETE FROM seed_urls WHERE id = ? AND url = ? AND expected_title = ?",
            [(seed_id, OLD_BODY_URL, BODY_TITLE) for seed_id in old_seed_ids],
        )


def main(argv: list[str] | None = None, *, webfetch: WebFetch | None = None) -> int:
    parser = argparse.ArgumentParser(description="定点修复两条全会公报。默认只读预览。")
    parser.add_argument("--db", type=Path, help="SQLite 文件，默认使用应用配置。")
    parser.add_argument("--config", type=Path, help="应用配置文件，默认使用项目配置。")
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--apply", action="store_true", help="写入经过核验的修复。")
    args = parser.parse_args(argv)
    root = args.project_root.resolve()

    try:
        with ExitStack() as stack:
            settings = None
            if args.db is None or webfetch is None:
                settings = load_settings(args.config or root / "src/config/app.json", root, environment(root))
            path = args.db.resolve() if args.db is not None else settings.database.path.resolve()
            mode = "rw" if args.apply else "ro"
            db = stack.enter_context(closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True)))
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            body_seed = next(
                entry
                for entry in load_seed_manifest(spec=PLENUM_OFFICIAL_ARCHIVE_SPEC)
                if entry.expected_title == BODY_TITLE
            )
            clock_seed = next(
                entry
                for entry in load_seed_manifest(spec=PLENUM_PEOPLE_SPEC)
                if entry.expected_title == CLOCK_TITLE
            )
            body = _row(db, BODY_TITLE, PLENUM_OFFICIAL_ARCHIVE_SPEC.source_code)
            clock = _row(db, CLOCK_TITLE, PLENUM_PEOPLE_SPEC.source_code)
            restore_body = _body_repair_needed(body, body_seed)
            restore_clock = _clock_repair_needed(clock, clock_seed)
            old_seed_ids = _old_seed_ids(db, body_seed)
            if webfetch is None and (restore_body or restore_clock):
                key = settings.webfetch.api_key.get_secret_value().strip()
                if not settings.webfetch.base_url.strip() or not key:
                    raise ValueError("WebFetch 服务未配置，无法核验公报。")
                webfetch = stack.enter_context(
                    WebFetchClient(
                        settings.webfetch.base_url,
                        key,
                        timeout_seconds=settings.webfetch.timeout_seconds,
                        max_attempts=settings.tasks.retry_attempts,
                    )
                )
            body_proof = _confirmation(webfetch, body_seed) if restore_body else None
            clock_proof = _confirmation(webfetch, clock_seed) if restore_clock else None
            if body_proof and not all(
                term in body_proof.content for term in ("中央军事委员会", "常务委员会委员", "蔡继华")
            ):
                raise ValueError("原文缺少已知机构名单，无法确认完整性。")
            if clock_proof and clock_proof.published_at.time() != SOURCE_CLOCK:
                raise ValueError("原文发布时间未核验为北京时间 16:35，保留现有数据。")
            if args.apply:
                _apply(db, body, body_proof, clock, clock_proof, old_seed_ids)
            print(
                json.dumps(
                    {
                        "mode": "apply" if args.apply else "preview",
                        "body_policy_id": body["id"],
                        "body_repair": restore_body,
                        "clock_policy_id": clock["id"],
                        "clock_repair": restore_clock,
                        "old_seed_count": len(old_seed_ids),
                    }
                )
            )
            return 0
    except (ValueError, StopIteration, sqlite3.Error, WebFetchClientError) as error:
        message = str(error) if type(error) is ValueError else "数据库或官方公报读取失败。"
        print(f"公报修复未完成：{message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
