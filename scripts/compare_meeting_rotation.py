"""Report the three-year stance rotation of a meeting series (script layer only).

The interpretation task embeds this analysis in every meeting record. This script
is the same engine without the model: point it at the database, get the table.

It prints, for the newest meeting of a series:

- every tracked policy domain with its two stances and the term hits per year,
- which domains turned (flip / shift) and how strong the turn is,
- graded qualifier changes (「着力稳定」→「努力稳住」is a downgrade, not a quote),
- long policy sentences that existed last year and are gone this year.

Nothing is inferred beyond the counts, so the output can be pasted into a review
or diffed between runs::

    python scripts/compare_meeting_rotation.py --series cewc
    python scripts/compare_meeting_rotation.py --series cewc --year 2026 --json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from policy_analysis.core.database import build_engine, session_factory
from policy_analysis.core.settings import load_settings
from policy_analysis.interpretation.profiles import (
    CEWC_SERIES,
    POLITBURO_SERIES,
    find_meeting,
    load_interpretable_meetings,
)
from policy_analysis.interpretation.rotation import build_rotation, format_rotation_markdown

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_CONFIG_PATH = _PROJECT_ROOT / "src/config/app.json"


def _resolve_database_path(args: argparse.Namespace) -> Path:
    if args.db is not None:
        return args.db.expanduser().resolve()
    settings = load_settings(args.config, args.project_root, os.environ)
    return settings.database.path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--series",
        choices=(CEWC_SERIES, POLITBURO_SERIES),
        default=CEWC_SERIES,
        help="会议系列，默认中央经济工作会议。",
    )
    parser.add_argument("--year", type=int, default=None, help="以哪一年的会议为窗口终点（默认最新）。")
    parser.add_argument("--db", type=Path, default=None, help="覆盖配置中的 SQLite 路径。")
    parser.add_argument("--config", type=Path, default=_CONFIG_PATH, help="配置文件路径。")
    parser.add_argument("--project-root", type=Path, default=_PROJECT_ROOT, help="项目根目录。")
    parser.add_argument("--json", action="store_true", help="输出 JSON 而不是 Markdown。")
    args = parser.parse_args(argv)

    engine = build_engine(_resolve_database_path(args))
    try:
        sessions = session_factory(engine)
        with sessions() as session:
            meetings = [
                meeting for meeting in load_interpretable_meetings(session) if meeting.series == args.series
            ]
    finally:
        engine.dispose()

    if not meetings:
        print(f"没有可解读的{args.series}会议通稿。", file=sys.stderr)
        return 1
    if args.year is None:
        current = meetings[-1]
    else:
        current = find_meeting(
            meetings,
            next(
                (
                    meeting.policy_id
                    for meeting in reversed(meetings)
                    if meeting.occurred_on.year == args.year
                ),
                -1,
            ),
        )
    if current is None:
        print(f"没有 {args.year} 年的{args.series}会议通稿。", file=sys.stderr)
        return 1

    rotation = build_rotation(meetings, current)
    if args.json:
        print(json.dumps(rotation, ensure_ascii=False, indent=2))
    else:
        print(format_rotation_markdown(rotation))
    return 0


if __name__ == "__main__":
    sys.exit(main())
