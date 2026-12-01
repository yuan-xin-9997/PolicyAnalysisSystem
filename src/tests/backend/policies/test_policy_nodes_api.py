from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta

from policy_analysis.policies.models import Policy
from policy_analysis.sources.models import PolicyCategory, Source


def _seed_nodes(database_sessions) -> dict[str, int]:
    with database_sessions.begin() as database:
        source = Source(
            code="xinhua",
            name="新华网",
            organization="新华社",
            base_url="https://www.news.cn/",
            adapter_type="xinhua",
            allowed_domains_json='["news.cn"]',
            is_active=True,
        )
        category = PolicyCategory(
            code="central_committee_plenum",
            name="中国共产党中央委员会公报",
            description="中国共产党第十六届中央委员会以来的历次全体会议公报",
            is_active=True,
        )
        database.add_all([source, category])
        database.flush()
        rows = [
            ("中国共产党第二十届中央委员会第一次全体会议公报", "2022-10-23"),
            ("中国共产党第二十届中央委员会第二次全体会议公报", "2023-02-28"),
            ("中国共产党第二十届中央委员会第三次全体会议公报", "2024-07-18"),
        ]
        for index, (title, occurred) in enumerate(rows):
            content = f"{title}正文{index}"
            database.add(
                Policy(
                    source_id=source.id,
                    category_id=category.id,
                    title=title,
                    canonical_url=f"https://www.news.cn/plenum/{occurred}.html",
                    publisher="新华社",
                    occurred_on=date.fromisoformat(occurred),
                    published_at=datetime.fromisoformat(f"{occurred}T02:00:00+00:00"),
                    content_text=content,
                    content_hash=hashlib.sha256(content.encode()).hexdigest(),
                    webfetch_artifact_id=f"artifact-{index}",
                    first_crawled_at=datetime(2026, 11, 1, tzinfo=UTC),
                    last_crawled_at=datetime(2026, 11, 1, tzinfo=UTC),
                    updated_at=datetime(2026, 11, 1, tzinfo=UTC),
                )
            )
        return {"category_id": category.id, "source_id": source.id}


def test_policy_nodes_declare_a_discrete_irregular_series(admin_client, database_sessions) -> None:
    ids = _seed_nodes(database_sessions)

    response = admin_client.get("/api/v1/policies/nodes?category_code=central_committee_plenum&order=asc")

    assert response.status_code == 200, response.text
    body = response.json()
    series = body["series"]
    assert series["kind"] == "discrete_event"
    assert series["regular"] is False
    assert series["frequency"] == "irregular"
    assert series["observation_unit"] == "policy_event"
    assert series["observation_schedule"] == "event_driven"
    assert "离散标的" in series["statement"]
    assert "不存在按日或按周的连续观测值" in series["statement"]
    assert series["category"] == {
        "id": ids["category_id"],
        "code": "central_committee_plenum",
        "name": "中国共产党中央委员会公报",
        "node_count": 3,
    }
    assert series["node_count"] == 3
    assert series["first_occurred_on"] == "2022-10-23"
    assert series["last_occurred_on"] == "2024-07-18"
    assert series["gap_days"] == {"min_days": 128, "max_days": 506, "mean_days": 317.0}
    assert body["total"] == 3
    assert body["has_more"] is False
    assert [item["occurred_on"] for item in body["items"]] == [
        "2022-10-23",
        "2023-02-28",
        "2024-07-18",
    ]
    first = body["items"][0]
    assert first["title"] == "中国共产党第二十届中央委员会第一次全体会议公报"
    assert first["canonical_url"] == "https://www.news.cn/plenum/2022-10-23.html"
    assert first["days_since_previous"] is None
    assert [item["days_since_previous"] for item in body["items"]] == [None, 128, 506]
    assert first["category"]["code"] == "central_committee_plenum"
    assert first["source"]["code"] == "xinhua"
    assert body["categories"] == [
        {
            "id": ids["category_id"],
            "code": "central_committee_plenum",
            "name": "中国共产党中央委员会公报",
            "node_count": 3,
        }
    ]


def test_policy_nodes_pagination_and_incremental_filters(admin_client, database_sessions) -> None:
    _seed_nodes(database_sessions)

    page = admin_client.get(
        "/api/v1/policies/nodes?category_code=central_committee_plenum&page=2&page_size=2&order=asc"
    )
    assert page.status_code == 200
    assert page.json()["total"] == 3
    assert page.json()["has_more"] is False
    assert [item["occurred_on"] for item in page.json()["items"]] == ["2024-07-18"]

    windowed = admin_client.get(
        "/api/v1/policies/nodes?category_code=central_committee_plenum"
        "&occurred_from=2023-01-01&occurred_to=2023-12-31&order=asc"
    )
    assert windowed.status_code == 200
    assert windowed.json()["total"] == 1
    assert windowed.json()["items"][0]["days_since_previous"] is None
    assert windowed.json()["series"]["gap_days"] == {
        "min_days": None,
        "max_days": None,
        "mean_days": None,
    }

    after_update = admin_client.get(
        "/api/v1/policies/nodes?category_code=central_committee_plenum"
        "&updated_since=2026-11-02T00:00:00%2B00:00"
    )
    assert after_update.status_code == 200
    assert after_update.json()["total"] == 0
    assert after_update.json()["items"] == []


def test_cursor_keeps_watermark_during_historical_insert(admin_client, database_sessions) -> None:
    ids = _seed_nodes(database_sessions)
    endpoint = "/api/v1/policies/nodes"
    params = {"category_id": ids["category_id"], "page_size": 1}
    first = admin_client.get(endpoint, params=params).json()
    with database_sessions.begin() as database:
        database.add(
            Policy(
                **ids,
                title="补采历史政策",
                canonical_url="https://www.news.cn/backfill.html",
                publisher="新华社",
                occurred_on=date(2001, 1, 1),
                published_at=datetime(2001, 1, 1, tzinfo=UTC),
                content_text="历史政策正文",
                content_hash="a" * 64,
                webfetch_artifact_id="backfill",
                first_crawled_at=datetime.now(UTC),
                last_crawled_at=datetime.now(UTC),
            )
        )
    second = admin_client.get(endpoint, params={**params, "cursor": first["next_cursor"]}).json()
    third = admin_client.get(endpoint, params={**params, "cursor": second["next_cursor"]}).json()
    assert first["generated_at"] == second["generated_at"] == third["generated_at"]
    assert [page["items"][0]["occurred_on"] for page in (first, second, third)] == [
        "2022-10-23",
        "2023-02-28",
        "2024-07-18",
    ]
    assert not third["has_more"] and third["next_cursor"] is None
    delta = admin_client.get(endpoint, params={**params, "updated_since": third["generated_at"]}).json()
    assert [item["occurred_on"] for item in delta["items"]] == ["2001-01-01"]


def test_descending_cursor_survives_previous_row_moving_out_of_snapshot(admin_client, database_sessions):
    ids = _seed_nodes(database_sessions)
    endpoint = "/api/v1/policies/nodes"
    params = {"category_id": ids["category_id"], "page_size": 1, "order": "desc"}
    first = admin_client.get(endpoint, params=params).json()
    previous_id = first["items"][0]["policy_id"]
    with database_sessions.begin() as database:
        database.get(Policy, previous_id).title = "修订政策"
    second = admin_client.get(endpoint, params={**params, "cursor": first["next_cursor"]}).json()
    assert first["items"][0]["occurred_on"] == "2024-07-18"
    assert second["items"][0]["occurred_on"] == "2023-02-28"
    delta = admin_client.get(endpoint, params={**params, "updated_since": first["generated_at"]}).json()
    assert [(item["policy_id"], item["title"]) for item in delta["items"]] == [(previous_id, "修订政策")]
    assert delta["items"][0]["days_since_previous"] > 0


def test_policy_nodes_reject_invalid_queries(admin_client, database_sessions) -> None:
    ids = _seed_nodes(database_sessions)

    both = admin_client.get(
        f"/api/v1/policies/nodes?category_id={ids['category_id']}&category_code=central_committee_plenum"
    )
    assert both.status_code == 400
    assert both.json()["error"]["code"] == "INVALID_CATEGORY_FILTER"

    reversed_window = admin_client.get(
        "/api/v1/policies/nodes?occurred_from=2024-01-01&occurred_to=2023-01-01"
    )
    assert reversed_window.status_code == 400
    assert reversed_window.json()["error"]["code"] == "INVALID_DATE_RANGE"

    unknown = admin_client.get("/api/v1/policies/nodes?category_code=missing")
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "POLICY_CATEGORY_NOT_FOUND"

    extra = admin_client.get("/api/v1/policies/nodes?unknown=1")
    assert extra.status_code == 422
    assert extra.json()["error"]["code"] == "VALIDATION_ERROR"


def test_policy_nodes_require_policies_read_scope(admin_client) -> None:
    issued = admin_client.post(
        "/api/v1/credentials",
        headers=admin_client.csrf_headers,
        json={
            "name": "node-feed",
            "scopes": ["policies:read"],
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    analysis_only = admin_client.post(
        "/api/v1/credentials",
        headers=admin_client.csrf_headers,
        json={
            "name": "analysis-only",
            "scopes": ["analysis:read"],
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    assert issued.status_code == 201
    assert analysis_only.status_code == 201

    allowed = admin_client.get(
        "/api/v1/policies/nodes", headers={"Authorization": "Bearer " + issued.json()["secret"]}
    )
    denied = admin_client.get(
        "/api/v1/policies/nodes",
        headers={"Authorization": "Bearer " + analysis_only.json()["secret"]},
    )

    assert allowed.status_code == 200
    assert allowed.json()["items"] == []
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "INSUFFICIENT_SCOPE"


def test_policy_nodes_openapi_and_mcp_contract(admin_client, auth_app) -> None:
    schema = admin_client.get("/openapi.json").json()
    operation = schema["paths"]["/api/v1/policies/nodes"]["get"]
    assert operation["x-required-scope"] == "policies:read"
    feed_schema = schema["components"]["schemas"]["PolicyNodeFeed"]
    item_schema = schema["components"]["schemas"]["PolicyNodeItem"]
    series_schema = schema["components"]["schemas"]["PolicyNodeSeries"]
    assert {"occurred_on", "title", "canonical_url", "days_since_previous"} <= set(item_schema["properties"])
    assert {"kind", "regular", "frequency", "statement", "gap_days"} <= set(series_schema["properties"])
    assert {"series", "categories", "items", "generated_at"} <= set(feed_schema["properties"])

    tools = {tool.name: tool for tool in auth_app.state.mcp_server._tool_manager.list_tools()}
    tool = tools["list_policy_nodes"]
    assert set(tool.parameters["$defs"]["PolicyNodes"]["properties"]) == {
        "category_id",
        "category_code",
        "occurred_from",
        "occurred_to",
        "updated_since",
        "cursor",
        "page",
        "page_size",
        "order",
    }
