from __future__ import annotations

from datetime import UTC, datetime

import pytest
from policy_analysis.analysis.models import (
    POLITBURO_INTERPRETATION_VALUE,
    AnalysisTask,
    AnalysisTaskPolicy,
)
from policy_analysis.core.settings import LLMSettings
from policy_analysis.interpretation.llm import LLMError
from policy_analysis.interpretation.service import InterpretationService
from policy_analysis.sources.models import CollectionRule, PolicyCategory, Source
from policy_analysis.tasks.models import CrawlTask, CrawlTaskItem
from policy_analysis.tasks.scheduler import INTERPRETATION_SCAN_JOB_ID, TaskScheduler
from policy_analysis.tasks.worker import TaskWorker
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

NOW = datetime(2026, 12, 8, 3, 0, tzinfo=UTC)


def _service(sessions: sessionmaker[Session]) -> InterpretationService:
    return InterpretationService(sessions, llm=LLMSettings(), now=lambda: NOW)


def _make_crawl_task(
    sessions: sessionmaker[Session], policy_ids: list[int], *, status: str = "stored"
) -> int:
    with sessions.begin() as db:
        source = db.scalar(select(Source))
        category = db.scalar(select(PolicyCategory).where(PolicyCategory.code == "politburo_meeting"))
        assert source is not None and category is not None
        rule = CollectionRule(
            source_id=source.id,
            category_id=category.id,
            name="中央政治局会议",
            include_keywords_json='["中央政治局召开会议"]',
            exclude_keywords_json="[]",
            history_years=5,
            discovery_config_json='{"rss_urls":[],"channel_urls":[]}',
            is_active=True,
            created_at=NOW,
            updated_at=NOW,
        )
        db.add(rule)
        db.flush()
        task = CrawlTask(
            rule_id=rule.id,
            trigger_type="manual",
            status="succeeded",
            request_snapshot_json="{}",
        )
        db.add(task)
        db.flush()
        for index, policy_id in enumerate(policy_ids):
            db.add(
                CrawlTaskItem(
                    task_id=task.id,
                    candidate_url=f"https://www.news.cn/{index}.html",
                    status=status,
                    policy_id=policy_id,
                )
            )
        return task.id


def test_enqueue_for_task_queues_only_politburo_meetings(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, [politburo_policies[-1]])

    task_ids = _service(database_sessions).enqueue_for_task(crawl_task_id, limit=5)

    assert len(task_ids) == 1
    with database_sessions() as db:
        task = db.scalar(select(AnalysisTask).where(AnalysisTask.id == task_ids[0]))
        link = db.scalar(select(AnalysisTaskPolicy).where(AnalysisTaskPolicy.task_id == task_ids[0]))
    assert task is not None and task.task_type == POLITBURO_INTERPRETATION_VALUE
    assert link is not None and link.policy_id == politburo_policies[-1]


def test_re_crawl_that_only_saw_duplicates_does_not_enqueue(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, [politburo_policies[-1]], status="duplicate")

    assert _service(database_sessions).enqueue_for_task(crawl_task_id, limit=5) == []


def test_enqueue_skips_policy_that_already_has_a_queued_task(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, [politburo_policies[-1]])
    service = _service(database_sessions)

    first = service.enqueue_for_task(crawl_task_id, limit=5)
    second = service.enqueue_for_task(crawl_task_id, limit=5)

    assert len(first) == 1
    assert second == []


def test_enqueue_skips_interpreted_policy(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, [politburo_policies[-1]])
    service = _service(database_sessions)
    task_id = service.enqueue_for_task(crawl_task_id, limit=5)[0]
    from policy_analysis.analysis.repository import AnalysisRepository

    AnalysisRepository(database_sessions).claim_next(NOW)
    service.run(task_id)

    assert service.enqueue_for_task(crawl_task_id, limit=5) == []


def test_enqueue_respects_the_per_run_cap(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, politburo_policies)

    assert len(_service(database_sessions).enqueue_for_task(crawl_task_id, limit=2)) == 2
    assert len(_service(database_sessions).enqueue_for_task(crawl_task_id, limit=2)) == 1


def test_scan_endpoint_uses_the_same_dedupe(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    service = _service(database_sessions)
    assert len(service.scan_and_enqueue(limit=2)) == 2
    assert len(service.scan_and_enqueue(limit=5)) == 1


class _StubClient:
    """Minimal stand-in for ChatClient; never touches the network."""

    model = "stub-model"

    def __init__(self, payload: dict | None = None, error: Exception | None = None) -> None:
        import json

        self._payload = payload
        self._error = error
        self._json = json

    def complete(self, system: str, user: str) -> str:
        del system, user
        if self._error is not None:
            raise self._error
        return self._json.dumps(self._payload, ensure_ascii=False)


class _Runner:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def __call__(self, task_id: int):
        self.calls.append(task_id)

        class Result:
            status = "succeeded"

        return Result()


def test_task_worker_invokes_finished_hook(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, [politburo_policies[-1]])
    finished: list[int] = []
    runner = _Runner()
    worker = TaskWorker(
        database_sessions,
        runner_factory=lambda: runner,
        on_finished=finished.append,
    )

    worker._run(crawl_task_id)  # noqa: SLF001 - exercising the hook synchronously

    assert runner.calls == [crawl_task_id]
    assert finished == [crawl_task_id]


def test_task_worker_survives_a_failing_hook(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, [politburo_policies[-1]])

    def boom(_task_id: int) -> None:
        raise RuntimeError("hook failed")

    worker = TaskWorker(database_sessions, runner_factory=lambda: _Runner(), on_finished=boom)

    result = worker._run(crawl_task_id)  # noqa: SLF001

    assert getattr(result, "status", None) == "succeeded"


def test_scheduler_registers_the_daily_scan_job(database_sessions: sessionmaker[Session]) -> None:
    disabled = TaskScheduler(database_sessions, interpretation_scan=lambda: 0, interpretation_scan_hour=None)
    disabled.sync_jobs()
    assert INTERPRETATION_SCAN_JOB_ID not in disabled.job_ids

    enabled = TaskScheduler(database_sessions, interpretation_scan=lambda: 0, interpretation_scan_hour=4)
    enabled.sync_jobs()
    assert INTERPRETATION_SCAN_JOB_ID in enabled.job_ids


def test_scheduler_scan_calls_back_and_swallows_errors(database_sessions: sessionmaker[Session]) -> None:
    calls: list[int] = []

    def scan() -> int:
        calls.append(1)
        return 3

    assert TaskScheduler(database_sessions, interpretation_scan=scan).scan_interpretations() == 3
    assert calls == [1]

    def boom() -> int:
        raise RuntimeError("scan failed")

    assert TaskScheduler(database_sessions, interpretation_scan=boom).scan_interpretations() == 0
    assert TaskScheduler(database_sessions).scan_interpretations() == 0


def test_scan_is_disabled_by_configuration(database_sessions: sessionmaker[Session]) -> None:
    from policy_analysis.core.settings import InterpretationSettings

    settings = InterpretationSettings(daily_scan=False)
    offset = settings.daily_scan_hour if settings.daily_scan else None
    scheduler = TaskScheduler(
        database_sessions,
        interpretation_scan=(lambda: 0) if settings.daily_scan else None,
        interpretation_scan_hour=offset,
    )
    scheduler.sync_jobs()
    assert INTERPRETATION_SCAN_JOB_ID not in scheduler.job_ids
    assert scheduler.scan_interpretations() == 0


@pytest.mark.parametrize("hour", [0, 4, 23])
def test_scan_hour_round_trips_through_settings(hour: int) -> None:
    from policy_analysis.core.settings import InterpretationSettings

    assert InterpretationSettings(daily_scan_hour=hour).daily_scan_hour == hour


def _run(sessions: sessionmaker[Session], service: InterpretationService, task_id: int) -> None:
    from policy_analysis.analysis.repository import AnalysisRepository

    AnalysisRepository(sessions).claim_next(NOW)
    service.run(task_id)


def test_script_only_record_is_upgraded_once_a_model_is_configured(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, [politburo_policies[-1]])
    plain = _service(database_sessions)
    first = plain.enqueue_for_task(crawl_task_id, limit=5)[0]
    _run(database_sessions, plain, first)
    assert plain.repository.get_detail(task_id=first)["llm_status"] == "disabled"

    # Without a model there is nothing to upgrade to.
    assert plain.enqueue_for_task(crawl_task_id, limit=5) == []
    assert politburo_policies[-1] not in plain.uninterpreted_meetings(limit=5)

    with_model = InterpretationService(
        database_sessions,
        llm=LLMSettings(base_url="https://api.example.com", model="m"),
        now=lambda: NOW,
    )
    upgrade = with_model.enqueue_for_task(crawl_task_id, limit=5)

    assert len(upgrade) == 1
    assert upgrade[0] != first


def test_upgrade_produces_a_new_record_and_supersedes_the_old_one(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, [politburo_policies[-1]])
    plain = _service(database_sessions)
    first = plain.enqueue_for_task(crawl_task_id, limit=5)[0]
    _run(database_sessions, plain, first)

    stub = _StubClient(
        {
            "headline": "升级后的解读",
            "one_liner": "一句话",
            "sections": [],
            "readings": [],
            "institutional": [],
            "predictions": [],
            "caveats": [],
        }
    )
    with_model = InterpretationService(
        database_sessions,
        llm=LLMSettings(base_url="https://api.example.com", model="m"),
        now=lambda: NOW,
        client_factory=lambda _s: stub,
    )
    second = with_model.enqueue_for_task(crawl_task_id, limit=5)[0]
    _run(database_sessions, with_model, second)

    detail = with_model.repository.get_detail(policy_id=politburo_policies[-1])
    assert detail is not None
    assert detail["llm_status"] == "succeeded"
    assert detail["narrative"]["headline"] == "升级后的解读"
    assert detail["interpretation_id"] != first

    summaries = with_model.repository.list_summaries()
    assert len(summaries) == 1
    assert summaries[0]["interpretation_id"] == detail["interpretation_id"]


def test_failed_runs_are_not_retried_automatically(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, [politburo_policies[-1]])
    settings = LLMSettings(base_url="https://api.example.com", model="m")
    service = InterpretationService(
        database_sessions,
        llm=settings,
        now=lambda: NOW,
        client_factory=lambda _s: _StubClient(error=LLMError("上游 500")),
    )
    task_id = service.enqueue_for_task(crawl_task_id, limit=5)[0]
    _run(database_sessions, service, task_id)
    assert service.repository.get_detail(task_id=task_id)["llm_status"] == "failed"

    assert service.enqueue_for_task(crawl_task_id, limit=5) == []
    assert politburo_policies[-1] not in service.uninterpreted_meetings(limit=5)


def test_pending_meetings_are_queued_before_upgrades(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    plain = _service(database_sessions)
    oldest = _make_crawl_task(database_sessions, [politburo_policies[0]])
    task_id = plain.enqueue_for_task(oldest, limit=5)[0]
    _run(database_sessions, plain, task_id)

    with_model = InterpretationService(
        database_sessions,
        llm=LLMSettings(base_url="https://api.example.com", model="m"),
        now=lambda: NOW,
    )
    ordered = with_model.uninterpreted_meetings(limit=5)

    assert ordered[-1] == politburo_policies[0]
    assert set(ordered[:-1]) == set(politburo_policies[1:])


def test_meeting_options_expose_llm_status_and_upgrade_flag(
    database_sessions: sessionmaker[Session], politburo_policies: list[int]
) -> None:
    crawl_task_id = _make_crawl_task(database_sessions, [politburo_policies[-1]])
    plain = _service(database_sessions)
    task_id = plain.enqueue_for_task(crawl_task_id, limit=5)[0]
    _run(database_sessions, plain, task_id)

    options = plain.meeting_options()
    latest = options[0]
    assert latest["policy_id"] == politburo_policies[-1]
    assert latest["interpreted"] is True
    assert latest["llm_status"] == "disabled"
    assert latest["upgradeable"] is True

    untouched = options[1]
    assert untouched["interpreted"] is False
    assert untouched["llm_status"] is None
    assert untouched["upgradeable"] is False
