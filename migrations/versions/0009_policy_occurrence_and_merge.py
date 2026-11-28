"""Add occurrence dates and non-destructive policy merge pointers.

``occurred_on`` records the meeting/document date separately from the article
publication timestamp. Existing rows are backfilled with the Beijing calendar
date of ``published_at`` as a safe default; the maintenance script refines
meeting dates from article leads and merges duplicate dispatches.

``merged_into_policy_id`` marks a duplicate policy that is hidden from lists,
search, timeline and filters while preserving its row and task/revision links
for audit. The column is intentionally not a DB-level foreign key so SQLite
does not need a table rebuild (which would drop the FTS triggers).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("policies", sa.Column("occurred_on", sa.Date(), nullable=True))
    op.add_column("policies", sa.Column("merged_into_policy_id", sa.Integer(), nullable=True))
    op.execute("UPDATE policies SET occurred_on = date(published_at, '+8 hours') WHERE occurred_on IS NULL")
    op.create_index(
        "ix_policies_category_occurred_on",
        "policies",
        ["category_id", "occurred_on"],
    )
    op.create_index(
        "ix_policies_merged_into_policy_id",
        "policies",
        ["merged_into_policy_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_policies_merged_into_policy_id", table_name="policies")
    op.drop_index("ix_policies_category_occurred_on", table_name="policies")
    op.drop_column("policies", "merged_into_policy_id")
    op.drop_column("policies", "occurred_on")
