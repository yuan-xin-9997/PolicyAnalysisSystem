"""One-shot maintenance script: drop stored pages that are not meeting communiqués.

Meeting rules match on the meeting name, so the same rule also matched the
pieces published around the communiqué: side stories ("与会同志谈…"), commentary,
photo galleries and one-paragraph photo captions. Rows collected before the gate
in :mod:`policy_analysis.policies.communique` existed are still in the policy
list — the 2026 CEWC showed four rows for one meeting.

The script reuses that gate, so it removes exactly the rows a fresh collection
would now refuse and never touches a communiqué:

- 默认 **dry-run**：只打印将被删除的行（id / 日期 / 标题 / 命中原因）。
- ``--apply`` 才真正删除；同一事务内先把目标行写成 ``--backup`` 指定的 JSON，
  便于人工恢复正文。
- 删除走 ORM 会话（``build_engine`` 已打开外键 PRAGMA）：``policy_revisions`` 与
  ``meeting_interpretations`` 随政策级联删除，``crawl_task_items``、
  ``analysis_task_policies``、``analysis_word_results`` 的 ``policy_id`` 置空，
  任务与分析记录本身保留。
- 幂等：第二次运行没有可删的行。

用法（在 App 运行环境，venv 已激活）::

    python scripts/purge_non_communique_policies.py --dry-run
    python scripts/purge_non_communique_policies.py --apply --backup /tmp/purged.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

from policy_analysis.core.database import build_engine, session_factory
from policy_analysis.core.settings import load_settings
from policy_analysis.policies.communique import secondary_coverage_reason
from policy_analysis.policies.models import Policy
from policy_analysis.sources.models import PolicyCategory
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_CONFIG_PATH = _PROJECT_ROOT / "src/config/app.json"


def _resolve_database_path(args: argparse.Namespace) -> Path:
    if args.db is not None:
        return args.db.expanduser().resolve()
    settings = load_settings(args.config, args.project_root, os.environ)
    return settings.database.path


def meeting_categories(session: Session) -> list[PolicyCategory]:
    """Categories whose rows are meeting communiqués (code ``*meeting*`` or 名称含「会议」)."""

    categories: Iterable[PolicyCategory] = session.scalars(select(PolicyCategory).order_by(PolicyCategory.id))
    return [
        category
        for category in categories
        if "会议" in (category.name or "") or "meeting" in (category.code or "")
    ]


def find_candidates(session: Session, *, category_codes: Sequence[str] = ()) -> list[tuple[Policy, str]]:
    """Return ``(policy, reason)`` for stored rows the communiqué gate refuses."""

    wanted = set(category_codes)
    found: list[tuple[Policy, str]] = []
    for category in meeting_categories(session):
        if wanted and category.code not in wanted:
            continue
        rows: Iterable[Policy] = session.scalars(
            select(Policy)
            .where(Policy.category_id == category.id)
            .where(Policy.merged_into_policy_id.is_(None))
            .order_by(Policy.occurred_on, Policy.id)
        )
        for policy in rows:
            reason = secondary_coverage_reason(
                category.code, category.name, policy.title, policy.content_text or ""
            )
            if reason is not None:
                found.append((policy, reason))
    return found


def _backup_payload(rows: Sequence[tuple[Policy, str]]) -> list[dict[str, object]]:
    return [
        {
            "id": policy.id,
            "category_id": policy.category_id,
            "title": policy.title,
            "canonical_url": policy.canonical_url,
            "published_at": policy.published_at.isoformat() if policy.published_at else None,
            "occurred_on": policy.occurred_on.isoformat() if policy.occurred_on else None,
            "content_hash": policy.content_hash,
            "content_text": policy.content_text,
            "reason": reason,
        }
        for policy, reason in rows
    ]


def purge(
    sessions: sessionmaker[Session],
    *,
    category_codes: Sequence[str] = (),
    apply: bool = False,
) -> list[dict[str, object]]:
    """Find (and with ``apply`` delete) refused rows; returns one dict per row."""

    with sessions.begin() as session:
        rows = find_candidates(session, category_codes=category_codes)
        summary = _backup_payload(rows)
        if apply and rows:
            ids = [policy.id for policy, _ in rows]
            # A row merged into a purged parent would point at a deleted policy;
            # detach it so it shows up as its own record again.
            session.execute(
                update(Policy).where(Policy.merged_into_policy_id.in_(ids)).values(merged_into_policy_id=None)
            )
            for policy in rows:
                session.delete(policy[0])
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="写入数据库；默认只预览。")
    parser.add_argument("--backup", type=Path, default=None, help="删除前把目标行正文写成 JSON。")
    parser.add_argument("--category", action="append", default=[], help="只处理指定类别 code（可重复）。")
    parser.add_argument("--db", type=Path, default=None, help="覆盖配置中的 SQLite 路径。")
    parser.add_argument("--config", type=Path, default=_CONFIG_PATH, help="配置文件路径。")
    parser.add_argument("--project-root", type=Path, default=_PROJECT_ROOT, help="项目根目录。")
    parser.add_argument("--json", action="store_true", help="输出 JSON 摘要。")
    args = parser.parse_args(argv)

    database_path = _resolve_database_path(args)
    engine = build_engine(database_path)
    try:
        sessions = session_factory(engine)
        if not args.apply:
            with sessions() as session:
                rows = find_candidates(session, category_codes=args.category)
            summary = _backup_payload(rows)
        else:
            with sessions() as session:
                rows = find_candidates(session, category_codes=args.category)
            if args.backup is not None and rows:
                args.backup.write_text(
                    json.dumps(_backup_payload(rows), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                print(f"已备份 {len(rows)} 行到 {args.backup}", file=sys.stderr)
            summary = purge(sessions, category_codes=args.category, apply=True)
    finally:
        engine.dispose()

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    for row in summary:
        print(f"{row['id']}\t{row['occurred_on']}\t{row['title']}\t{row['reason']}")
    action = "已删除" if args.apply else "将被删除"
    print(f"{action} {len(summary)} 行。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
