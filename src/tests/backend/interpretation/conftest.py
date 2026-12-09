from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from policy_analysis.policies.models import Policy
from policy_analysis.sources.models import PolicyCategory, Source
from sqlalchemy.orm import Session, sessionmaker

DEC_2025 = "\n".join(
    [
        "新华社北京12月8日电 中共中央政治局12月8日召开会议，分析研究2026年经济工作。"
        "中共中央总书记习近平主持会议。",
        "会议认为，今年以来我国经济运行总体平稳、稳中有进，新质生产力稳步发展，改革开放迈出新步伐。",
        "会议强调，做好明年经济工作，要坚持稳中求进工作总基调，"
        "更好统筹国内经济工作和国际经贸斗争，更好统筹发展和安全，"
        "实施更加积极有为的宏观政策，增强政策前瞻性针对性协同性。",
        "会议指出，明年经济工作要坚持稳中求进、提质增效，"
        "继续实施更加积极的财政政策和适度宽松的货币政策，"
        "发挥存量政策和增量政策集成效应，加大逆周期和跨周期调节力度。"
        "纵深推进全国统一大市场建设，深入整治内卷式竞争。",
        "会议还研究了其他事项。",
    ]
)

JUL_2026 = "\n".join(
    [
        "新华社北京7月30日电 中共中央政治局7月30日召开会议，"
        "分析研究当前经济形势，部署下半年经济工作。中共中央总书记习近平主持会议。",
        "会议认为，今年以来我国经济呈现动能向新、结构向优的发展态势，同时要高度重视经济运行中的困难挑战。",
        "会议强调，做好下半年经济工作，要坚持稳中求进工作总基调，"
        "实施好更加积极的财政政策和适度宽松的货币政策，加大逆周期调节力度，"
        "有力推进两重建设和两新工作。",
        "会议指出，要有效扩大国内需求，深入实施人工智能加行动，"
        "制定实施全国统一大市场建设条例，继续综合整治内卷式竞争。",
        "会议还研究了其他事项。",
    ]
)

DEC_2026 = "\n".join(
    [
        "新华社北京12月7日电 中共中央政治局12月7日召开会议，分析研究2027年经济工作；"
        "听取中央纪委国家监委工作汇报，研究部署2027年党风廉政建设和反腐败工作。"
        "中共中央总书记习近平主持会议。",
        "会议认为，我国经济稳健前行，动能向新、结构向优态势更趋明显，"
        "新质生产力引领带动作用增强，实现了十五五良好开局。",
        "会议强调，做好明年经济工作，要坚持稳中求进工作总基调，"
        "更好统筹国内国际两个大局，更好统筹发展和安全，"
        "把实施扩大内需战略和就业优先战略摆在突出位置，实施积极有为的宏观政策，"
        "以实际行动迎接党的二十一大胜利召开。",
        "会议指出，明年经济工作要坚持稳中求进、以进促稳，保持宏观政策基本稳定。"
        "实施更加积极有效的财政政策，实施适度宽松的货币政策，强化就业优先政策。"
        "培育和激发内需潜力，推动消费扩容提质，促进投资止跌回稳。"
        "推动房地产发展新模式基础制度平稳落地，努力稳住房地产市场。"
        "完善资本市场稳市机制。加强民生保障和促进共同富裕。"
        "严格落实换届纪律，保障换届风清气正。",
        "会议还研究了其他事项。",
    ]
)

MEETINGS = (
    (datetime(2025, 12, 8, 6, tzinfo=UTC), "2025-12-08", DEC_2025),
    (datetime(2026, 7, 30, 6, tzinfo=UTC), "2026-07-30", JUL_2026),
    (datetime(2026, 12, 7, 6, tzinfo=UTC), "2026-12-07", DEC_2026),
)


@pytest.fixture
def politburo_policies(database_sessions: sessionmaker[Session]) -> Iterator[list[int]]:
    ids: list[int] = []
    with database_sessions.begin() as database:
        category = PolicyCategory(code="politburo_meeting", name="中央政治局会议", description=None)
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
        for index, (published_at, day, text) in enumerate(MEETINGS, start=1):
            policy = Policy(
                source_id=source.id,
                category_id=category.id,
                title=f"中共中央政治局召开会议 {day}",
                canonical_url=f"https://www.news.cn/politics/{day}.html",
                publisher="新华社",
                occurred_on=published_at.date(),
                published_at=published_at,
                content_text=text,
                content_hash=f"{index:064d}",
                webfetch_artifact_id=f"art-{index}",
                first_crawled_at=published_at,
                last_crawled_at=published_at,
            )
            database.add(policy)
            database.flush()
            ids.append(policy.id)
    yield ids


@pytest.fixture
def latest_policy_id(politburo_policies: list[int]) -> int:
    return politburo_policies[-1]
