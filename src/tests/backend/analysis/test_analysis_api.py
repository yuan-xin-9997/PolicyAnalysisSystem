from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from policy_analysis.analysis.repository import AnalysisRepository
from policy_analysis.analysis.runner import AnalysisRunner
from policy_analysis.auth.models import PagePermission, User
from policy_analysis.policies.models import Policy
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

NOW = datetime(2026, 8, 1, 0, 0, tzinfo=UTC)


def csrf(client: TestClient) -> dict[str, str]:
    return client.csrf_headers  # type: ignore[attr-defined, no-any-return]


def grant_analysis_page(database_sessions: sessionmaker[Session], username: str = "reader") -> None:
    with database_sessions.begin() as database:
        user = database.scalar(select(User).where(User.username == username))
        assert user is not None
        database.add(PagePermission(user_id=user.id, page_code="analysis"))


class FakeWorker:
    is_started = True
    can_run_tasks = True

    def __init__(self) -> None:
        self.submitted = 0

    def submit_next(self) -> None:
        self.submitted += 1


def _run_task(database_sessions: sessionmaker[Session], task_id: int) -> None:
    repository = AnalysisRepository(database_sessions)
    repository.claim_next(NOW)
    AnalysisRunner(database_sessions, now=lambda: NOW).run_claimed(task_id)


def test_analysis_api_create_status_results_logs(
    admin_client: TestClient,
    auth_app,
    database_sessions: sessionmaker[Session],
    policy_id: int,
) -> None:
    worker = FakeWorker()
    auth_app.state.analysis_worker = worker
    created = admin_client.post(
        "/api/v1/analysis/tasks",
        json={"policy_ids": [policy_id]},
        headers=csrf(admin_client),
    )
    assert created.status_code == 200
    assert worker.submitted == 1
    task_id = created.json()["task_id"]
    assert created.json()["status"] == "pending"

    _run_task(database_sessions, task_id)

    status = admin_client.get(f"/api/v1/analysis/tasks/{task_id}")
    assert status.status_code == 200
    assert status.json()["status"] == "succeeded"

    words = admin_client.get(f"/api/v1/analysis/tasks/{task_id}/words?top=10")
    assert words.status_code == 200
    assert len(words.json()["items"]) > 0

    relations = admin_client.get(f"/api/v1/analysis/tasks/{task_id}/relations?top=10")
    assert relations.status_code == 200

    logs = admin_client.get(f"/api/v1/analysis/tasks/{task_id}/logs")
    assert logs.status_code == 200
    assert logs.json()["total"] >= 1


def test_analysis_api_lists_history(admin_client: TestClient, auth_app, policy_id: int) -> None:
    auth_app.state.analysis_worker = FakeWorker()
    admin_client.post(
        "/api/v1/analysis/tasks",
        json={"policy_ids": [policy_id]},
        headers=csrf(admin_client),
    )
    listed = admin_client.get("/api/v1/analysis/tasks")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1


def test_comparison_api_generates_difference_report(
    admin_client: TestClient,
    auth_app,
    database_sessions: sessionmaker[Session],
    policy_id: int,
) -> None:
    with database_sessions.begin() as database:
        original = database.get(Policy, policy_id)
        assert original is not None
        second = Policy(
            source_id=original.source_id,
            category_id=original.category_id,
            title="人工智能安全治理规划",
            canonical_url="https://www.news.cn/ai2.htm",
            publisher="网信办",
            published_at=NOW,
            content_text="推动人工智能产业高质量发展，加强数据安全和算法治理。",
            content_hash="b" * 64,
            webfetch_artifact_id="art-2",
            first_crawled_at=NOW,
            last_crawled_at=NOW,
        )
        database.add(second)
        database.flush()
        second_id = second.id

    auth_app.state.analysis_worker = FakeWorker()
    created = admin_client.post(
        "/api/v1/analysis/comparison-tasks",
        json={"policy_ids": [policy_id, second_id]},
        headers=csrf(admin_client),
    )
    assert created.status_code == 200
    task_id = created.json()["task_id"]
    _run_task(database_sessions, task_id)

    task = admin_client.get(f"/api/v1/analysis/tasks/{task_id}")
    assert task.json()["task_type"] == "policy_comparison"
    report = admin_client.get(f"/api/v1/analysis/tasks/{task_id}/comparison-report")
    assert report.status_code == 200
    assert report.json()["task_id"] == task_id
    assert len(report.json()["policies"]) == 2
    assert len(report.json()["pair_differences"]) == 1


def test_comparison_api_requires_two_distinct_policies(
    admin_client: TestClient, auth_app, policy_id: int
) -> None:
    auth_app.state.analysis_worker = FakeWorker()
    response = admin_client.post(
        "/api/v1/analysis/comparison-tasks",
        json={"policy_ids": [policy_id, policy_id]},
        headers=csrf(admin_client),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "COMPARISON_REQUIRES_TWO_POLICIES"


def test_analysis_api_permissions_and_csrf(
    client: TestClient,
    admin_client: TestClient,
    user_client: TestClient,
    database_sessions: sessionmaker[Session],
    policy_id: int,
) -> None:
    assert client.get("/api/v1/analysis/tasks").status_code == 401
    assert user_client.get("/api/v1/analysis/tasks").status_code == 403
    grant_analysis_page(database_sessions)
    assert user_client.get("/api/v1/analysis/tasks").status_code == 200
    assert admin_client.post("/api/v1/analysis/tasks", json={"policy_ids": [policy_id]}).status_code == 403
    assert (
        admin_client.post(
            "/api/v1/analysis/tasks", json={"policy_ids": []}, headers=csrf(admin_client)
        ).status_code
        == 422
    )
    missing = admin_client.post(
        "/api/v1/analysis/tasks",
        json={"policy_ids": [999999]},
        headers=csrf(admin_client),
    )
    assert missing.status_code == 404


def test_analysis_api_rejects_over_schema_limit(admin_client: TestClient, auth_app, policy_id: int) -> None:
    auth_app.state.analysis_worker = FakeWorker()
    response = admin_client.post(
        "/api/v1/analysis/tasks",
        json={"policy_ids": [policy_id] * 101},
        headers=csrf(admin_client),
    )
    assert response.status_code == 422


def test_analysis_api_rejects_over_configured_limit(
    admin_client: TestClient, auth_app, policy_id: int
) -> None:
    auth_app.state.analysis_worker = FakeWorker()
    settings = auth_app.state.settings
    analysis = settings.analysis.model_copy(update={"max_policies_per_task": 1})
    auth_app.state.settings = settings.model_copy(update={"analysis": analysis})
    response = admin_client.post(
        "/api/v1/analysis/tasks",
        json={"policy_ids": [policy_id, policy_id]},
        headers=csrf(admin_client),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "ANALYSIS_TOO_MANY_POLICIES"


def test_sentiment_api_returns_category_points_and_transparent_terms(
    admin_client: TestClient,
    policy_id: int,
) -> None:
    response = admin_client.get("/api/v1/analysis/sentiment")

    assert response.status_code == 200
    body = response.json()
    assert body["categories"]
    assert body["category"]["policy_count"] == 1
    assert body["total"] == 1
    point = body["items"][0]
    assert point["policy_id"] == policy_id
    assert point["label"] == "发展"
    assert point["score"] > 0
    assert point["development_count"] > point["security_count"]
    assert point["development_terms"]
    assert point["security_terms"] == []

    filtered = admin_client.get(
        "/api/v1/analysis/sentiment",
        params={"category_id": body["category"]["id"]},
    )
    assert filtered.status_code == 200
    assert filtered.json()["items"][0]["policy_id"] == policy_id

    missing = admin_client.get(
        "/api/v1/analysis/sentiment",
        params={"category_id": 999999},
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "POLICY_CATEGORY_NOT_FOUND"


def test_policy_sentiment_feed_exposes_policy_occurrence_and_sentiment(
    admin_client: TestClient,
    policy_id: int,
) -> None:
    response = admin_client.get(
        "/api/v1/analysis/policy-sentiment",
        params={"page": 1, "page_size": 1, "order": "desc"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["model"]["name"] == "development-security-word"
    assert body["keyword_config_version"]
    assert body["model"]["version"] == 3
    assert body["model"]["threshold"] == 15.0
    assert body["total"] == 1
    assert body["page"] == 1
    assert body["page_size"] == 1
    assert body["has_more"] is False
    assert body["categories"][0]["policy_count"] == 1

    item = body["items"][0]
    assert item["policy_id"] == policy_id
    assert item["title"] == "人工智能产业规划"
    assert item["occurred_on"] == "2026-08-01"
    assert item["published_at"].startswith("2026-08-01T00:00:00")
    assert item["source"]["code"] == "xinhua"
    assert item["category"]["code"] == "ai"
    assert item["keyword_config_version"] == 0
    assert item["sentiment"]["label"] == "发展"
    assert item["sentiment"]["score"] > 0
    assert item["sentiment"]["development_terms"]
    assert item["sentiment"]["security_terms"] == []
    assert item["sentiment"]["keyword_source"] == "default"

    category_id = body["categories"][0]["id"]
    filtered = admin_client.get(
        "/api/v1/analysis/policy-sentiment",
        params={"category_id": category_id, "occurred_from": "2026-08-01", "occurred_to": "2026-08-01"},
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1

    invalid = admin_client.get(
        "/api/v1/analysis/policy-sentiment",
        params={"occurred_from": "2026-08-02", "occurred_to": "2026-08-01"},
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "INVALID_DATE_RANGE"


def test_sentiment_keywords_can_be_customized_per_category(
    admin_client: TestClient,
    policy_id: int,
) -> None:
    initial = admin_client.get("/api/v1/analysis/sentiment-keywords")
    assert initial.status_code == 200
    body = initial.json()
    assert body["defaults"]["development_keywords"]
    category = body["categories"][0]
    assert category["code"] == "ai"
    assert category["is_customized"] is False
    assert category["keyword_config_version"] == 0
    baseline_feed = admin_client.get("/api/v1/analysis/policy-sentiment")
    baseline_version = baseline_feed.json()["keyword_config_version"]

    updated = admin_client.put(
        f"/api/v1/analysis/sentiment-keywords/{category['id']}",
        headers=csrf(admin_client),
        json={
            "development_keywords": ["不存在的词"],
            "security_keywords": ["人工智能"],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["is_customized"] is True
    assert updated.json()["keyword_config_version"] == 1
    assert updated.json()["security_keywords"] == ["人工智能"]

    chart = admin_client.get(
        "/api/v1/analysis/sentiment",
        params={"category_id": category["id"]},
    )
    assert chart.status_code == 200
    point = chart.json()["items"][0]
    assert point["label"] == "安全"
    assert point["score"] == -100
    assert point["development_count"] == 0
    assert point["security_count"] >= 1

    feed = admin_client.get(
        "/api/v1/analysis/policy-sentiment",
        params={"category_id": category["id"]},
    )
    assert feed.status_code == 200
    feed_item = feed.json()["items"][0]
    assert feed_item["sentiment"]["keyword_source"] == "category"
    assert feed_item["keyword_config_version"] == 1
    assert feed.json()["keyword_config_version"] != baseline_version
    assert feed_item["sentiment"]["label"] == "安全"

    reset = admin_client.delete(
        f"/api/v1/analysis/sentiment-keywords/{category['id']}",
        headers=csrf(admin_client),
    )
    assert reset.status_code == 200
    assert reset.json()["is_customized"] is False
    assert reset.json()["keyword_config_version"] == 2
    assert reset.json()["development_keywords"] == body["defaults"]["development_keywords"]

    rejected = admin_client.put(
        f"/api/v1/analysis/sentiment-keywords/{category['id']}",
        headers=csrf(admin_client),
        json={"development_keywords": [], "security_keywords": []},
    )
    assert rejected.status_code == 400
    assert rejected.json()["error"]["code"] == "SENTIMENT_KEYWORDS_EMPTY"
