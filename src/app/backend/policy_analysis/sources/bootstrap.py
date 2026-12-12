"""Strict, offline loading and idempotent import of packaged seed URLs.

Each collection scenario is described by a :class:`ScenarioSpec` that binds
together its policy category, source/rule defaults, seed manifest resource,
and validation rules. ``load_seed_manifest`` and ``bootstrap_default_catalog``
operate uniformly over the registered scenarios, so a new rule can be added by
introducing a single :class:`ScenarioSpec` -- no other code changes required.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from policy_analysis.policies.communique import CEWC_SECONDARY_TITLE_MARKERS
from policy_analysis.sources.models import CollectionRule, PolicyCategory, Source
from policy_analysis.sources.schemas import SeedImportResult, SeedUrlImport
from policy_analysis.sources.service import SourceService
from policy_analysis.sources.url_validation import normalized_http_hostname

_RESOURCE_PACKAGE = "policy_analysis.collectors.resources"

# Base registrable domains whose subdomains all belong to the same publisher:
# e.g. politics.people.com.cn / cpc.people.com.cn / m.people.com.cn are all
# People's Daily, news.cctv.com / tv.cctv.com are all CCTV. A host is allowed
# when it equals one of these domains or is a direct/deeper subdomain of it.
_ALLOWED_BASE_DOMAINS = frozenset(
    {
        "news.cn",
        "xinhuanet.com",
        "people.com.cn",
        "cctv.com",
        "csrc.gov.cn",
        "12371.cn",
        "kp.china-embassy.gov.cn",
        "www.ccphistory.org.cn",
        "www.jjckb.cn",
        "www.moe.gov.cn",
        "npc.gov.cn",
        "www.gov.cn",
        "www.spp.gov.cn",
        "www.wzdj.gov.cn",
    }
)


def _host_allowed(host: str) -> bool:
    return any(host == base or host.endswith(f".{base}") for base in _ALLOWED_BASE_DOMAINS)


_OLD_URL_DATE = re.compile(r"/(20\d{2})-(\d{2})/(\d{2})(?:/|$)")
_CURRENT_URL_DATE = re.compile(r"/(20\d{2})(\d{2})(\d{2})(?:/|$)")
# People.com.cn migrated article paths: /n/2012/1117/… and /n1/2017/1027/…
# (a few special-topic pages nest the same date below a channel prefix).
_PEOPLE_CN_URL_DATE = re.compile(r"/n1?/(20\d{2})/(\d{2})(\d{2})(?:/|$)")
_CCTV_URL_DATE = re.compile(r"/(20\d{2})/(\d{2})/(\d{2})/(?:ART|VIDE)")

_MANIFEST_ADAPTER = TypeAdapter(list[SeedUrlImport])

_DEFAULT_SOURCE_CODE = "xinhua"
_DEFAULT_SOURCE_NAME = "新华网"
_DEFAULT_SOURCE_ORGANIZATION = "新华社"
_DEFAULT_SOURCE_BASE_URL = "https://news.cn/"
_DEFAULT_SOURCE_ADAPTER = "xinhua"
_DEFAULT_ALLOWED_DOMAINS = [
    "news.cn",
    "www.news.cn",
    "xinhuanet.com",
    "www.xinhuanet.com",
    "people.com.cn",
    "cctv.com",
]
_DEFAULT_EXCLUDE_KEYWORDS = ["视频"]
# CEWC coverage pieces share the meeting name in the title; excluding them at
# discovery keeps the collector from spending a fetch on a page it would refuse.
_CEWC_EXCLUDE_KEYWORDS = list(dict.fromkeys([*_DEFAULT_EXCLUDE_KEYWORDS, *CEWC_SECONDARY_TITLE_MARKERS]))
_DEFAULT_DISCOVERY = {
    "rss_urls": ["https://www.news.cn/rss/politics.xml"],
    "channel_urls": ["https://www.news.cn/politics/leaders/index.htm"],
}


@dataclass(frozen=True, slots=True)
class ScenarioSpec:
    """A single collection scenario: how to validate, seed, and bootstrap it."""

    key: str
    resource_name: str
    category_code: str
    category_name: str
    category_description: str
    rule_name: str
    include_keywords: tuple[str, ...]
    history_years: int
    earliest_date: date
    latest_date: date
    title_must_contain: tuple[str, ...]
    title_must_not_end_with: tuple[str, ...] = ("-新华网",)
    discovery: dict[str, object] | None = None
    source_code: str = _DEFAULT_SOURCE_CODE
    source_name: str = _DEFAULT_SOURCE_NAME
    source_organization: str = _DEFAULT_SOURCE_ORGANIZATION
    source_base_url: str = _DEFAULT_SOURCE_BASE_URL
    adapter_type: str = _DEFAULT_SOURCE_ADAPTER
    allowed_domains: tuple[str, ...] = tuple(_DEFAULT_ALLOWED_DOMAINS)
    requires_url_date: bool = True
    # 少数官方站点（如中国人大网）只有 http 端口、无 TLS，历史存档种子只能以
    # http 保存；默认仍严格要求 https，仅对该场景显式放开。
    allow_http: bool = False
    trigger_mode: str = "manual"
    cron_expression: str | None = None
    schedule_enabled: bool = False
    exclude_keywords: tuple[str, ...] = tuple(_DEFAULT_EXCLUDE_KEYWORDS)


POLITBURO_SPEC = ScenarioSpec(
    key="politburo",
    resource_name="xinhua_politburo_seed_urls.json",
    category_code="politburo_meeting",
    category_name="中央政治局会议",
    category_description="新华社中央政治局会议通报",
    rule_name="中央政治局会议",
    # Official headlines use several forms: "中共中央政治局召开会议…",
    # "习近平主持中共中央政治局会议…", "中央政治局召开会议…", and the 2013
    # special criticism meeting ("中共中央政治局召开专门会议…").
    include_keywords=(
        "中央政治局召开会议",
        "中央政治局会议",
        "中央政治局召开专门会议",
        "主持政治局会议",
    ),
    # The packaged archive covers every meeting from the 十八届 Politburo
    # (2012-11-16) onward. 2008–2012 pages were removed from the official
    # archives, so the window is widened to 2008 without pretending those
    # entries exist; new verified seeds are accepted as they are found.
    history_years=20,
    earliest_date=date(2008, 1, 1),
    latest_date=date(2026, 12, 31),
    title_must_contain=("政治局",),
    allowed_domains=(*_DEFAULT_ALLOWED_DOMAINS, "cpc.people.com.cn"),
)

POLITBURO_PEOPLE_SPEC = ScenarioSpec(
    key="politburo_people",
    resource_name="people_politburo_seed_urls.json",
    category_code="politburo_meeting",
    category_name="中央政治局会议",
    category_description="人民网中央政治局会议通稿存档（2012-11 起）",
    rule_name="中央政治局会议（人民网存档）",
    include_keywords=POLITBURO_SPEC.include_keywords,
    history_years=20,
    earliest_date=date(2008, 1, 1),
    latest_date=date(2026, 12, 31),
    title_must_contain=("政治局",),
    source_code="people",
    source_name="人民网",
    source_organization="人民日报社",
    source_base_url="https://www.people.com.cn/",
    allowed_domains=("people.com.cn", "cpc.people.com.cn"),
    discovery={"rss_urls": [], "channel_urls": [], "seed_only": True},
)

FINANCE_COUNCIL_SPEC = ScenarioSpec(
    key="finance_council",
    resource_name="xinhua_finance_council_seed_urls.json",
    category_code="finance_council_meeting",
    category_name="中央财经委员会会议",
    category_description="新华社中央财经委员会会议通报",
    rule_name="中央财经委员会会议",
    include_keywords=("中央财经委员会",),
    history_years=9,
    earliest_date=date(2018, 4, 1),
    latest_date=date(2026, 8, 1),
    title_must_contain=("中央财经委员会", "国家中长期经济社会发展战略若干重大问题"),
)

CEWC_SPEC = ScenarioSpec(
    key="cewc",
    resource_name="xinhua_cewc_seed_urls.json",
    category_code="central_economic_work_conference",
    category_name="中央经济工作会议",
    category_description="新华社中央经济工作会议通稿（年度定调次年经济工作）",
    rule_name="中央经济工作会议",
    include_keywords=("中央经济工作会议",),
    # 2012 年起（十八届）每届中央都召开，2012–2025 全部有公开通稿；窗口开到 20 年
    # 是为了让「去年同期」基线真的找得到上一年的通稿。
    history_years=20,
    earliest_date=date(2012, 1, 1),
    latest_date=date(2026, 12, 31),
    title_must_contain=("中央经济工作会议",),
    trigger_mode="schedule",
    cron_expression="0 11,21 * 12 *",
    schedule_enabled=True,
    discovery={
        "rss_urls": [],
        "channel_urls": ["https://www.news.cn/politics/leaders/index.htm"],
    },
    # 侧记、评论、图集同样以「中央经济工作会议」入题，只有通稿要入库。
    exclude_keywords=tuple(_CEWC_EXCLUDE_KEYWORDS),
)

CEWC_ARCHIVE_SPEC = ScenarioSpec(
    key="cewc_official_archive",
    resource_name="12371_cewc_archive_seed_urls.json",
    category_code="central_economic_work_conference",
    category_name="中央经济工作会议",
    category_description="共产党员网历年中央经济工作会议通稿存档（2012–2024）",
    rule_name="中央经济工作会议（历年通稿存档）",
    include_keywords=("中央经济工作会议",),
    # 历年通稿是「去年同期」基线的唯一来源：没有 2012–2024 的存档，
    # 每年的解读都只能报 no_baseline。
    history_years=20,
    earliest_date=date(2012, 1, 1),
    latest_date=date(2026, 12, 31),
    title_must_contain=("中央经济工作会议",),
    source_code="cewc_archive_12371",
    source_name="共产党员网",
    source_organization="共产党员网（12371.cn）",
    source_base_url="https://www.12371.cn/special/lczyjjgzhy/",
    allowed_domains=("www.12371.cn", "news.12371.cn"),
    requires_url_date=False,
    discovery={"rss_urls": [], "channel_urls": [], "seed_only": True},
    exclude_keywords=tuple(_CEWC_EXCLUDE_KEYWORDS),
)

CEWC_NPC_ARCHIVE_SPEC = ScenarioSpec(
    key="cewc_npc_archive",
    resource_name="npc_cewc_archive_seed_urls.json",
    category_code="central_economic_work_conference",
    category_name="中央经济工作会议",
    category_description="中国人大网历年中央经济工作会议通稿存档（2005–2011）",
    rule_name="中央经济工作会议（人大网历史存档）",
    include_keywords=("中央经济工作会议",),
    # 共产党网存档从 2012 年起，2011 年及更早只能取中国人大网的历史页面，
    # 否则「去年同期」基线在 2012 年之前全部缺失；2005 年的通稿需要 21 年
    # 以上的回溯窗口，留出余量取 25 年。
    history_years=25,
    earliest_date=date(2005, 1, 1),
    latest_date=date(2011, 12, 31),
    title_must_contain=("中央经济工作会议",),
    source_code="cewc_archive_npc",
    source_name="中国人大网",
    source_organization="全国人大信息中心（npc.gov.cn）",
    source_base_url="http://www.npc.gov.cn/",
    allowed_domains=("www.npc.gov.cn", "npc.gov.cn"),
    requires_url_date=False,
    # 中国人大网只有 http 端口（https 握手失败），历史存档种子只能以 http 保存。
    allow_http=True,
    discovery={"rss_urls": [], "channel_urls": [], "seed_only": True},
    exclude_keywords=tuple(_CEWC_EXCLUDE_KEYWORDS),
)

STATE_COUNCIL_EXECUTIVE_SPEC = ScenarioSpec(
    key="state_council_executive",
    resource_name="xinhua_state_council_executive_seed_urls.json",
    category_code="state_council_executive_meeting",
    category_name="国务院常务会议",
    category_description="新华社国务院常务会议通稿",
    rule_name="国务院常务会议",
    include_keywords=("国务院常务会议",),
    history_years=5,
    earliest_date=date(2021, 12, 1),
    latest_date=date(2026, 12, 31),
    title_must_contain=("国务院常务会议",),
    # 国务院常务会议通稿固定出现在总理活动页；新华网 RSS 已下线，
    # 仅保留栏目入口，避免每次任务都记录一个必然失败的发现入口。
    discovery={
        "rss_urls": [],
        "channel_urls": [
            "https://www.news.cn/politics/leaders/liqiang/hyhd.htm",
            "https://www.news.cn/politics/leaders/index.htm",
        ],
    },
)

CSRC_PARTY_COMMITTEE_SPEC = ScenarioSpec(
    key="csrc_party_committee",
    resource_name="csrc_party_committee_seed_urls.json",
    category_code="csrc_party_committee_meeting",
    category_name="中国证监会党委会会议",
    category_description="中国证监会党委会会议通稿（证监会官网）",
    rule_name="中国证监会党委会会议",
    include_keywords=(
        "中国证监会党委",
        "证监会党委",
        "中国证监会传达",
        "证监会传达",
        "中国证监会召开党委",
        "证监会召开党委",
    ),
    history_years=10,
    earliest_date=date(2016, 11, 28),
    latest_date=date(2026, 12, 31),
    title_must_contain=("证监会",),
    source_code="csrc",
    source_name="中国证监会",
    source_organization="中国证券监督管理委员会",
    source_base_url="https://www.csrc.gov.cn/",
    adapter_type="csrc",
    allowed_domains=("csrc.gov.cn", "www.csrc.gov.cn"),
    requires_url_date=False,
    trigger_mode="schedule",
    cron_expression="30 10 * * *",
    schedule_enabled=True,
    discovery={
        "rss_urls": [],
        "channel_urls": [
            "https://www.csrc.gov.cn/guestweb4/s?searchWord=%E4%B8%AD%E5%9B%BD%E8%AF%81%E7%9B%91%E4%BC%9A%E5%85%9A%E5%A7%94&uc=1&siteCode=bm56000001&column=%E5%85%A8%E9%83%A8&pageNum=0&pageSize=10",
            "https://www.csrc.gov.cn/guestweb4/s?searchWord=%E4%B8%AD%E5%9B%BD%E8%AF%81%E7%9B%91%E4%BC%9A%E4%BC%A0%E8%BE%BE%E5%AD%A6%E4%B9%A0&uc=1&siteCode=bm56000001&column=%E5%85%A8%E9%83%A8&pageNum=0&pageSize=10",
            "https://www.csrc.gov.cn/guestweb4/s?searchWord=%E8%AF%81%E7%9B%91%E4%BC%9A%E5%85%9A%E5%A7%94&uc=1&siteCode=bm56000001&column=%E5%85%A8%E9%83%A8&pageNum=0&pageSize=10",
        ],
        "channel_fetch_mode": "http",
    },
)

PLENUM_CATEGORY_CODE = "central_committee_plenum"
PLENUM_CATEGORY_NAME = "中国共产党中央委员会公报"
PLENUM_ARCHIVE_START = date(2002, 11, 15)
_PLENUM_TITLE = ("全体会议公报",)
_NO_DISCOVERY: dict[str, object] = {"rss_urls": [], "channel_urls": [], "seed_only": True}

PLENUM_PEOPLE_SPEC = ScenarioSpec(
    key="central_plenum_people",
    resource_name="people_central_plenum_seed_urls.json",
    category_code=PLENUM_CATEGORY_CODE,
    category_name=PLENUM_CATEGORY_NAME,
    category_description="中国共产党第十六届中央委员会以来的历次全体会议公报",
    rule_name=PLENUM_CATEGORY_NAME,
    include_keywords=_PLENUM_TITLE,
    history_years=5,
    earliest_date=PLENUM_ARCHIVE_START,
    latest_date=date(2026, 12, 31),
    title_must_contain=_PLENUM_TITLE,
    source_code="people",
    source_name="人民网",
    source_organization="人民日报社",
    source_base_url="https://www.people.com.cn/",
    allowed_domains=("people.com.cn", "cpc.people.com.cn"),
    requires_url_date=False,
    discovery=_NO_DISCOVERY,
)

PLENUM_OFFICIAL_ARCHIVE_SPEC = ScenarioSpec(
    key="central_plenum_official_archive",
    resource_name="official_central_plenum_archive_seed_urls.json",
    category_code=PLENUM_CATEGORY_CODE,
    category_name=PLENUM_CATEGORY_NAME,
    category_description=PLENUM_PEOPLE_SPEC.category_description,
    rule_name="中国共产党中央委员会公报（官方档案）",
    include_keywords=_PLENUM_TITLE,
    history_years=5,
    earliest_date=PLENUM_ARCHIVE_START,
    latest_date=date(2026, 12, 31),
    title_must_contain=_PLENUM_TITLE,
    source_code="official_plenum_archive",
    source_name="官方全会公报档案",
    source_organization="公报官方发布及转载机构",
    source_base_url="https://www.12371.cn/special/lczgzyqh/",
    allowed_domains=(
        "www.12371.cn",
        "fuwu.12371.cn",
        "news.12371.cn",
        "www.ccphistory.org.cn",
        "www.wzdj.gov.cn",
        "www.moe.gov.cn",
        "kp.china-embassy.gov.cn",
        "www.news.cn",
    ),
    requires_url_date=False,
    discovery=_NO_DISCOVERY,
)

DEFAULT_SCENARIOS: tuple[ScenarioSpec, ...] = (
    POLITBURO_SPEC,
    POLITBURO_PEOPLE_SPEC,
    FINANCE_COUNCIL_SPEC,
    CEWC_SPEC,
    CEWC_ARCHIVE_SPEC,
    CEWC_NPC_ARCHIVE_SPEC,
    STATE_COUNCIL_EXECUTIVE_SPEC,
    CSRC_PARTY_COMMITTEE_SPEC,
    PLENUM_PEOPLE_SPEC,
    PLENUM_OFFICIAL_ARCHIVE_SPEC,
)
DEFAULT_SCENARIO = POLITBURO_SPEC


class SeedManifestError(ValueError):
    """A stable error for an unreadable or invalid all-or-nothing manifest."""


def load_seed_manifest(
    path: Path | None = None,
    spec: ScenarioSpec = DEFAULT_SCENARIO,
) -> tuple[SeedUrlImport, ...]:
    """Load and strictly validate a packaged or explicitly supplied manifest."""

    try:
        payload = _read_manifest(path, spec)
        raw_entries = _parse_raw_manifest(payload)
        entries = _MANIFEST_ADAPTER.validate_json(payload)
        _validate_raw_values(raw_entries, entries)
        _validate_entries(entries, spec)
    except (ImportError, OSError, UnicodeError, ValidationError, ValueError):
        raise SeedManifestError("seed manifest invalid") from None
    return tuple(entries)


def import_seed_manifest(
    source_service: SourceService,
    rule_id: int,
    path: Path | None = None,
    spec: ScenarioSpec = DEFAULT_SCENARIO,
) -> SeedImportResult:
    """Load the entire manifest, then delegate its idempotent transaction."""

    entries = load_seed_manifest(path, spec)
    return source_service.import_seed_urls(rule_id, entries)


@cache
def packaged_plenum_seeds() -> frozenset[tuple[str, str, date]]:
    return frozenset(
        (seed.url, seed.expected_title, seed.expected_published_date)
        for spec in (PLENUM_PEOPLE_SPEC, PLENUM_OFFICIAL_ARCHIVE_SPEC)
        for seed in load_seed_manifest(spec=spec)
    )


def bootstrap_default_catalog(sessions: sessionmaker[Session]) -> dict[str, SeedImportResult]:
    """Ensure every default scenario has a category, source, rule, and seed manifest."""

    results: dict[str, SeedImportResult] = {}
    for spec in DEFAULT_SCENARIOS:
        with sessions.begin() as session:
            category = _ensure_category(session, spec)
            source = _ensure_source(session, spec)
            session.flush()
            rule = _ensure_rule(session, source, category, spec)
            session.flush()
            rule_id = rule.id
        results[spec.key] = import_seed_manifest(SourceService(sessions), rule_id, spec=spec)
    return results


def _read_manifest(path: Path | None, spec: ScenarioSpec) -> bytes:
    if path is not None:
        return path.read_bytes().decode("utf-8").encode("utf-8")
    resource = resources.files(_RESOURCE_PACKAGE).joinpath(spec.resource_name)
    return resource.read_bytes().decode("utf-8").encode("utf-8")


def _ensure_category(session: Session, spec: ScenarioSpec) -> PolicyCategory:
    category = session.scalar(select(PolicyCategory).where(PolicyCategory.code == spec.category_code))
    if category is None:
        # A category the site created through the form is keyed by name only,
        # because its code is a generated ``custom_`` hash. Adopt that row so
        # its policies keep their IDs, then publish the scenario's code as the
        # stable series identifier external subscribers use.
        category = session.scalar(
            select(PolicyCategory)
            .where(PolicyCategory.name == spec.category_name)
            .order_by(PolicyCategory.id)
        )
        if category is not None:
            category.code = spec.category_code
    if category is None:
        category = PolicyCategory(
            code=spec.category_code,
            name=spec.category_name,
            description=spec.category_description,
            is_active=True,
        )
        session.add(category)
    return category


def _ensure_source(session: Session, spec: ScenarioSpec) -> Source:
    source = session.scalar(select(Source).where(Source.code == spec.source_code))
    if source is None:
        source = Source(
            code=spec.source_code,
            name=spec.source_name,
            organization=spec.source_organization,
            base_url=spec.source_base_url,
            adapter_type=spec.adapter_type,
            allowed_domains_json=_encode_json(list(spec.allowed_domains)),
            is_active=True,
        )
        session.add(source)
        return source
    _merge_allowed_domains(source, spec.allowed_domains)
    return source


def _merge_allowed_domains(source: Source, domains: tuple[str, ...]) -> None:
    """Merge default domains missing from an existing source row.

    Sources created before a whitelist expansion keep their stored domains
    and would reject seed URLs from newly added publishers, failing startup.
    The merge is additive so admin-customized domains are preserved.
    """

    try:
        stored = json.loads(source.allowed_domains_json)
    except (TypeError, json.JSONDecodeError):
        return
    if not isinstance(stored, list) or any(not isinstance(item, str) for item in stored):
        return
    merged = list(dict.fromkeys([*stored, *domains]))
    if merged != stored:
        source.allowed_domains_json = _encode_json(merged)


def _merge_exclude_keywords(rule: CollectionRule, keywords: tuple[str, ...]) -> None:
    """Add packaged exclusion keywords to a rule that predates them.

    Rules created before the CEWC exclusion list only carried ``视频``, so a
    re-scan kept fetching side stories. The merge is additive: keywords an
    operator added by hand stay in place.
    """

    try:
        stored = json.loads(rule.exclude_keywords_json)
    except (TypeError, json.JSONDecodeError):
        return
    if not isinstance(stored, list) or any(not isinstance(item, str) for item in stored):
        return
    merged = list(dict.fromkeys([*stored, *keywords]))
    if merged != stored:
        rule.exclude_keywords_json = _encode_json(merged)


def _ensure_rule(
    session: Session, source: Source, category: PolicyCategory, spec: ScenarioSpec
) -> CollectionRule:
    rule = session.scalar(
        select(CollectionRule)
        .where(CollectionRule.name == spec.rule_name)
        .where(CollectionRule.source_id == source.id)
        .where(CollectionRule.category_id == category.id)
    )
    if rule is None:
        rule = CollectionRule(
            source=source,
            category=category,
            name=spec.rule_name,
            include_keywords_json=_encode_json(list(spec.include_keywords)),
            exclude_keywords_json=_encode_json(list(spec.exclude_keywords)),
            history_years=spec.history_years,
            discovery_config_json=_encode_json(
                spec.discovery if spec.discovery is not None else _DEFAULT_DISCOVERY
            ),
            trigger_mode=spec.trigger_mode,
            cron_expression=spec.cron_expression,
            schedule_enabled=spec.schedule_enabled,
            is_active=True,
        )
        session.add(rule)
    else:
        _merge_exclude_keywords(rule, spec.exclude_keywords)
    if rule.history_years < spec.history_years:
        # A site-created rule for the same inventory may start with a one-year
        # window. Widen it so the packaged history is actually reachable; never
        # narrow a window the admin widened by hand.
        rule.history_years = spec.history_years
    return rule


def _encode_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _parse_raw_manifest(payload: bytes) -> list[Any]:
    value = json.loads(payload, object_pairs_hook=_unique_object)
    if not isinstance(value, list):
        raise ValueError("manifest root must be a list")
    return value


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON object key")
        value[key] = item
    return value


def _validate_raw_values(raw_entries: list[Any], entries: list[SeedUrlImport]) -> None:
    if len(raw_entries) != len(entries):
        raise ValueError("manifest item count changed during validation")
    for raw, entry in zip(raw_entries, entries, strict=True):
        if not isinstance(raw, dict) or (
            raw.get("url") != entry.url
            or raw.get("expected_title") != entry.expected_title
            or raw.get("expected_published_date") != entry.expected_published_date.isoformat()
            or raw.get("is_verified") is not True
        ):
            raise ValueError("manifest values must already be canonical")


def _validate_entries(entries: list[SeedUrlImport], spec: ScenarioSpec) -> None:
    if not entries:
        raise ValueError("empty manifest")

    urls: set[str] = set()
    canonical_urls: set[str] = set()
    keys: list[tuple[date, str]] = []
    for entry in entries:
        canonical = _validate_url(entry.url, allow_http=spec.allow_http)
        if entry.url in urls or canonical in canonical_urls:
            raise ValueError("duplicate URL")
        urls.add(entry.url)
        canonical_urls.add(canonical)

        if (
            not any(token in entry.expected_title for token in spec.title_must_contain)
            or any(entry.expected_title.endswith(suffix) for suffix in spec.title_must_not_end_with)
            or entry.is_verified is not True
            or not spec.earliest_date <= entry.expected_published_date <= spec.latest_date
            or (spec.requires_url_date and _url_date(canonical) != entry.expected_published_date)
        ):
            raise ValueError("invalid manifest entry")
        keys.append((entry.expected_published_date, entry.url))

    if keys != sorted(keys):
        raise ValueError("manifest is not sorted")


def _validate_url(url: str, *, allow_http: bool = False) -> str:
    parsed = urlsplit(url)
    host = normalized_http_hostname(url)
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if (
        parsed.scheme not in allowed_schemes
        or not _host_allowed(host)
        or parsed.port is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("invalid manifest URL")
    canonical = urlunsplit((parsed.scheme, host, parsed.path or "/", "", ""))
    if canonical != url:
        raise ValueError("manifest URL is not canonical")
    return canonical


def _url_date(url: str) -> date:
    for pattern in (
        _OLD_URL_DATE,
        _CURRENT_URL_DATE,
        _PEOPLE_CN_URL_DATE,
        _CCTV_URL_DATE,
    ):
        match = pattern.search(url)
        if match is not None:
            try:
                return date(*(int(part) for part in match.groups()))
            except ValueError:
                break
    raise ValueError("manifest URL has no valid publication date")
