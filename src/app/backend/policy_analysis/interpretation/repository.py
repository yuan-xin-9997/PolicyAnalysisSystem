"""Persistence for interpretations and the prediction ledger."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from policy_analysis.analysis.models import POLITBURO_INTERPRETATION_VALUE
from policy_analysis.analysis.repository import AnalysisRepository
from policy_analysis.interpretation.models import (
    LLM_DISABLED,
    OUTCOME_VALUES,
    InterpretationPrediction,
    MeetingInterpretation,
)
from policy_analysis.interpretation.profiles import (
    CEWC_CATEGORY_CODE,
    CEWC_CATEGORY_NAME,
    POLITBURO_CATEGORY_CODE,
)


class InterpretationRepositoryError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class InterpretationRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def create_task(self, policy_id: int, *, requested_by: int | None, now: datetime) -> int:
        task = AnalysisRepository(self._sessions).create_task(
            [policy_id],
            now,
            requested_by=requested_by,
            task_type=POLITBURO_INTERPRETATION_VALUE,
        )
        return task.id

    def latest_llm_status_by_policy(self) -> dict[int, str]:
        """Newest interpretation per policy → its ``llm_status``.

        A ``disabled`` record means "the script layer ran but no model was
        configured"; it stays upgradeable once a model becomes available.
        """
        with self._sessions() as session:
            rows = session.execute(
                select(MeetingInterpretation.policy_id, MeetingInterpretation.llm_status).order_by(
                    MeetingInterpretation.policy_id, MeetingInterpretation.id.desc()
                )
            ).all()
        latest: dict[int, str] = {}
        for policy_id, status in rows:
            latest.setdefault(policy_id, status)
        return latest

    def interpreted_policy_ids(self) -> set[int]:
        with self._sessions() as session:
            return set(session.scalars(select(MeetingInterpretation.policy_id)))

    def interpretable_policy_ids_for_task(self, task_id: int) -> list[int]:
        """Interpretable meetings (Politburo, CEWC) that this crawl task wrote.

        Only rows the crawl wrote are considered: a re-crawl that returns
        ``duplicate`` must not re-trigger an interpretation.
        """
        from policy_analysis.policies.models import Policy
        from policy_analysis.sources.models import PolicyCategory
        from policy_analysis.tasks.models import CrawlTaskItem

        with self._sessions() as session:
            rows = session.scalars(
                select(CrawlTaskItem.policy_id)
                .join(Policy, Policy.id == CrawlTaskItem.policy_id)
                .join(PolicyCategory, PolicyCategory.id == Policy.category_id)
                .where(
                    CrawlTaskItem.task_id == task_id,
                    CrawlTaskItem.status.in_(("stored", "updated")),
                    or_(
                        PolicyCategory.code == POLITBURO_CATEGORY_CODE,
                        PolicyCategory.code == CEWC_CATEGORY_CODE,
                        PolicyCategory.name == CEWC_CATEGORY_NAME,
                    ),
                    Policy.merged_into_policy_id.is_(None),
                )
                .distinct()
                .order_by(CrawlTaskItem.policy_id)
            )
            return [policy_id for policy_id in rows if policy_id is not None]

    def policy_ids_with_open_tasks(self) -> set[int]:
        """Policies that already have a queued or running interpretation task."""
        from policy_analysis.analysis.models import (
            AnalysisTask,
            AnalysisTaskPolicy,
            AnalysisTaskStatus,
        )

        with self._sessions() as session:
            rows = session.scalars(
                select(AnalysisTaskPolicy.policy_id)
                .join(AnalysisTask, AnalysisTask.id == AnalysisTaskPolicy.task_id)
                .where(
                    AnalysisTask.task_type == "politburo_interpretation",
                    AnalysisTask.status.in_(
                        (AnalysisTaskStatus.PENDING.value, AnalysisTaskStatus.RUNNING.value)
                    ),
                    AnalysisTaskPolicy.policy_id.is_not(None),
                )
                .distinct()
            )
            return {policy_id for policy_id in rows if policy_id is not None}

    def has_interpretation_for_task(self, task_id: int) -> bool:
        with self._sessions() as session:
            return (
                session.scalar(
                    select(func.count())
                    .select_from(MeetingInterpretation)
                    .where(MeetingInterpretation.task_id == task_id)
                )
                or 0
            ) > 0

    def save(
        self,
        *,
        task_id: int,
        policy_id: int,
        baseline_policy_id: int | None,
        meeting_type: str,
        agenda_kind: str,
        lexicon_version: int,
        diff: dict[str, Any],
        narrative: dict[str, Any] | None,
        guard: dict[str, Any],
        llm_status: str = LLM_DISABLED,
        llm_model: str | None = None,
        predictions: list[dict[str, Any]] | None = None,
    ) -> int:
        dump = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True)  # noqa: E731
        with self._sessions.begin() as session:
            existing = session.scalar(
                select(MeetingInterpretation).where(MeetingInterpretation.task_id == task_id)
            )
            if existing is not None:
                return existing.id
            record = MeetingInterpretation(
                task_id=task_id,
                policy_id=policy_id,
                baseline_policy_id=baseline_policy_id,
                meeting_type=meeting_type,
                agenda_kind=agenda_kind,
                lexicon_version=lexicon_version,
                llm_status=llm_status,
                llm_model=llm_model,
                diff_json=dump(diff),
                narrative_json=dump(narrative) if narrative is not None else None,
                guard_json=dump(guard),
            )
            session.add(record)
            session.flush()
            record_id = record.id
            for item in predictions or []:
                session.add(
                    InterpretationPrediction(
                        interpretation_id=record_id,
                        claim=item["claim"],
                        confidence=item["confidence"],
                        verify_indicator=item["verify_indicator"],
                        verify_by=item["verify_by"]
                        if isinstance(item["verify_by"], date)
                        else date.fromisoformat(str(item["verify_by"])),
                        falsified_if=item["falsified_if"],
                    )
                )
            return record_id

    def get_detail(
        self, *, task_id: int | None = None, policy_id: int | None = None
    ) -> dict[str, Any] | None:
        with self._sessions() as session:
            query = select(MeetingInterpretation).order_by(MeetingInterpretation.id.desc())
            if task_id is not None:
                query = query.where(MeetingInterpretation.task_id == task_id)
            if policy_id is not None:
                query = query.where(MeetingInterpretation.policy_id == policy_id)
            record = session.scalar(query.limit(1))
            if record is None:
                return None
            predictions = list(
                session.scalars(
                    select(InterpretationPrediction)
                    .where(InterpretationPrediction.interpretation_id == record.id)
                    .order_by(InterpretationPrediction.verify_by, InterpretationPrediction.id)
                )
            )
            detail = {
                "interpretation_id": record.id,
                "task_id": record.task_id,
                "policy_id": record.policy_id,
                "baseline_policy_id": record.baseline_policy_id,
                "meeting_type": record.meeting_type,
                "agenda_kind": record.agenda_kind,
                "lexicon_version": record.lexicon_version,
                "llm_status": record.llm_status,
                "llm_model": record.llm_model,
                "created_at": record.created_at,
                "diff": json.loads(record.diff_json),
                "narrative": json.loads(record.narrative_json) if record.narrative_json else None,
                "guard": json.loads(record.guard_json),
                "predictions": [_prediction_dict(item) for item in predictions],
            }
        return detail

    def list_summaries(self, *, limit: int = 30) -> list[dict[str, Any]]:
        with self._sessions() as session:
            records = list(
                session.scalars(
                    select(MeetingInterpretation).order_by(MeetingInterpretation.id.desc()).limit(limit * 3)
                )
            )
        # A meeting can be interpreted twice (script-only first, then with a
        # model), so keep only the newest record per policy.
        seen: set[int] = set()
        latest: list[dict[str, Any]] = []
        for record in records:
            if record.policy_id in seen:
                continue
            seen.add(record.policy_id)
            latest.append(
                {
                    "interpretation_id": record.id,
                    "task_id": record.task_id,
                    "policy_id": record.policy_id,
                    "meeting_type": record.meeting_type,
                    "agenda_kind": record.agenda_kind,
                    "llm_status": record.llm_status,
                    "created_at": record.created_at,
                }
            )
            if len(latest) >= limit:
                break
        return latest

    def predictions(
        self, *, include_reviewed: bool = True, today: date | None = None
    ) -> list[dict[str, Any]]:
        with self._sessions() as session:
            query = select(InterpretationPrediction).order_by(
                InterpretationPrediction.verify_by, InterpretationPrediction.id
            )
            if not include_reviewed:
                query = query.where(InterpretationPrediction.outcome.is_(None))
            rows = list(session.scalars(query))
            return [_prediction_dict(row, today=today) for row in rows]

    def review(
        self,
        prediction_id: int,
        *,
        outcome: str,
        note: str | None,
        reviewed_by: int | None,
        now: datetime,
    ) -> dict[str, Any]:
        if outcome not in OUTCOME_VALUES:
            raise InterpretationRepositoryError("INVALID_OUTCOME", "回看结论无效。")
        with self._sessions.begin() as session:
            record = session.get(InterpretationPrediction, prediction_id)
            if record is None:
                raise InterpretationRepositoryError("PREDICTION_NOT_FOUND", "预测不存在。")
            if record.outcome is not None:
                raise InterpretationRepositoryError(
                    "PREDICTION_ALREADY_REVIEWED",
                    "该预测已回看，原始判断与结论均不可修改。",
                )
            record.outcome = outcome
            record.reviewed_at = now
            record.reviewed_by = reviewed_by
            record.review_note = note
            session.flush()
            return _prediction_dict(record)

    def stats(self, *, today: date | None = None) -> dict[str, Any]:
        today = today or datetime.now(UTC).date()
        rows = self.predictions(today=today)
        reviewed = [row for row in rows if row["outcome"]]
        by_confidence: dict[str, dict[str, int]] = {}
        for row in reviewed:
            bucket = by_confidence.setdefault(row["confidence"], {"hit": 0, "miss": 0, "unclear": 0})
            bucket[row["outcome"]] += 1
        for bucket in by_confidence.values():
            total = sum(bucket.values())
            decidable = bucket["hit"] + bucket["miss"]
            bucket["total"] = total
            bucket["hit_rate"] = round(bucket["hit"] / decidable, 3) if decidable else None
        return {
            "total": len(rows),
            "reviewed": len(reviewed),
            "pending": sum(1 for row in rows if not row["outcome"]),
            "overdue": sum(1 for row in rows if not row["outcome"] and row["overdue"]),
            "by_confidence": by_confidence,
        }


def _prediction_dict(record: InterpretationPrediction, *, today: date | None = None) -> dict[str, Any]:
    today = today or datetime.now(UTC).date()
    return {
        "id": record.id,
        "interpretation_id": record.interpretation_id,
        "claim": record.claim,
        "confidence": record.confidence,
        "verify_indicator": record.verify_indicator,
        "verify_by": record.verify_by,
        "falsified_if": record.falsified_if,
        "outcome": record.outcome,
        "reviewed_at": record.reviewed_at,
        "reviewed_by": record.reviewed_by,
        "review_note": record.review_note,
        "overdue": record.outcome is None and record.verify_by <= today,
    }
