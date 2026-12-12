import hashlib
import json
import logging
import os
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import policy_analysis.main as main_module
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from policy_analysis.auth.models import User
from policy_analysis.auth.service import AuthService, UserSyncService
from policy_analysis.core.database import build_engine, session_factory
from policy_analysis.core.settings import AppSettings
from policy_analysis.main import create_app
from policy_analysis.policies.models import Policy
from policy_analysis.policies.schemas import PolicyWrite
from policy_analysis.policies.service import PolicyService
from policy_analysis.sources.bootstrap import (
    _DEFAULT_ALLOWED_DOMAINS,
    CEWC_ARCHIVE_SPEC,
    CEWC_NPC_ARCHIVE_SPEC,
    CEWC_SPEC,
    CSRC_PARTY_COMMITTEE_SPEC,
    FINANCE_COUNCIL_SPEC,
    PLENUM_OFFICIAL_ARCHIVE_SPEC,
    PLENUM_PEOPLE_SPEC,
    STATE_COUNCIL_EXECUTIVE_SPEC,
    bootstrap_default_catalog,
    load_seed_manifest,
)
from policy_analysis.sources.models import CollectionRule, PolicyCategory, SeedUrl, Source
from policy_analysis.tasks.models import CrawlTask, CrawlTaskItem
from sqlalchemy import func, select

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def test_create_app_returns_fastapi() -> None:
    app = create_app()
    assert isinstance(app, FastAPI)
    assert app.title == "政策分析系统"


def test_create_app_explicit_empty_environment_and_default_frontend_use_injected_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POLICY_ANALYSIS_SERVER__PORT", "39999")
    config_path = tmp_path / "config" / "app.json"
    config_path.parent.mkdir()
    config_path.write_text("{}", encoding="utf-8")
    password_file = tmp_path / "src" / "data" / "password.txt"
    password_file.parent.mkdir(parents=True)
    password_file.write_text("", encoding="utf-8")
    password_file.chmod(0o600)
    frontend_dist = tmp_path / "src" / "app" / "frontend" / "dist"
    frontend_dist.mkdir(parents=True)
    (frontend_dist / "index.html").write_text("<html>injected root</html>", encoding="utf-8")

    app = create_app(
        project_root=tmp_path,
        config_path=Path("config/app.json"),
        environment={},
    )

    assert app.state.project_root == tmp_path.resolve()
    assert app.state.settings_config_path == config_path.resolve()
    assert app.state.frontend_dist == frontend_dist.resolve()
    assert app.state.version_environment == {}
    with _test_client(app) as client:
        assert app.state.settings.server.port == 30080
        assert app.state.settings_environment == {}
        response = client.get("/login")
        assert response.status_code == 200
        assert response.text == "<html>injected root</html>"


@pytest.mark.parametrize("path_argument", ["config_path", "frontend_dist"])
def test_create_app_rejects_relative_factory_paths_that_escape_injected_root(
    tmp_path: Path,
    path_argument: str,
) -> None:
    with pytest.raises(ValueError, match="相对路径必须位于 project_root"):
        create_app(
            project_root=tmp_path,
            environment={},
            **{path_argument: Path("../outside")},
        )


class DisposableEngine:
    def __init__(self) -> None:
        self.dispose_calls = 0

    def dispose(self) -> None:
        self.dispose_calls += 1


def test_default_engine_is_disposed_when_startup_construction_fails(monkeypatch) -> None:
    engine = DisposableEngine()
    monkeypatch.setattr(
        main_module,
        "load_settings",
        lambda *args: SimpleNamespace(database=SimpleNamespace(path="ignored.sqlite3")),
    )
    monkeypatch.setattr(main_module, "build_engine", lambda path: engine)
    monkeypatch.setattr(
        main_module,
        "session_factory",
        lambda built_engine: (_ for _ in ()).throw(RuntimeError("session factory failed")),
    )

    with pytest.raises(RuntimeError, match="session factory failed"):
        main_module._build_default_auth_service()

    assert engine.dispose_calls == 1


def test_default_service_is_rebuilt_and_disposed_for_each_lifespan(monkeypatch) -> None:
    services = [object(), object()]
    engines = [DisposableEngine(), DisposableEngine()]
    build_calls = 0

    def build_default_service(_settings=None):
        nonlocal build_calls
        result = (services[build_calls], engines[build_calls])
        build_calls += 1
        return result

    monkeypatch.setattr(main_module, "_build_default_auth_service", build_default_service)
    monkeypatch.setattr(main_module, "_upgrade_database", lambda _database_path: None)
    app = create_app()

    with _test_client(app):
        assert app.state.auth_service is services[0]
    assert app.state.auth_service is None

    with _test_client(app):
        assert app.state.auth_service is services[1]
    assert app.state.auth_service is None
    assert build_calls == 2
    assert [engine.dispose_calls for engine in engines] == [1, 1]


def test_injected_service_remains_caller_owned_across_lifespans(monkeypatch) -> None:
    injected_service = object()
    monkeypatch.setattr(
        main_module,
        "_build_default_auth_service",
        lambda _settings=None: (_ for _ in ()).throw(AssertionError("不得构建默认服务")),
    )
    app = create_app(auth_service=injected_service)  # type: ignore[arg-type]

    with _test_client(app):
        assert app.state.auth_service is injected_service
    assert app.state.auth_service is injected_service

    with _test_client(app):
        assert app.state.auth_service is injected_service
    assert app.state.auth_service is injected_service


def test_default_service_builder_constructs_complete_runtime_with_temporary_paths(
    tmp_path: Path,
    monkeypatch,
) -> None:
    settings = AppSettings.model_validate(
        {
            "database": {"path": tmp_path / "app.sqlite3"},
            "auth": {"password_file": tmp_path / "password.txt"},
        }
    )
    monkeypatch.setattr(main_module, "load_settings", lambda *_args: settings)

    service, engine = main_module._build_default_auth_service()

    try:
        assert isinstance(service, AuthService)
        assert service.sessions.kw["bind"] is engine
        assert service.user_sync._password_file == tmp_path / "password.txt"
    finally:
        engine.dispose()


def test_default_first_startup_migrates_to_head_and_supports_long_chinese_search(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path, database_path = _write_default_runtime_files(tmp_path)
    unrelated_database = tmp_path / "must-not-use.sqlite3"
    monkeypatch.setenv("POLICY_ANALYSIS_DATABASE__PATH", str(unrelated_database))
    unrelated_working_directory = tmp_path / "unrelated-working-directory"
    unrelated_working_directory.mkdir()
    monkeypatch.chdir(unrelated_working_directory)
    app = create_app(
        project_root=tmp_path,
        config_path=config_path.relative_to(tmp_path),
        environment={},
    )

    with _test_client(app) as client:
        policy_id = _insert_searchable_policy(app.state.database_sessions)
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "admin123"},
        )
        assert login.status_code == 200
        response = client.get("/api/v1/policies", params={"keyword": "中共中央政治局"})
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["items"]] == [policy_id]
        with app.state.database_sessions() as database:
            assert database.execute(select_version()).scalar_one() == "0014"

    assert database_path.is_file()
    assert not unrelated_database.exists()
    assert os.environ["POLICY_ANALYSIS_DATABASE__PATH"] == str(unrelated_database)


def test_default_startup_bootstraps_all_default_scenarios(
    tmp_path: Path,
) -> None:
    config_path, _database_path = _write_default_runtime_files(tmp_path)
    app = create_app(
        project_root=tmp_path,
        config_path=config_path.relative_to(tmp_path),
        environment={},
    )

    with _test_client(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "admin123"},
        )
        assert login.status_code == 200
        response = client.get("/api/v1/collection-rules")
        assert response.status_code == 200
        assert sorted(item["name"] for item in response.json()) == [
            "中国共产党中央委员会公报",
            "中国共产党中央委员会公报（官方档案）",
            "中国证监会党委会会议",
            "中央政治局会议",
            "中央政治局会议（人民网存档）",
            "中央经济工作会议",
            "中央经济工作会议（人大网历史存档）",
            "中央经济工作会议（历年通稿存档）",
            "中央财经委员会会议",
            "国务院常务会议",
        ]

        with app.state.database_sessions() as database:
            politburo_category = database.scalar(
                select(PolicyCategory).where(PolicyCategory.code == "politburo_meeting")
            )
            finance_category = database.scalar(
                select(PolicyCategory).where(PolicyCategory.code == "finance_council_meeting")
            )
            state_council_category = database.scalar(
                select(PolicyCategory).where(PolicyCategory.code == "state_council_executive_meeting")
            )
            csrc_category = database.scalar(
                select(PolicyCategory).where(PolicyCategory.code == "csrc_party_committee_meeting")
            )
            plenum_category = database.scalar(
                select(PolicyCategory).where(PolicyCategory.code == "central_committee_plenum")
            )
            source = database.scalar(select(Source).where(Source.code == "xinhua"))
            csrc_source = database.scalar(select(Source).where(Source.code == "csrc"))
            politburo_rule = database.scalar(
                select(CollectionRule).where(CollectionRule.name == "中央政治局会议")
            )
            finance_rule = database.scalar(
                select(CollectionRule).where(CollectionRule.name == "中央财经委员会会议")
            )
            state_council_rule = database.scalar(
                select(CollectionRule).where(CollectionRule.name == "国务院常务会议")
            )
            csrc_rule = database.scalar(
                select(CollectionRule).where(CollectionRule.name == "中国证监会党委会会议")
            )
            plenum_people_rule = database.scalar(
                select(CollectionRule).where(CollectionRule.name == "中国共产党中央委员会公报")
            )
            plenum_archive_rule = database.scalar(
                select(CollectionRule).where(CollectionRule.name == "中国共产党中央委员会公报（官方档案）")
            )
            cewc_category = database.scalar(
                select(PolicyCategory).where(PolicyCategory.code == "central_economic_work_conference")
            )
            cewc_rule = database.scalar(
                select(CollectionRule).where(CollectionRule.name == "中央经济工作会议")
            )
            cewc_archive_rule = database.scalar(
                select(CollectionRule).where(CollectionRule.name == "中央经济工作会议（历年通稿存档）")
            )
            cewc_archive_source = database.scalar(select(Source).where(Source.code == "cewc_archive_12371"))
            cewc_npc_rule = database.scalar(
                select(CollectionRule).where(CollectionRule.name == "中央经济工作会议（人大网历史存档）")
            )
            cewc_npc_source = database.scalar(select(Source).where(Source.code == "cewc_archive_npc"))
            plenum_source = database.scalar(select(Source).where(Source.code == "people"))
            archive_source = database.scalar(select(Source).where(Source.code == "official_plenum_archive"))
            assert cewc_category is not None
            assert politburo_category is not None
            assert finance_category is not None
            assert state_council_category is not None
            assert csrc_category is not None
            assert plenum_category is not None
            assert source is not None
            assert source.name == "新华网"
            assert csrc_source is not None
            assert csrc_source.name == "中国证监会"
            assert csrc_source.adapter_type == "csrc"
            assert set(json.loads(csrc_source.allowed_domains_json)) == {
                "csrc.gov.cn",
                "www.csrc.gov.cn",
            }
            assert politburo_rule is not None
            assert politburo_rule.history_years == 20
            assert json.loads(politburo_rule.include_keywords_json) == [
                "中央政治局召开会议",
                "中央政治局会议",
                "中央政治局召开专门会议",
                "主持政治局会议",
            ]
            assert finance_rule is not None
            assert finance_rule.history_years == 9
            assert json.loads(finance_rule.include_keywords_json) == ["中央财经委员会"]
            assert state_council_rule is not None
            assert state_council_rule.history_years == 5
            assert json.loads(state_council_rule.include_keywords_json) == ["国务院常务会议"]
            assert json.loads(state_council_rule.discovery_config_json) == {
                "rss_urls": [],
                "channel_urls": [
                    "https://www.news.cn/politics/leaders/liqiang/hyhd.htm",
                    "https://www.news.cn/politics/leaders/index.htm",
                ],
            }
            assert csrc_rule is not None
            assert csrc_rule.history_years == 10
            assert csrc_rule.source_id == csrc_source.id
            assert csrc_rule.trigger_mode == "schedule"
            assert csrc_rule.cron_expression == "30 10 * * *"
            assert csrc_rule.schedule_enabled is True
            assert json.loads(csrc_rule.include_keywords_json) == [
                "中国证监会党委",
                "证监会党委",
                "中国证监会传达",
                "证监会传达",
                "中国证监会召开党委",
                "证监会召开党委",
            ]
            assert json.loads(csrc_rule.discovery_config_json)["channel_fetch_mode"] == "http"
            assert plenum_people_rule is not None
            assert plenum_archive_rule is not None
            assert plenum_people_rule.category_id == plenum_category.id
            assert plenum_archive_rule.category_id == plenum_category.id
            assert plenum_source is not None
            assert plenum_source.adapter_type == "xinhua"
            assert archive_source is not None
            assert archive_source.adapter_type == "xinhua"
            assert plenum_people_rule.trigger_mode == "manual"
            assert plenum_archive_rule.trigger_mode == "manual"
            assert json.loads(plenum_people_rule.discovery_config_json) == {
                "rss_urls": [],
                "channel_urls": [],
                "seed_only": True,
            }
            assert json.loads(plenum_people_rule.include_keywords_json) == ["全体会议公报"]
            assert database.scalar(
                select(func.count()).select_from(SeedUrl).where(SeedUrl.rule_id == politburo_rule.id)
            ) == len(load_seed_manifest())
            assert (
                database.scalar(
                    select(func.count()).select_from(SeedUrl).where(SeedUrl.rule_id == finance_rule.id)
                )
                > 0
            )
            assert database.scalar(
                select(func.count()).select_from(SeedUrl).where(SeedUrl.rule_id == state_council_rule.id)
            ) == len(load_seed_manifest(spec=STATE_COUNCIL_EXECUTIVE_SPEC))
            assert database.scalar(
                select(func.count()).select_from(SeedUrl).where(SeedUrl.rule_id == csrc_rule.id)
            ) == len(load_seed_manifest(spec=CSRC_PARTY_COMMITTEE_SPEC))
            assert database.scalar(
                select(func.count()).select_from(SeedUrl).where(SeedUrl.rule_id == plenum_people_rule.id)
            ) == len(load_seed_manifest(spec=PLENUM_PEOPLE_SPEC))
            assert database.scalar(
                select(func.count()).select_from(SeedUrl).where(SeedUrl.rule_id == plenum_archive_rule.id)
            ) == len(load_seed_manifest(spec=PLENUM_OFFICIAL_ARCHIVE_SPEC))
            assert cewc_rule is not None
            assert cewc_archive_rule is not None
            assert cewc_archive_source is not None
            assert cewc_rule.history_years == 20
            assert cewc_archive_rule.history_years == 20
            assert cewc_archive_rule.trigger_mode == "manual"
            assert cewc_archive_source.name == "共产党员网"
            assert cewc_archive_rule.category_id == cewc_category.id
            assert database.scalar(
                select(func.count()).select_from(SeedUrl).where(SeedUrl.rule_id == cewc_rule.id)
            ) == len(load_seed_manifest(spec=CEWC_SPEC))
            assert database.scalar(
                select(func.count()).select_from(SeedUrl).where(SeedUrl.rule_id == cewc_archive_rule.id)
            ) == len(load_seed_manifest(spec=CEWC_ARCHIVE_SPEC))
            assert cewc_npc_rule is not None
            assert cewc_npc_source is not None
            assert cewc_npc_rule.category_id == cewc_category.id
            assert cewc_npc_rule.history_years == 25
            assert cewc_npc_rule.trigger_mode == "manual"
            assert cewc_npc_source.name == "中国人大网"
            assert database.scalar(
                select(func.count()).select_from(SeedUrl).where(SeedUrl.rule_id == cewc_npc_rule.id)
            ) == len(load_seed_manifest(spec=CEWC_NPC_ARCHIVE_SPEC))

    with _test_client(app), app.state.database_sessions() as database:
        assert database.scalar(select(func.count()).select_from(CollectionRule)) == 10


def test_csrc_manifest_contains_target_article_and_ten_year_history() -> None:
    entries = load_seed_manifest(spec=CSRC_PARTY_COMMITTEE_SPEC)

    target = next(
        entry
        for entry in entries
        if entry.url == "https://www.csrc.gov.cn/csrc/c100028/c7673674/content.shtml"
    )
    assert target.expected_title == "中国证监会传达学习贯彻国务院常务会议精神"
    assert target.expected_published_date == date(2026, 11, 27)
    assert len(entries) >= 30
    assert min(entry.expected_published_date for entry in entries) >= date(2016, 11, 28)


def test_bootstrap_merges_default_domains_into_existing_source(
    database_sessions,
) -> None:
    with database_sessions.begin() as database:
        database.add(
            Source(
                code="xinhua",
                name="新华网",
                organization="新华社",
                base_url="https://news.cn/",
                adapter_type="xinhua",
                allowed_domains_json='["news.cn", "custom.example"]',
                is_active=True,
            )
        )

    results = bootstrap_default_catalog(database_sessions)

    assert set(results) == {
        "politburo",
        "politburo_people",
        "finance_council",
        "state_council_executive",
        "csrc_party_committee",
        "central_plenum_people",
        "central_plenum_official_archive",
        "cewc",
        "cewc_official_archive",
        "cewc_npc_archive",
    }
    with database_sessions() as database:
        source = database.scalar(select(Source).where(Source.code == "xinhua"))
        assert source is not None
        stored_domains = set(json.loads(source.allowed_domains_json))
        assert stored_domains >= set(_DEFAULT_ALLOWED_DOMAINS)
        assert "custom.example" in stored_domains
        finance_rule = database.scalar(
            select(CollectionRule).where(CollectionRule.name == "中央财经委员会会议")
        )
        assert finance_rule is not None
        seed_count = database.scalar(
            select(func.count()).select_from(SeedUrl).where(SeedUrl.rule_id == finance_rule.id)
        )
        assert seed_count == len(load_seed_manifest(spec=FINANCE_COUNCIL_SPEC))


def test_bootstrap_widens_cewc_exclusions_on_a_rule_that_predates_them(database_sessions) -> None:
    """A CEWC rule created by hand carries only ``视频`` and must gain the rest.

    Without this the next scan re-fetches 侧记/图集 pages that the collector
    refuses anyway, and the operator never sees why the list has four rows.
    """

    bootstrap_default_catalog(database_sessions)
    with database_sessions.begin() as database:
        rule = database.scalar(select(CollectionRule).where(CollectionRule.name == CEWC_SPEC.rule_name))
        assert rule is not None
        rule.exclude_keywords_json = json.dumps(["视频", "管理员补充"])

    bootstrap_default_catalog(database_sessions)

    with database_sessions() as database:
        rule = database.scalar(select(CollectionRule).where(CollectionRule.name == CEWC_SPEC.rule_name))
        assert rule is not None
        stored = json.loads(rule.exclude_keywords_json)
        assert set(CEWC_SPEC.exclude_keywords) <= set(stored)
        assert "管理员补充" in stored
        assert "与会同志" in stored


def test_bootstrap_creates_cewc_rules_with_the_packaged_exclusions(database_sessions) -> None:
    bootstrap_default_catalog(database_sessions)

    with database_sessions() as database:
        for spec in (CEWC_SPEC, CEWC_ARCHIVE_SPEC, CEWC_NPC_ARCHIVE_SPEC):
            rule = database.scalar(select(CollectionRule).where(CollectionRule.name == spec.rule_name))
            assert rule is not None
            assert set(json.loads(rule.exclude_keywords_json)) == set(spec.exclude_keywords)
        politburo = database.scalar(select(CollectionRule).where(CollectionRule.name == "中央政治局会议"))
        assert politburo is not None
        assert json.loads(politburo.exclude_keywords_json) == ["视频"]


def test_bootstrap_reuses_site_created_plenum_category_and_normalizes_code(database_sessions) -> None:
    with database_sessions.begin() as database:
        source = Source(
            code="legacy-plenum",
            name="遗留来源",
            organization="遗留机构",
            base_url="https://example.test/",
            adapter_type="xinhua",
            allowed_domains_json='["example.test"]',
            is_active=True,
        )
        category = PolicyCategory(
            code="custom_deadbeef",
            name="中国共产党中央委员会公报",
            is_active=True,
        )
        database.add_all([source, category])
        database.flush()
        content = "已入库的全会公报正文"
        database.add(
            Policy(
                source_id=source.id,
                category_id=category.id,
                title="中国共产党第二十届中央委员会第五次全体会议公报",
                canonical_url="https://example.test/plenum.html",
                publisher="新华社",
                occurred_on=date(2026, 10, 29),
                published_at=datetime(2026, 10, 29, 8, tzinfo=UTC),
                content_text=content,
                content_hash=hashlib.sha256(content.encode()).hexdigest(),
                webfetch_artifact_id="artifact-legacy",
                first_crawled_at=datetime(2026, 10, 30, tzinfo=UTC),
                last_crawled_at=datetime(2026, 10, 30, tzinfo=UTC),
            )
        )
        legacy_category_id = category.id

    results = bootstrap_default_catalog(database_sessions)

    assert results["central_plenum_people"].inserted == len(load_seed_manifest(spec=PLENUM_PEOPLE_SPEC))
    with database_sessions() as database:
        categories = list(
            database.scalars(select(PolicyCategory).where(PolicyCategory.name == "中国共产党中央委员会公报"))
        )
        assert len(categories) == 1
        assert categories[0].id == legacy_category_id
        assert categories[0].code == "central_committee_plenum"
        policy = database.scalar(
            select(Policy).where(Policy.canonical_url == "https://example.test/plenum.html")
        )
        assert policy is not None
        assert policy.category_id == legacy_category_id


def test_runtime_migration_serializes_concurrent_upgrades_of_same_database(tmp_path: Path) -> None:
    database_path = tmp_path / "concurrent.sqlite3"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(main_module._upgrade_database, [database_path, database_path]))

    assert results == [None, None]
    engine = build_engine(database_path)
    try:
        with engine.connect() as connection:
            assert connection.execute(select_version()).scalar_one() == "0014"
    finally:
        engine.dispose()


def test_runtime_migration_preserves_existing_logger_configuration(tmp_path: Path) -> None:
    database_path = tmp_path / "logging.sqlite3"
    logger = logging.getLogger("policy_analysis.audit.runtime_migration_test")
    original_state = (logger.disabled, logger.level, logger.propagate, list(logger.handlers))
    sentinel_handler = logging.NullHandler()
    logger.disabled = False
    logger.setLevel(logging.ERROR)
    logger.propagate = False
    logger.handlers = [sentinel_handler]
    try:
        main_module._upgrade_database(database_path)

        assert logger.disabled is False
        assert logger.level == logging.ERROR
        assert logger.propagate is False
        assert logger.handlers == [sentinel_handler]
    finally:
        logger.disabled, logger.level, logger.propagate, handlers = original_state
        logger.handlers = handlers


def test_default_startup_upgrades_existing_0002_and_rebuilds_policy_fts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path, database_path = _write_default_runtime_files(tmp_path)
    monkeypatch.setenv("POLICY_ANALYSIS_DATABASE__PATH", str(database_path))
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    command.upgrade(config, "0002")
    monkeypatch.delenv("POLICY_ANALYSIS_DATABASE__PATH")
    engine = build_engine(database_path)
    sessions = session_factory(engine)
    try:
        policy_id = _insert_existing_policy_without_fts(sessions)
    finally:
        engine.dispose()

    app = create_app(
        project_root=tmp_path,
        config_path=config_path.relative_to(tmp_path),
        environment={},
    )
    with _test_client(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "admin123"},
        )
        assert login.status_code == 200
        response = client.get("/api/v1/policies", params={"keyword": "存量政策检索"})
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["items"]] == [policy_id]
        with app.state.database_sessions() as database:
            assert database.execute(select_version()).scalar_one() == "0014"


def test_default_startup_stops_on_sanitized_migration_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path, _database_path = _write_default_runtime_files(tmp_path)

    def fail_upgrade(*_args, **_kwargs) -> None:
        raise RuntimeError("migration-secret-and-private-path")

    monkeypatch.setattr(command, "upgrade", fail_upgrade)
    monkeypatch.setattr(
        main_module,
        "_build_default_auth_service",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("runtime-must-not-continue-after-migration-failure")
        ),
    )
    app = create_app(
        project_root=tmp_path,
        config_path=config_path.relative_to(tmp_path),
        environment={},
    )

    with pytest.raises(RuntimeError) as raised, _test_client(app):
        pass

    assert str(raised.value) == "数据库迁移失败，应用无法启动。"
    assert "migration-secret" not in str(raised.value)
    assert "runtime-must-not-continue" not in str(raised.value)


def test_injected_auth_service_does_not_migrate_caller_owned_database(
    auth_app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        command,
        "upgrade",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("injected database must not be migrated")
        ),
    )

    with _test_client(auth_app) as client:
        assert client.get("/health/live").status_code == 200


def test_default_lifespan_synchronizes_password_file_before_serving(
    password_file: Path,
    database_sessions,
    password_hasher,
    mutable_clock,
    monkeypatch,
) -> None:
    password_file.write_text("startup-admin:startup-password:admin\n", encoding="utf-8")
    service = AuthService(
        sessions=database_sessions,
        user_sync=UserSyncService(password_file, database_sessions, password_hasher),
        password_hasher=password_hasher,
        session_hours=12,
        secure_cookie=False,
        login_attempts=3,
        login_window_seconds=60,
        login_max_active_keys=100,
        now=mutable_clock.now,
        monotonic=mutable_clock.monotonic,
    )
    engine = DisposableEngine()
    monkeypatch.setattr(main_module, "_build_default_auth_service", lambda _settings=None: (service, engine))
    monkeypatch.setattr(main_module, "_upgrade_database", lambda _database_path: None)
    monkeypatch.setattr(main_module, "load_settings", lambda *_args: AppSettings())
    app = create_app()

    with _test_client(app), database_sessions() as database:
        assert database.scalar(select(User).where(User.username == "startup-admin")) is not None

    assert engine.dispose_calls == 1


@pytest.mark.parametrize("failure_stage", ["administration", "settings"])
def test_default_lifespan_cleans_half_initialized_runtime_on_setup_failure(
    password_file: Path,
    database_sessions,
    password_hasher,
    mutable_clock,
    monkeypatch,
    failure_stage: str,
) -> None:
    password_file.write_text("admin:admin123:admin\n", encoding="utf-8")
    service = AuthService(
        sessions=database_sessions,
        user_sync=UserSyncService(password_file, database_sessions, password_hasher),
        password_hasher=password_hasher,
        session_hours=12,
        secure_cookie=False,
        login_attempts=3,
        login_window_seconds=60,
        login_max_active_keys=100,
        now=mutable_clock.now,
        monotonic=mutable_clock.monotonic,
    )
    engine = DisposableEngine()
    monkeypatch.setattr(main_module, "_build_default_auth_service", lambda _settings=None: (service, engine))
    monkeypatch.setattr(main_module, "_upgrade_database", lambda _database_path: None)
    if failure_stage == "administration":
        monkeypatch.setattr(
            main_module,
            "_administration_service_for",
            lambda _service: (_ for _ in ()).throw(RuntimeError("administration setup failed")),
        )
    else:
        monkeypatch.setattr(
            main_module,
            "load_settings_snapshot",
            lambda *_args: (_ for _ in ()).throw(RuntimeError("settings setup failed")),
        )
    app = create_app()

    with pytest.raises(RuntimeError, match="setup failed"), _test_client(app):
        pass

    expected_dispose_calls = 0 if failure_stage == "settings" else 1
    assert engine.dispose_calls == expected_dispose_calls
    assert app.state.auth_service is None
    assert app.state.user_administration_service is None
    assert app.state.database_sessions is None


def _test_client(app: FastAPI) -> TestClient:
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="Using `httpx` with `starlette.testclient` is deprecated",
            category=DeprecationWarning,
        )
        return TestClient(app)


def _write_default_runtime_files(project_root: Path) -> tuple[Path, Path]:
    runtime = project_root / "runtime"
    runtime.mkdir()
    password_file = runtime / "password.txt"
    password_file.write_text("admin:admin123:admin\n", encoding="utf-8")
    os.chmod(password_file, 0o600)
    config_path = project_root / "config" / "app.json"
    config_path.parent.mkdir()
    config_path.write_text(
        json.dumps(
            {
                "database": {"path": "runtime/app.sqlite3"},
                "auth": {"password_file": "runtime/password.txt"},
            }
        ),
        encoding="utf-8",
    )
    return config_path, runtime / "app.sqlite3"


def _insert_searchable_policy(sessions) -> int:
    source_id, category_id, item_id = _insert_catalog_and_task_item(sessions)
    content = "会议研究中共中央政治局工作安排。"
    result = PolicyService(sessions).upsert(
        PolicyWrite(
            source_id=source_id,
            category_id=category_id,
            title="中共中央政治局召开会议",
            canonical_url="https://www.news.cn/politics/startup.html",
            publisher="新华社",
            published_at=datetime(2026, 7, 30, tzinfo=UTC),
            content_text=content,
            content_hash=hashlib.sha256(content.encode()).hexdigest(),
            webfetch_artifact_id="startup-artifact",
            crawled_at=datetime(2026, 7, 31, tzinfo=UTC),
        ),
        task_item_id=item_id,
    )
    return result.policy_id


def _insert_catalog_and_task_item(sessions) -> tuple[int, int, int]:
    with sessions.begin() as database:
        source = Source(
            code="startup-xinhua",
            name="新华网",
            organization="新华社",
            base_url="https://www.news.cn/",
            adapter_type="xinhua",
            allowed_domains_json='["news.cn"]',
            is_active=True,
        )
        category = PolicyCategory(code="startup-meeting", name="会议", is_active=True)
        database.add_all([source, category])
        database.flush()
        rule = CollectionRule(
            source_id=source.id,
            category_id=category.id,
            name="启动测试规则",
            include_keywords_json='["中共中央政治局"]',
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
            candidate_url="https://www.news.cn/politics/startup.html",
            status="stored",
        )
        database.add(item)
        database.flush()
        return source.id, category.id, item.id


def _insert_existing_policy_without_fts(sessions) -> int:
    with sessions.begin() as database:
        source = Source(
            code="existing-xinhua",
            name="新华网",
            organization="新华社",
            base_url="https://www.news.cn/",
            adapter_type="xinhua",
            allowed_domains_json='["news.cn"]',
            is_active=True,
        )
        database.add(source)
        database.flush()
        content = "存量政策检索需要迁移后重建索引。"
        # The database is intentionally at revision 0002 here; raw SQL keeps the
        # fixture compatible with that legacy schema while the ORM model tracks
        # the current (0011) columns.
        from sqlalchemy import text

        category_id = int(
            database.execute(
                text(
                    """
                    INSERT INTO policy_categories (code, name, description, is_active)
                    VALUES (:code, :name, NULL, 1)
                    RETURNING id
                    """
                ),
                {"code": "existing-meeting", "name": "会议"},
            ).scalar_one()
        )
        database.execute(
            text(
                """
                INSERT INTO policies (
                    source_id, category_id, title, canonical_url, publisher,
                    published_at, content_text, content_hash, webfetch_artifact_id,
                    first_crawled_at, last_crawled_at, created_at, updated_at
                ) VALUES (
                    :source_id, :category_id, :title, :canonical_url, :publisher,
                    :published_at, :content_text, :content_hash, :webfetch_artifact_id,
                    :first_crawled_at, :last_crawled_at, :created_at, :updated_at
                )
                """
            ),
            {
                "source_id": source.id,
                "category_id": category_id,
                "title": "存量政策检索验证",
                "canonical_url": "https://www.news.cn/politics/existing.html",
                "publisher": "新华社",
                "published_at": "2026-07-30T00:00:00+00:00",
                "content_text": content,
                "content_hash": hashlib.sha256(content.encode()).hexdigest(),
                "webfetch_artifact_id": "existing-artifact",
                "first_crawled_at": "2026-07-31T00:00:00+00:00",
                "last_crawled_at": "2026-07-31T00:00:00+00:00",
                "created_at": "2026-07-30T00:00:00+00:00",
                "updated_at": "2026-07-30T00:00:00+00:00",
            },
        )
        return int(
            database.execute(text("SELECT id FROM policies WHERE title = '存量政策检索验证'")).scalar_one()
        )


def select_version():
    from sqlalchemy import text

    return text("SELECT version_num FROM alembic_version")
