"""导入 2008–2012 年中央政治局会议通稿（互联网档案馆快照）。

新华网、人民网等官方站点的 2008–2012 年旧页面已下线（旧域名 404、旧路径
403），实时采集无法覆盖这段历史。本脚本消费随仓库打包的已核验数据集
``politburo_web_archive_2008_2012.json``：每条记录保存会议日期、原标题、
发布时间、新华网原始 URL、Internet Archive 快照 URL 和纯文本正文，正文逐篇
与归档页面核对。

导入后的政策记录使用独立来源「互联网档案馆」（``web_archive``），
``canonical_url`` 指向归档快照，从而与实时采集的新华网/人民网数据区分开；
详情页的原文入口打开快照页面。脚本幂等：按来源 + 快照 URL 与正文哈希跳过
已存在的记录，可重复执行。

用法（在 App 运行环境，venv 已激活）::

    python scripts/import_archived_politburo.py            # 预览
    python scripts/import_archived_politburo.py --apply    # 写库
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from policy_analysis.core.database import build_engine, session_factory
from policy_analysis.core.settings import load_settings
from policy_analysis.policies.models import Policy
from policy_analysis.sources.models import PolicyCategory, Source
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_CONFIG_PATH = _PROJECT_ROOT / "src/config/app.json"
_DATASET_PATH = (
    _PROJECT_ROOT
    / "src/app/backend/policy_analysis/collectors/resources/politburo_web_archive_2008_2012.json"
)
_CATEGORY_CODE = "politburo_meeting"
_SOURCE_CODE = "web_archive"
_SOURCE_NAME = "互联网档案馆"
_PUBLISHER = "新华社"


class ArchiveImportError(ValueError):
    """A stable error for an invalid packaged archive dataset."""


def load_dataset(path: Path | None = None) -> tuple[dict[str, object], ...]:
    """Load and validate the packaged archive dataset."""

    target = path or _DATASET_PATH
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ArchiveImportError("archive dataset unreadable") from None
    if not isinstance(payload, list) or not payload:
        raise ArchiveImportError("archive dataset must be a non-empty list")

    entries: list[dict[str, object]] = []
    seen_urls: set[str] = set()
    for raw in payload:
        if not isinstance(raw, dict):
            raise ArchiveImportError("archive entry must be an object")
        required = {
            "meeting_date",
            "occurred_on",
            "title",
            "published_at",
            "original_url",
            "archive_url",
            "content_text",
        }
        if set(raw) != required:
            raise ArchiveImportError("archive entry fields invalid")
        title = raw["title"]
        content = raw["content_text"]
        archive_url = raw["archive_url"]
        if not all(isinstance(value, str) and value.strip() for value in (title, content, archive_url)):
            raise ArchiveImportError("archive entry values invalid")
        if "政治局" not in title or "web.archive.org/web/" not in archive_url:
            raise ArchiveImportError("archive entry semantics invalid")
        if len(content) < 300:
            raise ArchiveImportError("archive entry content too short")
        if archive_url in seen_urls:
            raise ArchiveImportError("duplicate archive URL")
        seen_urls.add(archive_url)
        try:
            meeting = date.fromisoformat(str(raw["meeting_date"]))
            occurred = date.fromisoformat(str(raw["occurred_on"]))
            published = datetime.fromisoformat(str(raw["published_at"]))
        except ValueError:
            raise ArchiveImportError("archive entry date invalid") from None
        if not (date(2008, 1, 1) <= meeting <= date(2012, 10, 31)):
            raise ArchiveImportError("archive meeting outside 2008–2012")
        if abs((occurred - meeting).days) > 3 or occurred > published.date():
            raise ArchiveImportError("archive occurrence date inconsistent")
        entries.append(raw)
    return tuple(entries)


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _artifact_id(archive_url: str) -> str:
    marker = "web.archive.org/web/"
    timestamp = archive_url.split(marker, 1)[-1].split("/", 1)[0]
    return f"webarchive:{timestamp}"[:256]


def _ensure_source(session: Session) -> Source:
    source = session.scalar(select(Source).where(Source.code == _SOURCE_CODE))
    if source is not None:
        return source
    source = Source(
        code=_SOURCE_CODE,
        name=_SOURCE_NAME,
        organization="Internet Archive",
        base_url="https://web.archive.org/",
        adapter_type="xinhua",
        allowed_domains_json='["web.archive.org"]',
        is_active=True,
    )
    session.add(source)
    session.flush()
    return source


def import_archive(
    sessions: sessionmaker[Session],
    entries: tuple[dict[str, object], ...],
    *,
    apply: bool = False,
) -> dict[str, object]:
    """Insert archive policies, skipping existing source URLs/content hashes."""

    inserted: list[str] = []
    skipped = 0
    now = datetime.now(UTC)
    with sessions.begin() as session:
        category = session.scalar(select(PolicyCategory).where(PolicyCategory.code == _CATEGORY_CODE))
        if category is None:
            raise ArchiveImportError("politburo category missing")
        source = _ensure_source(session)
        existing_urls = set(
            session.scalars(select(Policy.canonical_url).where(Policy.source_id == source.id))
        )
        existing_hashes = set(
            session.scalars(select(Policy.content_hash).where(Policy.source_id == source.id))
        )
        for entry in entries:
            content = str(entry["content_text"])
            archive_url = str(entry["archive_url"])
            content_hash = _content_hash(content)
            if archive_url in existing_urls or content_hash in existing_hashes:
                skipped += 1
                continue
            published = datetime.fromisoformat(str(entry["published_at"]))
            session.add(
                Policy(
                    source_id=source.id,
                    category_id=category.id,
                    title=str(entry["title"]),
                    canonical_url=archive_url,
                    publisher=_PUBLISHER,
                    occurred_on=date.fromisoformat(str(entry["occurred_on"])),
                    published_at=published,
                    content_text=content,
                    content_hash=content_hash,
                    webfetch_artifact_id=_artifact_id(archive_url),
                    first_crawled_at=now,
                    last_crawled_at=now,
                )
            )
            existing_urls.add(archive_url)
            existing_hashes.add(content_hash)
            inserted.append(archive_url)
        if not apply:
            session.rollback()
            return {"entries": len(entries), "inserted": 0, "skipped": skipped, "applied": False}
        return {"entries": len(entries), "inserted": len(inserted), "skipped": skipped, "applied": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导入互联网档案馆保存的 2008–2012 年政治局会议通稿。")
    parser.add_argument("--apply", action="store_true", help="写入数据库；默认只预览。")
    parser.add_argument("--db", type=Path, default=None, help="覆盖配置中的 SQLite 路径。")
    parser.add_argument("--config", type=Path, default=_CONFIG_PATH, help="配置文件路径。")
    parser.add_argument("--project-root", type=Path, default=_PROJECT_ROOT, help="项目根目录。")
    parser.add_argument("--dataset", type=Path, default=None, help="归档数据集路径。")
    parser.add_argument("--json", action="store_true", help="输出 JSON 摘要。")
    args = parser.parse_args(argv)

    try:
        entries = load_dataset(args.dataset)
    except ArchiveImportError as error:
        print(f"archive dataset invalid: {error}", file=sys.stderr)
        return 1

    if args.db is not None:
        database_path = args.db.expanduser().resolve()
    else:
        settings = load_settings(args.config, args.project_root, os.environ)
        database_path = settings.database.path
    engine = build_engine(database_path)
    try:
        result = import_archive(session_factory(engine), entries, apply=args.apply)
    finally:
        engine.dispose()

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"entries={result['entries']} inserted={result['inserted']} "
            f"skipped={result['skipped']} applied={result['applied']}"
        )
        if not args.apply:
            print("dry run; add --apply to write changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
