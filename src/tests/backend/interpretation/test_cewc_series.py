"""CEWC support: its own series, its own baselines, its own prompt label.

The Central Economic Work Conference is annual and falls in the same December
window as a Politburo meeting, so these tests pin the one behaviour that matters:
a CEWC diff must never be anchored on a Politburo communique.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from policy_analysis.analysis.vocabulary import load_lexicon
from policy_analysis.core.settings import LLMSettings
from policy_analysis.interpretation.differ import build_diff
from policy_analysis.interpretation.profiles import (
    CEWC_SERIES,
    POLITBURO_SERIES,
    load_interpretable_meetings,
    meeting_summary,
    meeting_type,
    select_baselines,
)
from policy_analysis.interpretation.prompts import build_user_prompt, meeting_label, system_prompt
from policy_analysis.interpretation.service import InterpretationService
from policy_analysis.policies.models import Policy
from policy_analysis.sources.models import CollectionRule, PolicyCategory, Source
from policy_analysis.tasks.models import CrawlTask, CrawlTaskItem
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

DEC_2025_POLITBURO = "\n".join(
    [
        "新华社北京12月8日电 中共中央政治局12月8日召开会议，分析研究2026年经济工作。",
        "会议认为，今年以来我国经济运行总体平稳、稳中有进，新质生产力稳步发展。",
        "会议强调，做好明年经济工作，要坚持稳中求进工作总基调，实施更加积极有为的宏观政策。",
        "会议指出，明年经济工作要继续实施更加积极的财政政策和适度宽松的货币政策。",
        "会议还研究了其他事项。",
    ]
)

CEWC_CORE = (
    "会议指出，明年经济工作要坚持稳中求进工作总基调，完整准确全面贯彻新发展理念，"
    "加快构建新发展格局，着力推动高质量发展，坚持扩大内需这个战略基点，"
    "实施更加积极的财政政策和适度宽松的货币政策，发挥存量政策和增量政策集成效应，"
    "加大逆周期和跨周期调节力度，持续激发经营主体活力，纵深推进全国统一大市场建设，"
    "培育壮大新质生产力，推动科技创新和产业创新融合发展。"
)


def _communique(intro: str, core: str) -> str:
    return "\n".join(
        [
            intro,
            "会议认为，今年以来我国经济运行总体平稳、稳中有进，高质量发展扎实推进，"
            "主要目标任务即将完成，中国式现代化迈出新的坚实步伐，同时也要看到经济运行中"
            "存在不少困难挑战，外部环境变化带来的不利影响加深。",
            core,
            "会议强调，要加强党对经济工作的全面领导，坚持干字当头，增强信心、迎难而上、"
            "奋发有为，确保党中央各项决策部署落到实处，树立和践行正确政绩观，"
            "坚决反对形式主义、官僚主义。",
            "会议指出，要着力稳就业、稳企业、稳市场、稳预期，兜牢民生底线，"
            "统筹发展和安全，防范化解重点领域风险，保持社会大局稳定，"
            "做好岁末年初各项工作，确保人民群众温暖过冬、安心过节。",
            "会议指出，要深化重点领域改革，扩大高水平对外开放，"
            "稳步扩大制度型开放，推动共建一带一路高质量发展，"
            "统筹推进新型城镇化和乡村全面振兴，促进城乡融合发展，"
            "加强生态文明建设，协同推进降碳、减污、扩绿、增长。"
            "要持续巩固拓展脱贫攻坚成果，确保不发生规模性返贫致贫，"
            "用心用情办好民生实事，不断增强人民群众获得感幸福感安全感。",
            "会议号召，全党全国各族人民要更加紧密地团结在党中央周围，"
            "坚定信心、开拓奋进，为全面建设社会主义现代化国家开好局起好步。",
            "会议还研究了其他事项。",
        ]
    )


CEWC_2025 = _communique(
    "新华社北京12月11日电 中央经济工作会议12月10日至11日在北京举行。",
    CEWC_CORE.replace("新质生产力", "新质生产力"),
)
CEWC_2026 = _communique(
    "新华社北京12月10日电 中央经济工作会议12月9日至10日在北京举行。",
    CEWC_CORE.replace("纵深推进全国统一大市场建设", "纵深推进全国统一大市场建设，深入整治内卷式竞争"),
)
CEWC_BRIEF = "12月10日，中央经济工作会议在北京举行。习近平出席会议并发表重要讲话。新华社记者 摄"
CEWC_COVERAGE = (
    "坚定信心凝聚共识 推动经济持续向新向优向好发展——与会同志谈贯彻落实中央经济工作会议精神\n"
    + CEWC_2026.split("\n", 1)[1]
)


@pytest.fixture
def cewc_policies(database_sessions: sessionmaker[Session]) -> dict[str, int]:
    """One Politburo December meeting plus two CEWC communiques and a brief."""
    ids: dict[str, int] = {}
    with database_sessions.begin() as database:
        politburo_category = PolicyCategory(code="politburo_meeting", name="中央政治局会议", description=None)
        # The CEWC category is user-created, so only the name is stable.
        cewc_category = PolicyCategory(code="custom_cewc", name="中央经济工作会议", description=None)
        source = Source(
            code="xinhua",
            name="新华网",
            organization="新华社",
            base_url="https://www.news.cn/",
            adapter_type="xinhua",
            allowed_domains_json='["news.cn"]',
            is_active=True,
        )
        database.add_all([politburo_category, cewc_category, source])
        database.flush()

        rows = [
            ("politburo_2025", politburo_category.id, "2025-12-08", DEC_2025_POLITBURO, "政治局 2025"),
            ("cewc_2025", cewc_category.id, "2025-12-11", CEWC_2025, "中央经济工作会议 2025"),
            ("cewc_2026", cewc_category.id, "2026-12-10", CEWC_2026, "中央经济工作会议 2026"),
            ("cewc_brief", cewc_category.id, "2026-12-10", CEWC_BRIEF, "中央经济工作会议 图片稿"),
            (
                "cewc_coverage",
                cewc_category.id,
                "2026-12-11",
                CEWC_COVERAGE,
                "坚定信心凝聚共识 推动经济持续向新向优向好发展——与会同志谈贯彻落实中央经济工作会议精神",
            ),
        ]
        for index, (key, category_id, day, text, title) in enumerate(rows, start=1):
            published_at = datetime.fromisoformat(f"{day}T06:00:00+00:00").astimezone(UTC)
            policy = Policy(
                source_id=source.id,
                category_id=category_id,
                title=title,
                canonical_url=f"https://www.news.cn/politics/{key}.html",
                publisher="新华社",
                occurred_on=published_at.date(),
                published_at=published_at,
                content_text=text,
                content_hash=f"{index:064d}",
                webfetch_artifact_id=f"art-{key}",
                first_crawled_at=published_at,
                last_crawled_at=published_at,
            )
            database.add(policy)
            database.flush()
            ids[key] = policy.id
    return ids


def test_cewc_meetings_load_as_their_own_series(
    cewc_policies: dict[str, int], database_sessions: sessionmaker[Session]
) -> None:
    with database_sessions() as session:
        meetings = load_interpretable_meetings(session)

    by_id = {meeting.policy_id: meeting for meeting in meetings}
    assert by_id[cewc_policies["cewc_2025"]].series == CEWC_SERIES
    assert by_id[cewc_policies["cewc_2026"]].series == CEWC_SERIES
    assert by_id[cewc_policies["politburo_2025"]].series == POLITBURO_SERIES
    # The same-day photo caption and the coverage piece are not the meeting
    # record, so they stay out of the module and out of the baseline pool.
    assert cewc_policies["cewc_brief"] not in by_id
    assert cewc_policies["cewc_coverage"] not in by_id


def test_cewc_baseline_is_last_year_cewc_not_politburo(
    cewc_policies: dict[str, int], database_sessions: sessionmaker[Session]
) -> None:
    with database_sessions() as session:
        meetings = load_interpretable_meetings(session)

    current = next(m for m in meetings if m.policy_id == cewc_policies["cewc_2026"])
    selection = select_baselines(meetings, current)

    assert selection.primary() is not None
    assert selection.primary().policy_id == cewc_policies["cewc_2025"]
    assert selection.year_over_year is not None
    assert selection.year_over_year.series == CEWC_SERIES
    assert all(meeting.series == CEWC_SERIES for meeting in selection.history)


def test_cewc_meeting_type_and_label(
    cewc_policies: dict[str, int], database_sessions: sessionmaker[Session]
) -> None:
    with database_sessions() as session:
        meetings = load_interpretable_meetings(session)

    current = next(m for m in meetings if m.policy_id == cewc_policies["cewc_2026"])
    assert meeting_type(current.occurred_on, current.series) == "annual"
    summary = meeting_summary(current)
    assert summary["series"] == CEWC_SERIES
    assert summary["series_label"] == "中央经济工作会议"

    lexicon = load_lexicon()
    selection = select_baselines(meetings, current)
    diff = build_diff(current, selection.primary(), list(selection.history), lexicon)
    assert "中央经济工作会议" in diff["meeting_type_label"]
    assert diff["baseline"] is not None
    assert diff["baseline"]["policy_id"] == cewc_policies["cewc_2025"]


def test_prompts_name_the_meeting_series(
    cewc_policies: dict[str, int], database_sessions: sessionmaker[Session]
) -> None:
    with database_sessions() as session:
        meetings = load_interpretable_meetings(session)

    cewc = next(m for m in meetings if m.policy_id == cewc_policies["cewc_2026"])
    politburo = next(m for m in meetings if m.policy_id == cewc_policies["politburo_2025"])

    assert meeting_label({"meeting": meeting_summary(cewc)}) == "中央经济工作会议"
    assert "中央经济工作会议" in system_prompt({"meeting": meeting_summary(cewc)})
    assert "中央经济工作会议" not in system_prompt({"meeting": meeting_summary(politburo)})
    prompt = build_user_prompt({"meeting": meeting_summary(cewc)}, load_lexicon())
    assert "中央经济工作会议" in prompt


def test_collection_auto_enqueue_covers_cewc(
    cewc_policies: dict[str, int], database_sessions: sessionmaker[Session]
) -> None:
    """A crawl that stores the CEWC communique must queue an interpretation by itself."""
    now = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
    with database_sessions.begin() as db:
        source = db.scalar(select(Source))
        category = db.scalar(select(PolicyCategory).where(PolicyCategory.name == "中央经济工作会议"))
        assert source is not None and category is not None
        rule = CollectionRule(
            source_id=source.id,
            category_id=category.id,
            name="中央经济工作会议",
            include_keywords_json="[]",
            exclude_keywords_json="[]",
            history_years=1,
            discovery_config_json="{}",
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        db.add(rule)
        db.flush()
        crawl_task = CrawlTask(
            rule_id=rule.id,
            trigger_type="manual",
            status="succeeded",
            request_snapshot_json="{}",
        )
        db.add(crawl_task)
        db.flush()
        db.add(
            CrawlTaskItem(
                task_id=crawl_task.id,
                candidate_url="https://www.news.cn/politics/cewc-2026.html",
                status="stored",
                policy_id=cewc_policies["cewc_2026"],
            )
        )
        crawl_task_id = crawl_task.id

    service = InterpretationService(database_sessions, llm=LLMSettings(), now=lambda: now)
    task_ids = service.enqueue_for_task(crawl_task_id, limit=5)

    assert len(task_ids) == 1


def test_load_interpretable_meetings_filters_by_series(
    cewc_policies: dict[str, int], database_sessions: sessionmaker[Session]
) -> None:
    with database_sessions() as session:
        cewc_only = load_interpretable_meetings(session, series=CEWC_SERIES)
        politburo_only = load_interpretable_meetings(session, series=POLITBURO_SERIES)
        everything = load_interpretable_meetings(session)

    assert cewc_only and all(meeting.series == CEWC_SERIES for meeting in cewc_only)
    assert politburo_only and all(meeting.series == POLITBURO_SERIES for meeting in politburo_only)
    # 过滤在 SQL 里做，两个系列之和必须等于不过滤的结果，不能多也不能少。
    assert {m.policy_id for m in cewc_only} | {m.policy_id for m in politburo_only} == {
        m.policy_id for m in everything
    }
    assert len(cewc_only) + len(politburo_only) == len(everything)


def test_meetings_endpoint_scopes_the_list_by_series(
    cewc_policies: dict[str, int], admin_client: TestClient
) -> None:
    def items(**params: str) -> list[dict]:
        response = admin_client.get("/api/v1/analysis/politburo/meetings", params=params)
        assert response.status_code == 200
        return response.json()["items"]

    everything = items()
    cewc_items = items(series="cewc")
    politburo_items = items(series="politburo")

    assert {item["series"] for item in cewc_items} == {"cewc"}
    assert {item["series"] for item in politburo_items} == {"politburo"}
    assert len(cewc_items) + len(politburo_items) == len(everything)
    assert len(cewc_items) < len(everything)
