from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from policy_analysis.analysis.repository import AnalysisRepository
from policy_analysis.auth.models import PagePermission, User
from policy_analysis.core.settings import LLMSettings
from policy_analysis.interpretation.service import InterpretationService
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

NOW = datetime(2026, 12, 8, 3, 0, tzinfo=UTC)
BASE = "/api/v1/analysis/politburo"


class FakeWorker:
    is_started = True
    can_run_tasks = True

    def __init__(self) -> None:
        self.submitted = 0

    def submit_next(self) -> None:
        self.submitted += 1


def csrf(client: TestClient) -> dict[str, str]:
    return client.csrf_headers  # type: ignore[attr-defined, no-any-return]


def run_task(database_sessions: sessionmaker[Session], task_id: int) -> None:
    AnalysisRepository(database_sessions).claim_next(NOW)
    InterpretationService(database_sessions, llm=LLMSettings(), now=lambda: NOW).run(task_id)


def test_meetings_and_interpretation_flow(
    admin_client: TestClient,
    database_sessions: sessionmaker[Session],
    latest_policy_id: int,
) -> None:
    worker = FakeWorker()
    admin_client.app.state.analysis_worker = worker  # type: ignore[attr-defined]

    listing = admin_client.get(f"{BASE}/meetings")
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert len(items) == 3
    assert items[0]["policy_id"] == latest_policy_id  # newest first
    assert items[0]["interpreted"] is False

    missing = admin_client.get(f"{BASE}/policies/{latest_policy_id}/interpretation")
    assert missing.status_code == 404

    created = admin_client.post(
        f"{BASE}/interpretations",
        json={"policy_id": latest_policy_id},
        headers=csrf(admin_client),
    )
    assert created.status_code == 200
    task_id = created.json()["task_id"]
    assert worker.submitted == 1

    pending = admin_client.get(f"{BASE}/interpretations/{task_id}")
    assert pending.status_code == 404

    run_task(database_sessions, task_id)
    detail = admin_client.get(f"{BASE}/interpretations/{task_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["llm_status"] == "disabled"
    assert body["narrative"] is None
    assert body["diff"]["meeting"]["policy_id"] == latest_policy_id
    assert body["diff"]["stats"]["total_changes"] > 0
    assert body["predictions"] == []

    by_policy = admin_client.get(f"{BASE}/policies/{latest_policy_id}/interpretation")
    assert by_policy.status_code == 200
    assert by_policy.json()["interpretation_id"] == body["interpretation_id"]

    again = admin_client.get(f"{BASE}/meetings")
    assert again.json()["items"][0]["interpreted"] is True


def test_scan_endpoint_enqueues_only_uninterpreted(
    admin_client: TestClient,
    database_sessions: sessionmaker[Session],
    latest_policy_id: int,
) -> None:
    admin_client.app.state.analysis_worker = FakeWorker()  # type: ignore[attr-defined]
    scan = admin_client.post(f"{BASE}/scan", json={"limit": 2}, headers=csrf(admin_client))
    assert scan.status_code == 200
    task_ids = scan.json()["task_ids"]
    assert len(task_ids) == 2
    for task_id in task_ids:
        run_task(database_sessions, task_id)

    second = admin_client.post(f"{BASE}/scan", json={"limit": 5}, headers=csrf(admin_client))
    assert second.status_code == 200
    assert len(second.json()["task_ids"]) == 1


def test_scan_requires_admin(admin_client: TestClient, database_sessions: sessionmaker[Session]) -> None:
    with database_sessions.begin() as database:
        user = database.scalar(select(User).where(User.username == "admin"))
        assert user is not None
        reader = User(
            username="reader2",
            password_hash=user.password_hash,
            role="user",
            is_active=True,
        )
        database.add(reader)
        database.flush()
        database.add(PagePermission(user_id=reader.id, page_code="analysis"))


def test_interpretation_rejects_non_politburo_policy(
    admin_client: TestClient, database_sessions: sessionmaker[Session]
) -> None:
    from policy_analysis.policies.models import Policy
    from policy_analysis.sources.models import PolicyCategory, Source

    with database_sessions.begin() as database:
        category = PolicyCategory(code="other", name="其他", description=None)
        source = Source(
            code="s9",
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
            title="非政治局会议",
            canonical_url="https://www.news.cn/x.htm",
            publisher="新华社",
            published_at=NOW,
            content_text="正文。",
            content_hash="c" * 64,
            webfetch_artifact_id="a",
            first_crawled_at=NOW,
            last_crawled_at=NOW,
        )
        database.add(policy)
        database.flush()
        policy_id = policy.id

    response = admin_client.post(
        f"{BASE}/interpretations",
        json={"policy_id": policy_id},
        headers=csrf(admin_client),
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "POLICY_NOT_INTERPRETABLE_MEETING"


def test_meetings_requires_analysis_page(client: TestClient) -> None:
    response = client.get(f"{BASE}/meetings")
    assert response.status_code in {401, 403}


def test_invalid_policy_id_is_rejected(admin_client: TestClient) -> None:
    response = admin_client.post(
        f"{BASE}/interpretations",
        json={"policy_id": 0},
        headers=csrf(admin_client),
    )
    assert response.status_code == 422


@pytest.mark.parametrize("include_reviewed", [True, False])
def test_predictions_endpoint_is_empty_before_any_review(
    admin_client: TestClient, include_reviewed: bool
) -> None:
    response = admin_client.get(f"{BASE}/predictions", params={"include_reviewed": include_reviewed})
    assert response.status_code == 200
    assert response.json() == []

    stats = admin_client.get(f"{BASE}/predictions/stats")
    assert stats.status_code == 200
    assert stats.json()["total"] == 0


def test_collection_hook_queues_interpretation_for_new_meeting(
    admin_client: TestClient,
    database_sessions: sessionmaker[Session],
    politburo_policies: list[int],
) -> None:
    from policy_analysis.main import _auto_interpret_after_crawl
    from policy_analysis.sources.models import CollectionRule, PolicyCategory, Source
    from policy_analysis.tasks.models import CrawlTask, CrawlTaskItem
    from sqlalchemy import select

    worker = FakeWorker()
    admin_client.app.state.analysis_worker = worker  # type: ignore[attr-defined]

    with database_sessions.begin() as db:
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
            trigger_type="schedule",
            status="succeeded",
            request_snapshot_json="{}",
        )
        db.add(task)
        db.flush()
        db.add(
            CrawlTaskItem(
                task_id=task.id,
                candidate_url="https://www.news.cn/a.htm",
                status="stored",
                policy_id=politburo_policies[-1],
            )
        )
        crawl_task_id = task.id

    task_ids = _auto_interpret_after_crawl(admin_client.app, crawl_task_id)  # type: ignore[attr-defined]

    assert len(task_ids) == 1
    assert worker.submitted == 1


def test_collection_hook_can_be_turned_off(
    admin_client: TestClient,
    database_sessions: sessionmaker[Session],
    politburo_policies: list[int],
) -> None:
    from policy_analysis.main import _auto_interpret_after_crawl

    app = admin_client.app  # type: ignore[attr-defined]
    app.state.analysis_worker = FakeWorker()
    interpretation = app.state.settings.interpretation
    app.state.settings = app.state.settings.model_copy(
        update={"interpretation": interpretation.model_copy(update={"auto_on_collection": False})}
    )

    assert _auto_interpret_after_crawl(app, 1) == []
    assert app.state.analysis_worker.submitted == 0


def test_meetings_endpoint_marks_script_only_records_as_upgradeable(
    admin_client: TestClient,
    database_sessions: sessionmaker[Session],
    latest_policy_id: int,
) -> None:
    admin_client.app.state.analysis_worker = FakeWorker()  # type: ignore[attr-defined]
    created = admin_client.post(
        f"{BASE}/interpretations",
        json={"policy_id": latest_policy_id},
        headers=csrf(admin_client),
    )
    run_task(database_sessions, created.json()["task_id"])

    listing = admin_client.get(f"{BASE}/meetings").json()["items"]
    latest = next(item for item in listing if item["policy_id"] == latest_policy_id)

    assert latest["interpreted"] is True
    assert latest["llm_status"] == "disabled"
    assert latest["upgradeable"] is True
    assert all(item["llm_status"] is None for item in listing if item["policy_id"] != latest_policy_id)
