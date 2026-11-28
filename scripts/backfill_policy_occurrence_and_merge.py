"""Backfill policy occurrence dates and merge duplicate dispatches.

This is a one-shot, idempotent maintenance script for existing policy rows:

1. derive ``occurred_on`` (meeting/document date) from the title and cleaned
   article lead; fall back to the Beijing publication date;
2. group active rows by category, occurrence date and conservative event
   signature; keep the highest-priority / richest dispatch as canonical and
   mark the others through ``merged_into_policy_id``;
3. repoint task-item policy links to the canonical row when duplicates are
   merged. Rows, revisions and original URLs are preserved for audit.

The script is dry-run by default. Use ``--apply`` in the application runtime::

    python scripts/backfill_policy_occurrence_and_merge.py
    python scripts/backfill_policy_occurrence_and_merge.py --apply
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from policy_analysis.core.database import build_engine, session_factory
from policy_analysis.core.settings import load_settings
from policy_analysis.policies.models import Policy
from policy_analysis.policies.occurrence import derive_occurred_on, policy_event_signature
from policy_analysis.policies.service import _source_priority
from policy_analysis.sources.models import Source
from policy_analysis.tasks.models import CrawlTaskItem
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_CONFIG_PATH = _PROJECT_ROOT / "src/config/app.json"


def _resolve_database_path(args: argparse.Namespace) -> Path:
    if args.db is not None:
        return args.db.expanduser().resolve()
    settings = load_settings(args.config, args.project_root, os.environ)
    return settings.database.path


def _canonical_key(
    policy: Policy,
    sources: dict[int, Source],
) -> tuple[int, int, float, int]:
    source = sources.get(policy.source_id)
    return (
        _source_priority(source) if source is not None else 0,
        len(policy.content_text),
        -policy.published_at.timestamp(),
        -policy.id,
    )


def _resolve_merged_target(policy: Policy, policies: dict[int, Policy]) -> Policy:
    seen: set[int] = set()
    for _ in range(32):
        if policy.merged_into_policy_id is None or policy.id in seen:
            return policy
        seen.add(policy.id)
        target = policies.get(policy.merged_into_policy_id)
        if target is None:
            return policy
        policy = target
    return policy


def backfill(
    sessions: sessionmaker[Session],
    *,
    apply: bool = False,
) -> dict[str, object]:
    with sessions() as session:
        policies = list(session.scalars(select(Policy).order_by(Policy.id)))
        sources = {source.id: source for source in session.scalars(select(Source))}
        by_id = {policy.id: policy for policy in policies}

        occurred_updates: list[dict[str, object]] = []
        for policy in policies:
            occurred_on = derive_occurred_on(
                policy.title,
                policy.content_text,
                policy.published_at,
            )
            if policy.occurred_on != occurred_on:
                occurred_updates.append(
                    {
                        "id": policy.id,
                        "before": policy.occurred_on.isoformat() if policy.occurred_on else None,
                        "after": occurred_on.isoformat(),
                    }
                )
                policy.occurred_on = occurred_on

        groups: dict[tuple[int, date, tuple[str, str]], list[Policy]] = defaultdict(list)
        for policy in policies:
            if policy.merged_into_policy_id is not None or policy.occurred_on is None:
                continue
            groups[(policy.category_id, policy.occurred_on, policy_event_signature(policy.title))].append(
                policy
            )

        merged: list[dict[str, object]] = []
        for (category_id, occurred_on, signature), members in groups.items():
            if len(members) < 2:
                continue
            canonical = max(members, key=lambda policy: _canonical_key(policy, sources))
            for duplicate in members:
                if duplicate.id == canonical.id:
                    continue
                duplicate.merged_into_policy_id = canonical.id
                merged.append(
                    {
                        "category_id": category_id,
                        "occurred_on": occurred_on.isoformat(),
                        "signature": list(signature),
                        "canonical_id": canonical.id,
                        "duplicate_id": duplicate.id,
                        "duplicate_title": duplicate.title,
                    }
                )
                session.execute(
                    update(CrawlTaskItem)
                    .where(CrawlTaskItem.policy_id == duplicate.id)
                    .values(policy_id=canonical.id)
                )

        # Collapse any pre-existing merge chains after the new pointers.
        chain_updates: list[dict[str, int]] = []
        for policy in policies:
            if policy.merged_into_policy_id is None:
                continue
            target = _resolve_merged_target(policy, by_id)
            if target.id != policy.merged_into_policy_id:
                chain_updates.append(
                    {
                        "id": policy.id,
                        "before": policy.merged_into_policy_id,
                        "after": target.id,
                    }
                )
                policy.merged_into_policy_id = target.id

        if apply:
            session.commit()
        else:
            session.rollback()

        return {
            "policies": len(policies),
            "occurred_on_updated": occurred_updates,
            "merged": merged,
            "chain_updates": chain_updates,
            "applied": apply,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="补齐政策发生时间并合并在同一类别/日期下的同会议、同文件政策。",
    )
    parser.add_argument("--apply", action="store_true", help="写入数据库；默认只预览。")
    parser.add_argument("--db", type=Path, default=None, help="覆盖配置中的 SQLite 路径。")
    parser.add_argument("--config", type=Path, default=_CONFIG_PATH, help="配置文件路径。")
    parser.add_argument("--project-root", type=Path, default=_PROJECT_ROOT, help="项目根目录。")
    parser.add_argument("--json", action="store_true", help="输出 JSON 摘要。")
    args = parser.parse_args(argv)

    database_path = _resolve_database_path(args)
    engine = build_engine(database_path)
    try:
        result = backfill(session_factory(engine), apply=args.apply)
    finally:
        engine.dispose()

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"policies={result['policies']} "
            f"occurred_on_updated={len(result['occurred_on_updated'])} "
            f"merged={len(result['merged'])} "
            f"chain_updates={len(result['chain_updates'])} "
            f"applied={result['applied']}"
        )
        for item in result["merged"]:
            print(
                f"  merge #{item['duplicate_id']} -> #{item['canonical_id']} "
                f"[{item['occurred_on']}] {item['duplicate_title']}"
            )
        if not args.apply:
            print("dry run; add --apply to write changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
