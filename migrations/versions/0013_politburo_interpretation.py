"""Politburo meeting interpretation artifacts.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TASK_TYPES_WITH_INTERPRETATION = (
    "task_type IN ('word_frequency', 'policy_comparison', 'politburo_interpretation')"
)
_TASK_TYPES_WITHOUT_INTERPRETATION = "task_type IN ('word_frequency', 'policy_comparison')"


def upgrade() -> None:
    with op.batch_alter_table("analysis_tasks") as batch_op:
        batch_op.drop_constraint("ck_analysis_tasks_task_type", type_="check")
        batch_op.create_check_constraint(
            "ck_analysis_tasks_task_type",
            _TASK_TYPES_WITH_INTERPRETATION,
        )
    op.create_table(
        "meeting_interpretations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("policy_id", sa.Integer(), nullable=False),
        sa.Column("baseline_policy_id", sa.Integer(), nullable=True),
        sa.Column("meeting_type", sa.String(length=32), nullable=False),
        sa.Column("agenda_kind", sa.String(length=64), nullable=False),
        sa.Column("lexicon_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("llm_status", sa.String(length=16), server_default=sa.text("'disabled'"), nullable=False),
        sa.Column("llm_model", sa.String(length=128), nullable=True),
        sa.Column("diff_json", sa.Text(), nullable=False),
        sa.Column("narrative_json", sa.Text(), nullable=True),
        sa.Column("guard_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["analysis_tasks.id"],
            name="fk_meeting_interpretations_task_id_analysis_tasks",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["policies.id"],
            name="fk_meeting_interpretations_policy_id_policies",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["baseline_policy_id"],
            ["policies.id"],
            name="fk_meeting_interpretations_baseline_policy_id_policies",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", name="uq_meeting_interpretations_task_id"),
        sa.CheckConstraint(
            "llm_status IN ('disabled', 'succeeded', 'failed')",
            name="ck_meeting_interpretations_llm_status",
        ),
        sa.CheckConstraint(
            "length(trim(diff_json)) > 0",
            name="ck_meeting_interpretations_diff_nonempty",
        ),
    )
    op.create_index(
        "ix_meeting_interpretations_policy",
        "meeting_interpretations",
        ["policy_id"],
    )
    op.create_table(
        "interpretation_predictions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("interpretation_id", sa.Integer(), nullable=False),
        sa.Column("claim", sa.Text(), nullable=False),
        sa.Column("confidence", sa.String(length=16), nullable=False),
        sa.Column("verify_indicator", sa.Text(), nullable=False),
        sa.Column("verify_by", sa.Date(), nullable=False),
        sa.Column("falsified_if", sa.Text(), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.Column("reviewed_at", sa.String(length=40), nullable=True),
        sa.Column("reviewed_by", sa.Integer(), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.ForeignKeyConstraint(
            ["interpretation_id"],
            ["meeting_interpretations.id"],
            name="fk_interpretation_predictions_interpretation_id_meeting_interpretations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by"],
            ["users.id"],
            name="fk_interpretation_predictions_reviewed_by_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "confidence IN ('low', 'medium', 'high')",
            name="ck_interpretation_predictions_confidence",
        ),
        sa.CheckConstraint(
            "outcome IS NULL OR outcome IN ('hit', 'miss', 'unclear')",
            name="ck_interpretation_predictions_outcome",
        ),
        sa.CheckConstraint(
            "length(trim(claim)) > 0 AND length(trim(verify_indicator)) > 0 "
            "AND length(trim(falsified_if)) > 0",
            name="ck_interpretation_predictions_required_text",
        ),
    )
    op.create_index(
        "ix_interpretation_predictions_interpretation",
        "interpretation_predictions",
        ["interpretation_id"],
    )
    op.create_index(
        "ix_interpretation_predictions_due",
        "interpretation_predictions",
        ["verify_by", "outcome"],
    )


def downgrade() -> None:
    op.drop_index("ix_interpretation_predictions_due", table_name="interpretation_predictions")
    op.drop_index(
        "ix_interpretation_predictions_interpretation",
        table_name="interpretation_predictions",
    )
    op.drop_table("interpretation_predictions")
    op.drop_index("ix_meeting_interpretations_policy", table_name="meeting_interpretations")
    op.drop_table("meeting_interpretations")
    with op.batch_alter_table("analysis_tasks") as batch_op:
        batch_op.drop_constraint("ck_analysis_tasks_task_type", type_="check")
        batch_op.create_check_constraint(
            "ck_analysis_tasks_task_type",
            _TASK_TYPES_WITHOUT_INTERPRETATION,
        )
