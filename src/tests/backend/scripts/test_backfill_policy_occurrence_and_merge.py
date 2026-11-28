from __future__ import annotations

import hashlib
from datetime import date, datetime
from zoneinfo import ZoneInfo

from policy_analysis.policies.models import Policy
from policy_analysis.sources.models import PolicyCategory, Source
from policy_analysis.tasks.models import CrawlTask, CrawlTaskItem
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from scripts.backfill_policy_occurrence_and_merge import backfill

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _policy(
    source_id: int,
    category_id: int,
    *,
    title: str,
    url: str,
    published_at: datetime,
    content: str,
    occurred_on: date | None = None,
) -> Policy:
    return Policy(
        source_id=source_id,
        category_id=category_id,
        title=title,
        canonical_url=url,
        publisher="新华社",
        occurred_on=occurred_on,
        published_at=published_at,
        content_text=content,
        content_hash=hashlib.sha256(content.encode()).hexdigest(),
        webfetch_artifact_id=url.rsplit("/", 1)[-1],
        first_crawled_at=published_at,
        last_crawled_at=published_at,
    )


def _add_task_item(database_sessions: sessionmaker[Session], policy_id: int) -> int:
    with database_sessions.begin() as database:
        source = database.scalar(select(Source))
        category = database.scalar(select(PolicyCategory))
        assert source is not None and category is not None
        # Reuse the catalog rule if present; create a minimal rule otherwise.
        from policy_analysis.sources.models import CollectionRule

        rule = CollectionRule(
            source_id=source.id,
            category_id=category.id,
            name="测试规则",
            include_keywords_json='["测试"]',
            exclude_keywords_json="[]",
            history_years=5,
            discovery_config_json='{"rss_urls":["https://www.news.cn/rss.xml"]}',
            is_active=True,
        )
        database.add(rule)
        database.flush()
        task = CrawlTask(
            rule_id=rule.id,
            trigger_type="manual",
            status="running",
            request_snapshot_json="{}",
        )
        database.add(task)
        database.flush()
        item = CrawlTaskItem(
            task_id=task.id,
            candidate_url=f"https://www.news.cn/item/{policy_id}.html",
            status="stored",
            policy_id=policy_id,
        )
        database.add(item)
        database.flush()
        return item.id


def test_backfill_refines_occurrence_dates_merges_duplicates_and_repoints_task_items(
    database_sessions: sessionmaker[Session],
) -> None:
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
        category = PolicyCategory(code="central_documents", name="中共中央文件", is_active=True)
        database.add_all([source, category])
        database.flush()
        short = _policy(
            source.id,
            category.id,
            title="新华社消息丨中共中央政治局召开会议 审议重要文件",
            url="https://www.news.cn/politics/20261023/alert.html",
            published_at=datetime(2026, 10, 23, 13, 44, tzinfo=SHANGHAI),
            content="新华社消息丨中共中央政治局召开会议。",
        )
        full = _policy(
            source.id,
            category.id,
            title="中共中央政治局召开会议 审议重要文件",
            url="https://www.news.cn/politics/20261023/full.html",
            published_at=datetime(2026, 10, 24, 9, 0, tzinfo=SHANGHAI),
            content=("新华社北京10月23日电 中共中央政治局10月23日召开会议，审议重要文件，并研究其他事项。"),
        )
        document_full = _policy(
            source.id,
            category.id,
            title="受权发布丨中共中央 国务院关于发展新质生产力的意见",
            url="https://www.news.cn/politics/20261009/document.html",
            published_at=datetime(2026, 10, 9, 18, 0, tzinfo=SHANGHAI),
            content=(
                "新华社北京10月9日电 中共中央 国务院关于发展新质生产力的意见 "
                "一、总体要求。二、大力推进科技创新。三、推动产业创新。"
            ),
        )
        document_summary = _policy(
            source.id,
            category.id,
            title="中共中央、国务院印发《关于发展新质生产力的意见》",
            url="https://www.news.cn/politics/20261009/summary.html",
            published_at=datetime(2026, 10, 9, 19, 0, tzinfo=SHANGHAI),
            content="新华社北京10月9日电 中共中央、国务院印发《关于发展新质生产力的意见》。",
        )
        unrelated = _policy(
            source.id,
            category.id,
            title="中共中央 国务院印发《扩大内需战略规划纲要（2022－2035年）》",
            url="https://www.news.cn/politics/20221214/unrelated.html",
            published_at=datetime(2022, 12, 14, 18, 0, tzinfo=SHANGHAI),
            content="新华社北京12月14日电 扩大内需战略规划纲要印发。",
        )
        database.add_all([short, full, document_full, document_summary, unrelated])
        database.flush()
        ids = {
            "short": short.id,
            "full": full.id,
            "document_full": document_full.id,
            "document_summary": document_summary.id,
            "unrelated": unrelated.id,
        }

    item_ids = {name: _add_task_item(database_sessions, policy_id) for name, policy_id in ids.items()}

    dry = backfill(database_sessions, apply=False)
    assert dry["applied"] is False
    assert len(dry["merged"]) == 2
    with database_sessions() as database:
        assert database.get(Policy, ids["short"]).merged_into_policy_id is None

    result = backfill(database_sessions, apply=True)
    assert result["applied"] is True
    assert len(result["merged"]) == 2

    with database_sessions() as database:
        short = database.get(Policy, ids["short"])
        full = database.get(Policy, ids["full"])
        document_full = database.get(Policy, ids["document_full"])
        document_summary = database.get(Policy, ids["document_summary"])
        unrelated = database.get(Policy, ids["unrelated"])
        assert short is not None and full is not None
        assert document_full is not None and document_summary is not None
        assert unrelated is not None
        assert full.occurred_on == date(2026, 10, 23)
        assert short.occurred_on == date(2026, 10, 23)
        assert short.merged_into_policy_id == full.id
        assert full.merged_into_policy_id is None
        assert document_summary.merged_into_policy_id == document_full.id
        assert document_full.occurred_on == date(2026, 10, 9)
        assert unrelated.merged_into_policy_id is None
        assert unrelated.occurred_on == date(2022, 12, 14)
        repointed = database.get(CrawlTaskItem, item_ids["short"])
        assert repointed is not None and repointed.policy_id == full.id

    second = backfill(database_sessions, apply=True)
    assert second["merged"] == []
    assert second["chain_updates"] == []
    assert second["occurred_on_updated"] == []


def test_backfill_is_dry_run_by_default(database_sessions: sessionmaker[Session]) -> None:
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
        category = PolicyCategory(code="central_documents", name="中共中央文件", is_active=True)
        database.add_all([source, category])
        database.flush()
        policy = _policy(
            source.id,
            category.id,
            title="受权发布丨中共中央 国务院关于发展新质生产力的意见",
            url="https://www.news.cn/politics/20261009/document.html",
            published_at=datetime(2026, 10, 9, 18, 0, tzinfo=SHANGHAI),
            content="新华社北京10月9日电 中共中央 国务院关于发展新质生产力的意见 正文。",
        )
        database.add(policy)
        database.flush()
        policy_id = policy.id

    result = backfill(database_sessions, apply=False)

    assert result["applied"] is False
    assert result["occurred_on_updated"]
    with database_sessions() as database:
        assert database.get(Policy, policy_id).occurred_on is None
