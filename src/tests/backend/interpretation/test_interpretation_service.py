from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from policy_analysis.analysis.models import AnalysisTaskStatus
from policy_analysis.analysis.repository import AnalysisRepository, AnalysisRepositoryError
from policy_analysis.core.settings import LLMSettings
from policy_analysis.interpretation.llm import LLMError
from policy_analysis.interpretation.repository import InterpretationRepositoryError
from policy_analysis.interpretation.service import InterpretationService
from sqlalchemy.orm import Session, sessionmaker

NOW = datetime(2026, 12, 8, 3, 0, tzinfo=UTC)

VALID_NARRATIVE = {
    "headline": "稳字当头，托底资产",
    "one_liner": "基调微调；三处加法；政治坐标切换",
    "sections": [
        {
            "key": "positioning",
            "title": "总判断",
            "text": "对总量保持审慎，对资产价格给出托底承诺。",
            "color": "fact",
            "confidence": "medium",
            "quote": "促进投资止跌回稳",
        }
    ],
    "readings": [
        {
            "change_id": "delete-1",
            "translation": "可能意味着不再加大总量调节",
            "translations": [
                {"hypothesis": "政策转向稳定优先", "basis": "policy", "confidence": "medium"},
                {"hypothesis": "只是篇幅压缩", "basis": "rhetoric", "confidence": "medium"},
            ],
        }
    ],
    "institutional": [
        {
            "text": "财政考核从规模转向效率",
            "winners": "能落地的项目",
            "losers": "只报项目不出工程量者",
            "color": "inference",
            "confidence": "medium",
            "quote": "实施更加积极有效的财政政策",
        }
    ],
    "predictions": [
        {
            "claim": "2027 年不搞新增量大规模刺激",
            "verify_indicator": "政府工作报告与预算报告表述",
            "verify_by": "2027-03-31",
            "falsified_if": "出现大幅提高赤字率或超常规表述",
            "confidence": "medium",
        }
    ],
    "caveats": ["删词也可能是行文取舍"],
}


class StubClient:
    model = "stub-model"

    def __init__(self, payload: dict | None = None, error: Exception | None = None) -> None:
        self._payload = payload
        self._error = error
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        del system, user
        self.calls += 1
        if self._error is not None:
            raise self._error
        return json.dumps(self._payload, ensure_ascii=False)


def _claim(database_sessions: sessionmaker[Session], task_id: int) -> None:
    assert AnalysisRepository(database_sessions).claim_next(NOW) == task_id


def test_script_only_run_persists_diff_without_llm(
    database_sessions: sessionmaker[Session], latest_policy_id: int
) -> None:
    service = InterpretationService(database_sessions, llm=LLMSettings(), now=lambda: NOW)
    task_id = service.create_task(latest_policy_id, requested_by=None)
    _claim(database_sessions, task_id)

    assert service.run(task_id) is AnalysisTaskStatus.SUCCEEDED

    detail = service.repository.get_detail(task_id=task_id)
    assert detail is not None
    assert detail["llm_status"] == "disabled"
    assert detail["narrative"] is None
    assert detail["diff"]["stats"]["total_changes"] > 0
    assert detail["diff"]["baseline_selection"]["primary"] == "year_over_year"
    rotation = detail["diff"]["rotation"]
    assert rotation["series"] == "politburo"
    assert [item["year"] for item in rotation["years"]] == [2025, 2026]
    assert detail["predictions"] == []


def test_llm_run_stores_guarded_narrative_and_ledger(
    database_sessions: sessionmaker[Session], latest_policy_id: int
) -> None:
    settings = LLMSettings(base_url="https://api.example.com", model="m", api_key="k")
    stub = StubClient(VALID_NARRATIVE)
    service = InterpretationService(
        database_sessions, llm=settings, now=lambda: NOW, client_factory=lambda _s: stub
    )
    task_id = service.create_task(latest_policy_id, requested_by=None)
    _claim(database_sessions, task_id)

    assert service.run(task_id) is AnalysisTaskStatus.SUCCEEDED

    detail = service.repository.get_detail(task_id=task_id)
    assert detail is not None
    assert detail["llm_status"] == "succeeded"
    assert detail["llm_model"] == "stub-model"
    assert detail["narrative"]["headline"] == "稳字当头，托底资产"
    assert detail["guard"]["verified_quotes"] == 2
    assert len(detail["predictions"]) == 1
    assert detail["predictions"][0]["verify_by"].isoformat() == "2027-03-31"


def test_llm_failure_degrades_to_script_output(
    database_sessions: sessionmaker[Session], latest_policy_id: int
) -> None:
    settings = LLMSettings(base_url="https://api.example.com", model="m")
    service = InterpretationService(
        database_sessions,
        llm=settings,
        now=lambda: NOW,
        client_factory=lambda _s: StubClient(error=LLMError("上游 500")),
    )
    task_id = service.create_task(latest_policy_id, requested_by=None)
    _claim(database_sessions, task_id)

    assert service.run(task_id) is AnalysisTaskStatus.SUCCEEDED

    detail = service.repository.get_detail(task_id=task_id)
    assert detail is not None
    assert detail["llm_status"] == "failed"
    assert detail["narrative"] is None
    assert detail["diff"]["stats"]["total_changes"] > 0


def test_run_is_idempotent_per_task(database_sessions: sessionmaker[Session], latest_policy_id: int) -> None:
    service = InterpretationService(database_sessions, llm=LLMSettings(), now=lambda: NOW)
    task_id = service.create_task(latest_policy_id, requested_by=None)
    _claim(database_sessions, task_id)
    service.run(task_id)

    AnalysisRepository(database_sessions).claim_next(NOW)
    assert service.run(task_id) is AnalysisTaskStatus.SUCCEEDED
    assert len(service.repository.list_summaries()) == 1


def test_create_task_rejects_non_politburo_policy(database_sessions: sessionmaker[Session]) -> None:
    from policy_analysis.policies.models import Policy
    from policy_analysis.sources.models import PolicyCategory, Source

    with database_sessions.begin() as database:
        category = PolicyCategory(code="ai", name="人工智能", description=None)
        source = Source(
            code="s2",
            name="源",
            organization="新华社",
            base_url="https://www.news.cn/",
            adapter_type="xinhua",
            allowed_domains_json="[]",
            is_active=True,
        )
        database.add_all([category, source])
        database.flush()
        policy = Policy(
            source_id=source.id,
            category_id=category.id,
            title="人工智能规划",
            canonical_url="https://www.news.cn/ai.htm",
            publisher="新华社",
            published_at=NOW,
            content_text="推动人工智能发展。",
            content_hash="b" * 64,
            webfetch_artifact_id="a",
            first_crawled_at=NOW,
            last_crawled_at=NOW,
        )
        database.add(policy)
        database.flush()
        policy_id = policy.id

    service = InterpretationService(database_sessions, llm=LLMSettings(), now=lambda: NOW)
    with pytest.raises(AnalysisRepositoryError):
        service.create_task(policy_id, requested_by=None)


def test_uninterpreted_scan_lists_only_new_meetings(
    database_sessions: sessionmaker[Session], latest_policy_id: int
) -> None:
    service = InterpretationService(database_sessions, llm=LLMSettings(), now=lambda: NOW)
    assert len(service.uninterpreted_meetings()) == 3
    task_id = service.create_task(latest_policy_id, requested_by=None)
    _claim(database_sessions, task_id)
    service.run(task_id)
    remaining = service.uninterpreted_meetings()
    assert len(remaining) == 2
    assert latest_policy_id not in remaining


def test_review_is_write_once(database_sessions: sessionmaker[Session], latest_policy_id: int) -> None:
    settings = LLMSettings(base_url="https://api.example.com", model="m")
    service = InterpretationService(
        database_sessions,
        llm=settings,
        now=lambda: NOW,
        client_factory=lambda _s: StubClient(VALID_NARRATIVE),
    )
    task_id = service.create_task(latest_policy_id, requested_by=None)
    _claim(database_sessions, task_id)
    service.run(task_id)

    prediction = service.repository.predictions()[0]
    reviewed = service.repository.review(
        prediction["id"], outcome="hit", note="兑现", reviewed_by=None, now=NOW
    )
    assert reviewed["outcome"] == "hit"

    with pytest.raises(InterpretationRepositoryError) as error:
        service.repository.review(prediction["id"], outcome="miss", note="改判", reviewed_by=None, now=NOW)
    assert error.value.code == "PREDICTION_ALREADY_REVIEWED"

    stats = service.repository.stats()
    assert stats["reviewed"] == 1
    assert stats["by_confidence"]["medium"]["hit_rate"] == 1.0


def test_overdue_predictions_are_counted(
    database_sessions: sessionmaker[Session], latest_policy_id: int
) -> None:
    settings = LLMSettings(base_url="https://api.example.com", model="m")
    service = InterpretationService(
        database_sessions,
        llm=settings,
        now=lambda: NOW,
        client_factory=lambda _s: StubClient(VALID_NARRATIVE),
    )
    task_id = service.create_task(latest_policy_id, requested_by=None)
    _claim(database_sessions, task_id)
    service.run(task_id)

    later = datetime(2027, 6, 1, tzinfo=UTC).date()
    stats = service.repository.stats(today=later)
    assert stats["overdue"] == 1
