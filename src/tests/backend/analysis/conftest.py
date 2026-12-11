from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from policy_analysis.policies.models import Policy
from policy_analysis.sources.models import PolicyCategory, Source
from sqlalchemy.orm import Session, sessionmaker

NOW = datetime(2026, 8, 1, 0, 0, tzinfo=UTC)
CONTENT = "推动人工智能产业高质量发展，加快数字经济发展。人工智能是核心，产业是基础。"


@pytest.fixture
def policy_id(database_sessions: sessionmaker[Session]) -> int:
    with database_sessions.begin() as database:
        category = PolicyCategory(code="ai", name="人工智能", description=None, is_active=True)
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
        policy = Policy(
            source_id=source.id,
            category_id=category.id,
            title="人工智能产业规划",
            canonical_url="https://www.news.cn/ai1.htm",
            publisher="国务院",
            published_at=NOW,
            content_text=CONTENT,
            content_hash="a" * 64,
            webfetch_artifact_id="art-1",
            first_crawled_at=NOW,
            last_crawled_at=NOW,
        )
        database.add(policy)
        database.flush()
        return policy.id


# ---- 政治局会议情绪与刻度测试共用 ----

DEC_2025 = (
    "新华社北京12月8日电 中共中央政治局12月8日召开会议，分析研究2026年经济工作。"
    "中共中央总书记习近平主持会议。\n"
    "会议认为，今年以来经济运行总体平稳，新质生产力稳步发展，改革开放迈出新步伐，民生保障更加有力。\n"
    "会议强调，做好明年经济工作，要实施更加积极的财政政策和适度宽松的货币政策，"
    "加大逆周期和跨周期调节力度，纵深推进全国统一大市场建设。\n"
    "会议指出，要持续扩大内需、优化供给，推动科技创新和产业创新融合发展，促进就业和消费。\n"
    "会议还研究了其他事项。"
)

JUL_2026 = (
    "新华社北京7月30日电 中共中央政治局7月30日召开会议，分析研究当前经济形势，部署下半年经济工作。\n"
    "会议认为，今年以来我国经济呈现动能向新、结构向优的发展态势，产业升级持续推进。\n"
    "会议强调，要实施好更加积极的财政政策和适度宽松的货币政策，加大逆周期调节力度，"
    "纵深推进全国统一大市场建设，深入整治内卷式竞争。\n"
    "会议指出，要有效扩大国内需求，稳定房地产市场，推动产业升级和就业扩容。\n"
    "会议还研究了其他事项。"
)

DEC_2026 = (
    "新华社北京12月7日电 中共中央政治局12月7日召开会议，分析研究2027年经济工作；"
    "听取中央纪委国家监委工作汇报，研究部署2027年党风廉政建设和反腐败工作。"
    "中共中央总书记习近平主持会议。\n"
    "会议认为，我国经济稳健前行，动能向新、结构向优态势更趋明显，新质生产力引领带动作用增强。\n"
    "会议强调，做好明年经济工作，要坚持稳中求进工作总基调，实施更加积极有效的财政政策"
    "和适度宽松的货币政策，把扩大内需战略摆在突出位置。\n"
    "会议指出，要推动消费扩容提质，促进投资止跌回稳，稳定房地产市场，完善资本市场稳市机制。\n"
    "会议强调，要充分发挥全面从严治党的根本保障作用，把准经济工作正确政治方向。\n"
    "会议指出，中央纪委国家监委坚决落实党中央决策部署，加大一体推进不敢腐不能腐不想腐力度，"
    "集中整治群众身边风腐问题，深化政治巡视。\n"
    "会议还研究了其他事项。"
)

JUN_2026_FLOOD = (
    "新华社北京6月30日电 中共中央政治局6月30日召开会议，研究部署防汛抗旱工作。\n"
    "会议指出，要全力做好防汛抗旱抢险救援，加强灾害监测预警，深入排查风险隐患，"
    "确保人民群众生命财产安全，维护社会稳定。\n"
    "会议还研究了其他事项。"
)


@pytest.fixture
def sentiment_policies(database_sessions: sessionmaker[Session]) -> Iterator[dict[str, int]]:
    ids: dict[str, int] = {}
    with database_sessions.begin() as db:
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
        db.add_all([category, source])
        db.flush()
        docs = [
            ("dec2025", datetime(2025, 12, 8, 6, tzinfo=UTC), DEC_2025),
            ("jun2026", datetime(2026, 6, 30, 6, tzinfo=UTC), JUN_2026_FLOOD),
            ("jul2026", datetime(2026, 7, 30, 6, tzinfo=UTC), JUL_2026),
            ("dec2026", datetime(2026, 12, 7, 6, tzinfo=UTC), DEC_2026),
        ]
        for index, (key, published_at, text) in enumerate(docs, start=1):
            policy = Policy(
                source_id=source.id,
                category_id=category.id,
                title=f"中共中央政治局召开会议 {published_at.date()}",
                canonical_url=f"https://www.news.cn/{key}.html",
                publisher="新华社",
                occurred_on=published_at.date(),
                published_at=published_at,
                content_text=text,
                content_hash=f"{index:064d}",
                webfetch_artifact_id=f"art-{index}",
                first_crawled_at=published_at,
                last_crawled_at=published_at,
            )
            db.add(policy)
            db.flush()
            ids[key] = policy.id
        ids["category"] = category.id
    yield ids
