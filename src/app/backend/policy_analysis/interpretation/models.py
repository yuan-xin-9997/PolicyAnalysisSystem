"""Persisted artifacts of a Politburo meeting interpretation."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from policy_analysis.analysis.models import POLITBURO_INTERPRETATION_VALUE
from policy_analysis.auth.models import UTCDateTime, _utc_now
from policy_analysis.core.database import Base

__all__ = [
    "POLITBURO_INTERPRETATION_VALUE",
    "LLM_DISABLED",
    "LLM_FAILED",
    "LLM_SUCCEEDED",
    "OUTCOME_VALUES",
    "InterpretationPrediction",
    "MeetingInterpretation",
]

LLM_DISABLED = "disabled"
LLM_SUCCEEDED = "succeeded"
LLM_FAILED = "failed"

OUTCOME_VALUES = ("hit", "miss", "unclear")


class MeetingInterpretation(Base):
    """One interpretation of one Politburo meeting against a chosen baseline."""

    __tablename__ = "meeting_interpretations"
    __table_args__ = (
        UniqueConstraint("task_id", name="uq_meeting_interpretations_task_id"),
        Index("ix_meeting_interpretations_policy", "policy_id"),
        CheckConstraint(
            "llm_status IN ('disabled', 'succeeded', 'failed')",
            name="ck_meeting_interpretations_llm_status",
        ),
        CheckConstraint(
            "length(trim(diff_json)) > 0",
            name="ck_meeting_interpretations_diff_nonempty",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey(
            "analysis_tasks.id",
            ondelete="CASCADE",
            name="fk_meeting_interpretations_task_id_analysis_tasks",
        ),
        nullable=False,
    )
    policy_id: Mapped[int] = mapped_column(
        ForeignKey("policies.id", ondelete="CASCADE", name="fk_meeting_interpretations_policy_id_policies"),
        nullable=False,
    )
    baseline_policy_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "policies.id",
            ondelete="SET NULL",
            name="fk_meeting_interpretations_baseline_policy_id_policies",
        ),
        nullable=True,
    )
    meeting_type: Mapped[str] = mapped_column(String(32), nullable=False)
    agenda_kind: Mapped[str] = mapped_column(String(64), nullable=False)
    lexicon_version: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"), nullable=False)
    llm_status: Mapped[str] = mapped_column(
        String(16), default=LLM_DISABLED, server_default=text("'disabled'"), nullable=False
    )
    llm_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    diff_json: Mapped[str] = mapped_column(Text, nullable=False)
    narrative_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    guard_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utc_now, nullable=False)


class InterpretationPrediction(Base):
    """A falsifiable claim with a fixed review deadline.

    ``claim``, ``confidence``, ``verify_indicator``, ``verify_by`` and
    ``falsified_if`` are written once and never updated: the review workflow may
    only set ``outcome``/``reviewed_at``/``reviewed_by``/``review_note``. That is
    what keeps the hit-rate ledger honest instead of re-narrated after the fact.
    """

    __tablename__ = "interpretation_predictions"
    __table_args__ = (
        Index("ix_interpretation_predictions_interpretation", "interpretation_id"),
        Index("ix_interpretation_predictions_due", "verify_by", "outcome"),
        CheckConstraint(
            "confidence IN ('low', 'medium', 'high')",
            name="ck_interpretation_predictions_confidence",
        ),
        CheckConstraint(
            "outcome IS NULL OR outcome IN ('hit', 'miss', 'unclear')",
            name="ck_interpretation_predictions_outcome",
        ),
        CheckConstraint(
            "length(trim(claim)) > 0"
            " AND length(trim(verify_indicator)) > 0"
            " AND length(trim(falsified_if)) > 0",
            name="ck_interpretation_predictions_required_text",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    interpretation_id: Mapped[int] = mapped_column(
        ForeignKey(
            "meeting_interpretations.id",
            ondelete="CASCADE",
            name="fk_interpretation_predictions_interpretation_id_meeting_interpretations",
        ),
        nullable=False,
    )
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    verify_indicator: Mapped[str] = mapped_column(Text, nullable=False)
    verify_by: Mapped[date] = mapped_column(Date, nullable=False)
    falsified_if: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", name="fk_interpretation_predictions_reviewed_by_users"),
        nullable=True,
    )
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utc_now, nullable=False)
