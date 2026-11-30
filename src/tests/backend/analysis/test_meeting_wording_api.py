from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from policy_analysis.policies.models import Policy
from policy_analysis.sources.models import PolicyCategory, Source
from sqlalchemy.orm import Session, sessionmaker

ENDPOINT = "/api/v1/analysis/meeting-wording"
ECONOMIC_TITLE = "中共中央政治局召开会议 分析研究当前经济形势和经济工作"
GENERIC_TITLE = "中共中央政治局召开会议"


@pytest.fixture
def meetings(database_sessions: sessionmaker[Session]) -> dict[str, int]:
    samples = {
        "yoy": (
            "2025-07-30",
            GENERIC_TITLE,
            "会议分析研究当前经济形势和经济工作。会议提出，支持房地产市场平稳发展。",
        ),
        "previous": (
            "2026-04-28",
            ECONOMIC_TITLE,
            "会议分析研究当前经济形势和经济工作。会议强调，促进房地产市场平稳发展。",
        ),
        "flood": ("2026-06-30", "中共中央政治局召开会议 研究部署防汛抗旱工作", "会议要求确保防汛安全。"),
        "current": (
            "2026-07-30",
            ECONOMIC_TITLE,
            "会议分析研究当前经济形势和经济工作。会议强调，加快推动房地产市场止跌回稳，扩大内需。"
            "会议还研究了防汛抗旱工作。会议要求做好防汛抢险救援，确保群众生命安全。",
        ),
        "extra": (
            "2026-09-24",
            ECONOMIC_TITLE,
            "会议分析研究当前经济形势和经济工作。会议要求，加大力度提振消费。",
        ),
        "mixed": (
            "2026-10-01",
            ECONOMIC_TITLE,
            "新华社北京10月1日电 中共中央政治局召开会议，分析研究当前经济形势和经济工作，"
            "审议《中国共产党领导全面依法治国工作条例》。\n"
            "会议指出，党的十八大以来，全面从严治党取得伟大成就。要推进科技创新。\n"
            "会议认为，今年以来我国经济运行总体平稳。\n"
            "会议强调，要提振消费。\n"
            "会议指出，制定《中国共产党领导全面依法治国工作条例》。要深化改革。",
        ),
        "incomplete": ("2026-12-07", "中共中央政治局召开会议 分析研究2027年经济工作", "新华社消息"),
    }
    with database_sessions.begin() as database:
        category = PolicyCategory(code="politburo_meeting", name="中央政治局会议", is_active=True)
        source = Source(
            code="xinhua",
            name="新华网",
            organization="新华社",
            base_url="https://www.news.cn/",
            adapter_type="xinhua",
            allowed_domains_json='["news.cn"]',
            is_active=True,
        )
        database.add_all([category, source])
        database.flush()
        ids = {}
        for name, (day, title, body) in samples.items():
            published_at = datetime.fromisoformat(day).replace(tzinfo=UTC)
            policy = Policy(
                source_id=source.id,
                category_id=category.id,
                title=title,
                canonical_url=f"https://www.news.cn/meetings/{name}.htm",
                publisher="新华社",
                occurred_on=date.fromisoformat(day),
                published_at=published_at,
                content_text=body,
                content_hash=name,
                webfetch_artifact_id=name,
                first_crawled_at=published_at,
                last_crawled_at=published_at,
            )
            database.add(policy)
            database.flush()
            ids[name] = policy.id
        return ids


def test_compares_economic_agendas_with_same_month_and_previous_meeting(
    admin_client: TestClient,
    meetings: dict[str, int],
) -> None:
    response = admin_client.get(ENDPOINT, params={"policy_id": meetings["current"]})
    assert response.status_code == 200
    report = response.json()
    assert report["status"] == "ready"
    assert report["current"]["policy_id"] == meetings["current"]
    assert report["baseline"]["policy_id"] == meetings["yoy"]
    assert meetings["flood"] not in {meeting["policy_id"] for meeting in report["meetings"]}
    extra = next(item for item in report["meetings"] if item["policy_id"] == meetings["extra"])
    assert extra["slot"] == "extra"

    previous = admin_client.get(ENDPOINT, params={"policy_id": meetings["current"], "comparison": "previous"})
    assert previous.json()["baseline"]["policy_id"] == meetings["previous"]


def test_counts_only_economic_body_and_pairs_original_wording(
    admin_client: TestClient,
    meetings: dict[str, int],
) -> None:
    report = admin_client.get(ENDPOINT, params={"policy_id": meetings["current"]}).json()
    assert report["current"]["han_chars"] == len(
        "会议分析研究当前经济形势和经济工作会议强调加快推动房地产市场止跌回稳扩大内需",
    )
    topics = {topic["key"]: topic for topic in report["topics"]}
    assert "public-safety" not in topics
    growth = next(term for term in topics["demand"]["terms"] if term["term"] == "扩大内需")
    assert growth["current"]["count"] == 1 and growth["baseline"]["count"] == 0
    assert growth["current"]["per_thousand"] == round(1000 / report["current"]["han_chars"], 2)

    housing = topics["housing"]
    assert housing["current"]["count"] == 2
    assert housing["baseline"]["count"] == 1
    assert housing["evidence"]["subject"] == "房地产"
    assert "加快推动房地产市场止跌回稳" in "".join(item["text"] for item in housing["evidence"]["current"])
    assert any(item["changed"] for item in housing["evidence"]["current"])
    assert report["baseline"]["canonical_url"].endswith("/yoy.htm")


def test_missing_baseline_and_incomplete_body_do_not_produce_deltas(
    admin_client: TestClient,
    meetings: dict[str, int],
) -> None:
    missing = admin_client.get(ENDPOINT, params={"policy_id": meetings["extra"]}).json()
    assert (missing["status"], missing["baseline"], missing["topics"]) == ("missing_baseline", None, [])
    incomplete = admin_client.get(
        ENDPOINT,
        params={"policy_id": meetings["incomplete"], "comparison": "previous"},
    ).json()
    assert (incomplete["status"], incomplete["topics"]) == ("insufficient_text", [])
    assert admin_client.get(ENDPOINT, params={"policy_id": meetings["flood"]}).status_code == 404


def test_mixed_agenda_excludes_opening_and_closing_non_economic_topics(
    admin_client: TestClient,
    meetings: dict[str, int],
) -> None:
    response = admin_client.get(
        ENDPOINT,
        params={"policy_id": meetings["mixed"], "comparison": "previous"},
    ).json()
    assert response["current"]["han_chars"] == len("会议认为今年以来我国经济运行总体平稳会议强调要提振消费")
    assert [topic["key"] for topic in response["topics"]] == ["demand"]


def test_empty_collection_returns_no_meetings(admin_client: TestClient) -> None:
    assert admin_client.get(ENDPOINT).json()["status"] == "no_meetings"


def test_meeting_wording_mcp_contract(auth_app) -> None:
    tools = {tool.name: tool for tool in auth_app.state.mcp_server._tool_manager.list_tools()}
    tool = tools["compare_meeting_wording"]
    assert set(tool.parameters["$defs"]["CompareMeetingWording"]["properties"]) == {"policy_id", "comparison"}
