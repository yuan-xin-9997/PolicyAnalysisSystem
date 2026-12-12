"""Orchestration: mechanical diff first, narrative second, guardrails always."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from policy_analysis.analysis.models import (
    POLITBURO_INTERPRETATION_VALUE,
    AnalysisTaskStatus,
)
from policy_analysis.analysis.repository import AnalysisRepository, AnalysisRepositoryError
from policy_analysis.core.settings import LLMSettings
from policy_analysis.interpretation.differ import build_diff, load_lexicon
from policy_analysis.interpretation.guardrails import (
    apply_guardrails,
    summarize_guard,
)
from policy_analysis.interpretation.llm import ChatClient, LLMError, interpret
from policy_analysis.interpretation.models import LLM_DISABLED, LLM_FAILED, LLM_SUCCEEDED
from policy_analysis.interpretation.profiles import (
    SERIES_LABELS,
    BaselineSelection,
    MeetingRecord,
    agenda_kind,
    baseline_label,
    find_meeting,
    latest_meeting,
    load_interpretable_meetings,
    meeting_type,
    select_baselines,
)
from policy_analysis.interpretation.repository import InterpretationRepository
from policy_analysis.interpretation.rotation import build_rotation, rotation_summary

_logger = logging.getLogger(__name__)


class InterpretationService:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        *,
        llm: LLMSettings | None = None,
        now: Callable[[], datetime] | None = None,
        client_factory: Callable[[LLMSettings], ChatClient] | None = None,
    ) -> None:
        self._sessions = sessions
        self._llm = llm or LLMSettings()
        self._now = now or (lambda: datetime.now(UTC))
        self._client_factory = client_factory or default_client

    @property
    def repository(self) -> InterpretationRepository:
        return InterpretationRepository(self._sessions)

    # -- read side ---------------------------------------------------------
    def meeting_options(self, series: str | None = None) -> list[dict[str, Any]]:
        with self._sessions() as session:
            meetings = load_interpretable_meetings(session, series=series)
        statuses = self.repository.latest_llm_status_by_policy()
        options: list[dict[str, Any]] = []
        for meeting in reversed(meetings):
            status = statuses.get(meeting.policy_id)
            options.append(
                {
                    "policy_id": meeting.policy_id,
                    "title": meeting.title,
                    "occurred_on": meeting.occurred_on,
                    "series": meeting.series,
                    "series_label": SERIES_LABELS.get(meeting.series, SERIES_LABELS["politburo"]),
                    "meeting_type": meeting_type(meeting.occurred_on, meeting.series),
                    "agenda_kind": agenda_kind(meeting.title, meeting.content_text),
                    "han_chars": meeting.han_chars,
                    "canonical_url": meeting.canonical_url,
                    "interpreted": status is not None,
                    "llm_status": status,
                    # True when only the script layer ran: the meeting is
                    # interpreted, but it becomes upgradeable once a model exists.
                    "upgradeable": status == LLM_DISABLED,
                }
            )
        return options

    def latest_task_id(self) -> int | None:
        with self._sessions() as session:
            meetings = load_interpretable_meetings(session)
        latest = latest_meeting(meetings)
        return None if latest is None else latest.policy_id

    # -- write side --------------------------------------------------------
    def create_task(self, policy_id: int, *, requested_by: int | None) -> int:
        with self._sessions() as session:
            meetings = load_interpretable_meetings(session)
            meeting = find_meeting(meetings, policy_id)
        if meeting is None:
            raise AnalysisRepositoryError(
                "POLICY_NOT_INTERPRETABLE_MEETING",
                "该政策不是可解读的会议通稿（政治局会议或中央经济工作会议）。",
            )
        return self.repository.create_task(policy_id, requested_by=requested_by, now=self._now())

    def enqueue_for_task(self, task_id: int, *, limit: int) -> list[int]:
        """Queue interpretations for meetings that one crawl task wrote."""
        candidates = self.repository.interpretable_policy_ids_for_task(task_id)
        return self.enqueue(candidates, limit=limit)

    def scan_and_enqueue(self, *, limit: int, requested_by: int | None = None) -> list[int]:
        return self.enqueue(self.uninterpreted_meetings(limit=limit), limit=limit, requested_by=requested_by)

    def enqueue(self, policy_ids: list[int], *, limit: int, requested_by: int | None = None) -> list[int]:
        """Create interpretation tasks, skipping finished and already-queued ones.

        A record produced without a model counts as "done" for now and as
        "upgradeable" once ``llm.base_url``/``model`` are configured, so the
        script-only backlog is filled in automatically later.
        """
        statuses = self.repository.latest_llm_status_by_policy()
        queueable = self._queueable_statuses()
        queued = self.repository.policy_ids_with_open_tasks()
        task_ids: list[int] = []
        for policy_id in policy_ids:
            if len(task_ids) >= limit:
                break
            status = statuses.get(policy_id)
            if status is not None and status not in queueable:
                continue
            if policy_id in queued:
                continue
            try:
                task_ids.append(
                    self.repository.create_task(policy_id, requested_by=requested_by, now=self._now())
                )
            except AnalysisRepositoryError:
                continue
        return task_ids

    def uninterpreted_meetings(self, *, limit: int = 20) -> list[int]:
        """Meetings worth queueing now: never interpreted first, then upgrades.

        Script-only records become candidates as soon as a model is configured,
        which is how the backlog catches up after the model is switched on.
        """
        with self._sessions() as session:
            meetings = load_interpretable_meetings(session)
        statuses = self.repository.latest_llm_status_by_policy()
        queueable = self._queueable_statuses()
        pending: list[int] = []
        upgrades: list[int] = []
        for meeting in reversed(meetings):
            status = statuses.get(meeting.policy_id)
            if status is None:
                pending.append(meeting.policy_id)
            elif status in queueable:
                upgrades.append(meeting.policy_id)
        return (pending + upgrades)[:limit]

    def _queueable_statuses(self) -> set[str]:
        """Statuses that may be (re)queued right now.

        A ``failed`` run is deliberately not retried automatically: a bad key or
        a down provider would otherwise burn one attempt per meeting every day.
        """
        if self._llm.is_configured:
            return {LLM_DISABLED}
        return set()

    def run(self, task_id: int) -> AnalysisTaskStatus:
        analysis = AnalysisRepository(self._sessions)
        try:
            task = analysis.get(task_id)
            if task is None:
                raise AnalysisRepositoryError("ANALYSIS_TASK_NOT_FOUND", "分析任务不存在。")
            if task.task_type != POLITBURO_INTERPRETATION_VALUE:
                raise AnalysisRepositoryError("ANALYSIS_TASK_TYPE_INVALID", "该任务不是会议解读任务。")
            if self.repository.has_interpretation_for_task(task_id):
                analysis.add_log(task_id, "info", "该任务已有解读结果，跳过重复执行。")
                return analysis.finish(task_id, AnalysisTaskStatus.SUCCEEDED, self._now())

            policies = analysis.load_policies(task_id)
            if not policies:
                raise AnalysisRepositoryError("POLICY_NOT_FOUND", "任务未关联任何政策。")
            policy_id = policies[0][0]
            analysis.add_log(task_id, "info", "开始会议解读。", {"policy_id": policy_id})

            outcome = self._interpret(policy_id)
            analysis.add_log(
                task_id,
                "info",
                "机械差分完成。",
                {
                    "changes": outcome["diff"]["stats"]["total_changes"],
                    "first_use": len(outcome["diff"]["first_use"]),
                    "disappeared": len(outcome["diff"]["disappeared"]),
                    "baseline": outcome["baseline_policy_id"],
                    "rotation": rotation_summary(outcome["diff"].get("rotation") or {}),
                },
            )
            if outcome["llm_status"] == LLM_SUCCEEDED:
                analysis.add_log(
                    task_id,
                    "info",
                    "大模型解读完成。",
                    {"guard": summarize_guard(outcome["guard_obj"])},
                )
            elif outcome["error"]:
                analysis.add_log(task_id, "warning", outcome["error"], {})

            self.repository.save(
                task_id=task_id,
                policy_id=policy_id,
                baseline_policy_id=outcome["baseline_policy_id"],
                meeting_type=outcome["meeting_type"],
                agenda_kind=outcome["agenda_kind"],
                lexicon_version=outcome["lexicon_version"],
                diff=outcome["diff"],
                narrative=outcome["narrative"],
                guard=outcome["guard"],
                llm_status=outcome["llm_status"],
                llm_model=outcome["llm_model"],
                predictions=outcome["predictions"],
            )
            return analysis.finish(task_id, AnalysisTaskStatus.SUCCEEDED, self._now())
        except AnalysisRepositoryError as error:
            self._safe_log(task_id, "error", f"会议解读失败：{error}", {"code": error.code})
            return analysis.finish(task_id, AnalysisTaskStatus.FAILED, self._now(), error_summary=str(error))
        except Exception as error:  # noqa: BLE001 - a task must never leak
            _logger.exception("会议解读任务 %s 异常", task_id)
            self._safe_log(task_id, "error", f"会议解读异常：{error}", {})
            return analysis.finish(
                task_id, AnalysisTaskStatus.FAILED, self._now(), error_summary="会议解读执行异常。"
            )

    def _interpret(self, policy_id: int) -> dict[str, Any]:
        with self._sessions() as session:
            meetings = load_interpretable_meetings(session)
        current = find_meeting(meetings, policy_id)
        if current is None:
            raise AnalysisRepositoryError(
                "POLICY_NOT_INTERPRETABLE_MEETING",
                "该政策不是可解读的会议通稿（政治局会议或中央经济工作会议）。",
            )
        selection = select_baselines(meetings, current)
        baseline = selection.primary()
        lexicon = load_lexicon()
        diff = build_diff(current, baseline, list(selection.history), lexicon)
        diff["baseline_selection"] = _selection_summary(selection)
        diff["rotation"] = build_rotation(meetings, current, diff=diff)

        narrative: dict[str, Any] | None = None
        guard: dict[str, Any] = _empty_guard()
        guard_obj = None
        predictions: list[dict[str, Any]] = []
        status = LLM_DISABLED
        model: str | None = None
        error: str | None = None

        if self._llm.is_configured:
            texts = {"current": current.content_text}
            if baseline is not None:
                texts["baseline"] = baseline.content_text
            for item in (diff.get("rotation") or {}).get("years", []):
                if item["policy_id"] == current.policy_id or item["policy_id"] == (
                    None if baseline is None else baseline.policy_id
                ):
                    continue
                previous = find_meeting(meetings, item["policy_id"])
                if previous is not None:
                    texts[f"y{item['year']}"] = previous.content_text
            try:
                client = self._client_factory(self._llm)
                model = client.model
                raw_payload, _response = interpret(
                    diff, lexicon, client, max_input_chars=self._llm.max_input_chars
                )
                guarded, report = apply_guardrails(
                    raw_payload,
                    texts=texts,
                    lexicon=lexicon,
                    today=self._now().date(),
                    meeting_date=current.occurred_on,
                    rotation=diff.get("rotation"),
                )
                narrative = guarded
                guard = report.as_dict()
                guard_obj = report
                predictions = guarded.get("predictions", [])
                status = LLM_SUCCEEDED
            except LLMError as llm_error:
                status = LLM_FAILED
                error = f"大模型解读失败，仅保留机械差分：{llm_error}"
                _logger.warning("会议解读大模型调用失败：%s", llm_error)
            except Exception as llm_error:  # noqa: BLE001 - degrade, do not lose the diff
                status = LLM_FAILED
                error = f"大模型解读异常，仅保留机械差分：{type(llm_error).__name__}"
                _logger.exception("会议解读大模型调用异常")
        else:
            error = "未配置大模型，仅生成机械差分。可在系统配置中填写 llm.base_url 与 llm.model。"

        return {
            "diff": diff,
            "narrative": narrative,
            "guard": guard,
            "guard_obj": guard_obj,
            "predictions": predictions,
            "llm_status": status,
            "llm_model": model,
            "baseline_policy_id": None if baseline is None else baseline.policy_id,
            "meeting_type": meeting_type(current.occurred_on, current.series),
            "agenda_kind": agenda_kind(current.title, current.content_text),
            "lexicon_version": lexicon.version,
            "error": error,
        }

    def _safe_log(self, task_id: int, level: str, message: str, context: dict[str, Any]) -> None:
        try:
            AnalysisRepository(self._sessions).add_log(task_id, level, message, context)
        except Exception:  # noqa: BLE001 - logging must never mask the failure
            _logger.debug("写入分析日志失败", exc_info=True)


def default_client(settings: LLMSettings) -> ChatClient:
    return ChatClient(
        settings.base_url,
        settings.api_key.get_secret_value(),
        settings.model,
        timeout=settings.timeout_seconds,
        temperature=settings.temperature,
        max_output_tokens=settings.max_output_tokens,
        trust_env=settings.trust_env,
    )


def _selection_summary(selection: BaselineSelection) -> dict[str, Any]:
    def entry(meeting: MeetingRecord | None) -> dict[str, Any] | None:
        if meeting is None:
            return None
        return {
            "policy_id": meeting.policy_id,
            "title": meeting.title,
            "occurred_on": meeting.occurred_on.isoformat(),
            "meeting_type": meeting_type(meeting.occurred_on, meeting.series),
        }

    return {
        "year_over_year": entry(selection.year_over_year),
        "same_slot_previous": entry(selection.same_slot_previous),
        "immediately_previous": entry(selection.immediately_previous),
        "primary": baseline_label(selection),
        "history_size": len(selection.history),
    }


def _empty_guard() -> dict[str, Any]:
    return {
        "ok": True,
        "verified_quotes": 0,
        "rejected_quotes": [],
        "tone_flags": [],
        "over_interpretation": [],
        "rejected_predictions": [],
        "violations": ["未启用大模型，仅输出机械差分结果"],
        "confidence_counts": {},
        "repairs": 0,
    }


def build_for_policy(
    meetings: list[MeetingRecord],
    policy_id: int,
    *,
    today: date | None = None,
    llm: LLMSettings | None = None,
    client_factory: Callable[[LLMSettings], ChatClient] | None = None,
) -> dict[str, Any]:
    """Pure helper used by tests and by the script-only preview path."""
    del today, llm, client_factory
    current = find_meeting(meetings, policy_id)
    if current is None:
        raise LookupError("meeting not found")
    selection = select_baselines(meetings, current)
    lexicon = load_lexicon()
    diff = build_diff(current, selection.primary(), list(selection.history), lexicon)
    diff["baseline_selection"] = _selection_summary(selection)
    return diff
