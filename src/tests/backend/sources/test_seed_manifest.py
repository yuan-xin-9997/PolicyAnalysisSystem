from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from datetime import date
from importlib import resources
from pathlib import Path
from urllib.parse import urlsplit

import policy_analysis.sources.bootstrap as seed_bootstrap
import pytest
from policy_analysis.collectors.xinhua import XinhuaCollector
from policy_analysis.sources.bootstrap import (
    SeedManifestError,
    import_seed_manifest,
    load_seed_manifest,
)
from policy_analysis.sources.models import CollectionRule, PolicyCategory, SeedUrl, Source
from policy_analysis.sources.schemas import CollectionRuleCreate
from policy_analysis.sources.service import SourceService
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

RESOURCE_PACKAGE = "policy_analysis.collectors.resources"
RESOURCE_NAME = "xinhua_politburo_seed_urls.json"
PROJECT_ROOT = Path(__file__).resolve().parents[4]
VALIDATOR_SCRIPT = PROJECT_ROOT / "scripts/validate_seed_manifest.py"
TITLE = "中共中央政治局召开会议 中共中央总书记习近平主持会议"
EXCLUDED_URLS = {
    "https://www.news.cn/politics/leaders/2022-08/30/c_1128962332.htm",
    "https://www.news.cn/2023-11/27/c_1129995281.htm",
    "https://www.news.cn/20260130/e9daba7d39a040b2b52eb85cc1bf894a/c.html",
    "https://www.news.cn/politics/leaders/20260630/01c452e568204589b4dd87d05856692e/c.html",
    "https://www.news.cn/politics/20260730/a462ad8bb56b4e5888727a11b2411999/c.html",
}


def manifest_entry(**overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "url": "https://www.news.cn/20240131/00000000000000000000000000000000/c.html",
        "expected_title": TITLE,
        "expected_published_date": "2024-01-31",
        "is_verified": True,
    }
    entry.update(overrides)
    return entry


def write_manifest(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


def test_default_seed_manifest_has_verified_five_year_inventory() -> None:
    entries = load_seed_manifest()

    assert isinstance(entries, tuple)
    assert len(entries) == 52
    assert Counter(entry.expected_published_date.year for entry in entries) == {
        2021: 4,
        2022: 9,
        2023: 10,
        2024: 11,
        2025: 11,
        2026: 7,
    }
    assert entries[0].expected_published_date.isoformat() == "2021-08-31"
    assert entries[-1].expected_published_date.isoformat() == "2026-08-28"
    assert (
        sum(
            entry.expected_published_date.year == 2025 and entry.expected_published_date.month == 12
            for entry in entries
        )
        == 2
    )
    assert all(entry.is_verified for entry in entries)


def test_politburo_people_manifest_covers_every_meeting_since_2012() -> None:
    from policy_analysis.sources.bootstrap import POLITBURO_PEOPLE_SPEC, load_seed_manifest

    entries = load_seed_manifest(spec=POLITBURO_PEOPLE_SPEC)

    assert len(entries) == 98
    assert Counter(entry.expected_published_date.year for entry in entries) == {
        2012: 1,
        2013: 10,
        2014: 10,
        2015: 13,
        2016: 12,
        2017: 13,
        2018: 13,
        2019: 11,
        2020: 11,
        2021: 4,
    }
    assert entries[0].expected_published_date.isoformat() == "2012-11-17"
    assert entries[-1].expected_published_date.isoformat() == "2021-06-01"
    assert all(entry.is_verified for entry in entries)
    assert all("政治局" in entry.expected_title for entry in entries)
    assert all("people.com.cn" in entry.url for entry in entries)


def test_default_manifest_is_packaged_and_fulfils_every_semantic_constraint(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)

    resource = resources.files(RESOURCE_PACKAGE).joinpath(RESOURCE_NAME)
    assert resource.is_file()
    assert resource.read_bytes().endswith(b"\n")

    entries = load_seed_manifest()
    urls = [entry.url for entry in entries]
    keys = [(entry.expected_published_date, entry.url) for entry in entries]
    collector = XinhuaCollector(
        allowed_domains={
            "news.cn",
            "www.news.cn",
            "xinhuanet.com",
            "www.xinhuanet.com",
            "people.com.cn",
            "cpc.people.com.cn",
        },
        include_keywords=(
            "中央政治局召开会议",
            "中央政治局会议",
            "中央政治局召开专门会议",
        ),
        exclude_keywords=(),
        minimum_content_chars=1,
    )

    assert urls == list(dict.fromkeys(urls))
    assert keys == sorted(keys)
    assert not EXCLUDED_URLS.intersection(urls)
    assert all(entry.expected_title.startswith("中共中央政治局召开会议") for entry in entries)
    assert all(not entry.expected_title.endswith("-新华网") for entry in entries)
    assert all(urlsplit(url).hostname in collector.allowed_domains for url in urls)
    assert all(collector.canonicalize(url) == url for url in urls)


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({}, id="root-object"),
        pytest.param([], id="empty-root"),
        pytest.param([{"url": "https://www.news.cn/20240131/item/c.html"}], id="missing-fields"),
        pytest.param([manifest_entry(extra="forbidden")], id="extra-field"),
        pytest.param([manifest_entry(expected_published_date=20240131)], id="date-wrong-type"),
        pytest.param([manifest_entry(is_verified=1)], id="boolean-wrong-type"),
        pytest.param([manifest_entry(is_verified=False)], id="unverified"),
        pytest.param(
            [manifest_entry(url="https://news.cn.evil.example/20240131/item/c.html")],
            id="nonofficial-subdomain",
        ),
        pytest.param(
            [manifest_entry(url="http://www.news.cn/20240131/item/c.html")],
            id="http",
        ),
        pytest.param(
            [manifest_entry(url="https://www.news.cn/20240131/item/c.html?token=secret")],
            id="query",
        ),
        pytest.param(
            [manifest_entry(url="https://www.news.cn/20240131/item/c.html#section")],
            id="fragment",
        ),
        pytest.param(
            [manifest_entry(url="https://www.news.cn:443/20240131/item/c.html")],
            id="explicit-default-port",
        ),
        pytest.param(
            [manifest_entry(url=" https://www.news.cn/20240131/item/c.html")],
            id="url-leading-whitespace",
        ),
        pytest.param([manifest_entry(expected_title="关于召开某专题会议的通知")], id="title"),
        pytest.param([manifest_entry(expected_title=f"{TITLE} ")], id="title-trailing-whitespace"),
        pytest.param([manifest_entry(expected_published_date="2021-07-31")], id="date-range"),
        pytest.param([manifest_entry(expected_published_date="2024-02-01")], id="date-mismatch"),
        pytest.param(
            [
                manifest_entry(
                    url="https://www.news.cn/20240229/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/c.html",
                    expected_published_date="2024-02-29",
                ),
                manifest_entry(),
            ],
            id="unsorted",
        ),
        pytest.param([manifest_entry(), manifest_entry()], id="duplicate"),
    ],
)
def test_invalid_manifests_are_rejected_without_leaking_input(
    tmp_path: Path,
    payload: object,
) -> None:
    secret = "token=secret"
    path = write_manifest(tmp_path / "sensitive-absolute-name.json", payload)

    with pytest.raises(SeedManifestError) as caught:
        load_seed_manifest(path)

    message = str(caught.value)
    assert secret not in message
    assert str(tmp_path) not in message
    assert "http" not in message.lower()


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"not-json", id="malformed-json"),
        pytest.param(b"\xff\xfe", id="non-utf8"),
    ],
)
def test_unreadable_manifest_content_has_a_controlled_error(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "manifest.json"
    path.write_bytes(content)

    with pytest.raises(SeedManifestError, match=r"^seed manifest invalid$"):
        load_seed_manifest(path)


def test_missing_manifest_has_a_controlled_error(tmp_path: Path) -> None:
    with pytest.raises(SeedManifestError, match=r"^seed manifest invalid$"):
        load_seed_manifest(tmp_path / "missing.json")


def test_missing_packaged_resource_has_a_controlled_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing_package(_package: str) -> object:
        raise ModuleNotFoundError("sensitive internal package name")

    monkeypatch.setattr(seed_bootstrap.resources, "files", missing_package)

    with pytest.raises(SeedManifestError, match=r"^seed manifest invalid$"):
        load_seed_manifest()


def test_duplicate_json_object_keys_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "duplicate-key.json"
    path.write_text(
        '[{"url":"https://www.news.cn/20240131/one/c.html",'
        '"url":"https://www.news.cn/20240131/two/c.html",'
        f'"expected_title":"{TITLE}",'
        '"expected_published_date":"2024-01-31","is_verified":true}]',
        encoding="utf-8",
    )

    with pytest.raises(SeedManifestError, match=r"^seed manifest invalid$"):
        load_seed_manifest(path)


@pytest.fixture
def manifest_rule(
    database_sessions: sessionmaker[Session],
) -> tuple[SourceService, int]:
    with database_sessions.begin() as database:
        database.add_all(
            [
                PolicyCategory(
                    code="politburo_meeting",
                    name="中央政治局会议",
                    description="新华社中央政治局会议通报",
                    is_active=True,
                ),
                Source(
                    code="xinhua",
                    name="新华网",
                    organization="新华社",
                    base_url="https://www.news.cn/",
                    adapter_type="xinhua",
                    allowed_domains_json='["news.cn", "xinhuanet.com", "people.com.cn", "cpc.people.com.cn"]',
                    is_active=True,
                ),
            ]
        )

    service = SourceService(database_sessions)
    rule = service.create_rule(
        CollectionRuleCreate.model_validate(
            {
                "name": "中央政治局会议",
                "source_code": "xinhua",
                "category_code": "politburo_meeting",
                "include_keywords": ["中共中央政治局召开会议"],
                "exclude_keywords": ["视频"],
                "history_years": 5,
                "discovery": {
                    "rss_urls": ["https://www.news.cn/politics/news_politics.xml"],
                    "channel_urls": ["https://www.news.cn/politics/leaders/"],
                },
            }
        )
    )
    return service, rule.id


def test_manifest_import_is_idempotent_and_upgrade_preserves_site_data(
    manifest_rule: tuple[SourceService, int],
    database_sessions: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    service, rule_id = manifest_rule

    first = import_seed_manifest(service, rule_id)
    second = import_seed_manifest(service, rule_id)
    assert (first.inserted, first.existing) == (52, 0)
    assert (second.inserted, second.existing) == (0, 52)

    original_url = load_seed_manifest()[0].url
    site_url = "https://www.news.cn/site-added/c.html"
    with database_sessions.begin() as database:
        stored = database.scalar(
            select(SeedUrl).where(SeedUrl.rule_id == rule_id, SeedUrl.url == original_url)
        )
        assert stored is not None
        stored.expected_title = "现场人工标题"
        stored.expected_published_date = date(2021, 8, 30)
        stored.is_verified = False
        database.add(
            SeedUrl(
                rule_id=rule_id,
                url=site_url,
                expected_title="现场新增种子",
                expected_published_date=date(2026, 7, 31),
                is_verified=True,
            )
        )

    upgraded = [entry.model_dump(mode="json") for entry in load_seed_manifest()]
    upgraded[0]["expected_title"] = "中共中央政治局召开会议 资源升级标题"
    upgraded.append(
        manifest_entry(
            url="https://www.news.cn/20260831/00000000000000000000000000000000/c.html",
            expected_published_date="2026-08-31",
        )
    )
    upgraded_path = write_manifest(tmp_path / "upgraded.json", upgraded)

    result = import_seed_manifest(service, rule_id, upgraded_path)
    assert (result.inserted, result.existing) == (1, 52)

    with database_sessions() as database:
        rows = list(database.scalars(select(SeedUrl).where(SeedUrl.rule_id == rule_id)))
        assert len(rows) == 54
        assert {row.url for row in rows}.issuperset({original_url, site_url})
        preserved = next(row for row in rows if row.url == original_url)
        assert preserved.expected_title == "现场人工标题"
        assert preserved.expected_published_date == date(2021, 8, 30)
        assert preserved.is_verified is False


def test_invalid_manifest_fails_before_database_write(
    manifest_rule: tuple[SourceService, int],
    database_sessions: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    service, rule_id = manifest_rule
    invalid = write_manifest(tmp_path / "invalid.json", [manifest_entry(is_verified=False)])

    with pytest.raises(SeedManifestError):
        import_seed_manifest(service, rule_id, invalid)

    with database_sessions() as database:
        assert database.scalar(select(func.count()).select_from(SeedUrl)) == 0
        assert database.scalar(select(CollectionRule.id).where(CollectionRule.id == rule_id)) == rule_id


def test_validator_script_runs_offline_from_an_unrelated_working_directory(tmp_path: Path) -> None:
    completed = subprocess.run(
        [sys.executable, str(VALIDATOR_SCRIPT)],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0
    assert completed.stdout == "seed manifest valid: 0 invalid, 0 duplicate\n"
    assert completed.stderr == ""


def test_load_seed_manifest_supports_finance_council_scenario() -> None:
    from policy_analysis.sources.bootstrap import FINANCE_COUNCIL_SPEC, load_seed_manifest

    entries = load_seed_manifest(spec=FINANCE_COUNCIL_SPEC)

    assert len(entries) == 15
    assert all(entry.is_verified for entry in entries)
    assert any(
        entry.url == "https://cpc.people.com.cn/n1/2020/1031/c64094-31913886.html"
        and entry.expected_title == "习近平：国家中长期经济社会发展战略若干重大问题"
        and entry.expected_published_date == date(2020, 10, 31)
        for entry in entries
    )
    assert all(
        "中央财经委员会" in entry.expected_title
        or entry.expected_title == "习近平：国家中长期经济社会发展战略若干重大问题"
        for entry in entries
    )
    dates = [entry.expected_published_date for entry in entries]
    assert dates == sorted(dates)
    assert min(dates) >= date(2018, 4, 1)
    assert max(dates) <= date(2026, 8, 1)


def test_load_seed_manifest_supports_state_council_executive_scenario() -> None:
    from policy_analysis.sources.bootstrap import (
        STATE_COUNCIL_EXECUTIVE_SPEC,
        load_seed_manifest,
    )

    entries = load_seed_manifest(spec=STATE_COUNCIL_EXECUTIVE_SPEC)

    resource = resources.files(RESOURCE_PACKAGE).joinpath("xinhua_state_council_executive_seed_urls.json")
    assert resource.is_file()
    assert resource.read_bytes().endswith(b"\n")
    assert len(entries) == 135
    assert all(entry.is_verified for entry in entries)
    assert all("国务院常务会议" in entry.expected_title for entry in entries)
    assert entries[0].url == "https://www.news.cn/politics/leaders/2021-12/01/c_1128121740.htm"
    assert entries[0].expected_title == "李克强主持召开国务院常务会议"
    assert entries[0].expected_published_date == date(2021, 12, 1)
    assert entries[-1].url == (
        "https://www.news.cn/politics/leaders/20261127/a7c52bc55082444da343d42d738f28b8/c.html"
    )
    assert entries[-1].expected_title == "李强主持召开国务院常务会议"
    assert entries[-1].expected_published_date == date(2026, 11, 27)
    dates = [entry.expected_published_date for entry in entries]
    assert dates == sorted(dates)
    assert min(dates) >= date(2021, 12, 1)
    assert max(dates) <= date(2026, 12, 31)
    meeting_keys = [(entry.expected_title, entry.expected_published_date) for entry in entries]
    assert len(meeting_keys) == len(set(meeting_keys))


def test_host_allowlist_accepts_publisher_subdomains_and_rejects_others() -> None:
    from policy_analysis.sources.bootstrap import _host_allowed

    # 新华网 / 人民网 / 央视网 的基域名与任意子域均允许
    for host in (
        "news.cn",
        "www.news.cn",
        "xinhuanet.com",
        "people.com.cn",
        "politics.people.com.cn",
        "cpc.people.com.cn",
        "cctv.com",
        "news.cctv.com",
        "tv.cctv.com",
    ):
        assert _host_allowed(host), host
    # 相似但不同的域名必须被拒绝，防止后缀绕过（如 notpeople.com.cn）
    for host in ("notpeople.com.cn", "cctv.com.evil.example", "example.com", "gov.cn"):
        assert not _host_allowed(host), host


def test_validate_url_accepts_publisher_subdomain_manifest_urls() -> None:
    from policy_analysis.sources.bootstrap import _validate_url

    assert (
        _validate_url("https://politics.people.com.cn/n1/2024/0223/c1024-40182417.html")
        == "https://politics.people.com.cn/n1/2024/0223/c1024-40182417.html"
    )
    assert (
        _validate_url("https://news.cctv.com/2023/05/05/ARTIP2KyEn19t3awdpO94JNT230505.shtml")
        == "https://news.cctv.com/2023/05/05/ARTIP2KyEn19t3awdpO94JNT230505.shtml"
    )
    with pytest.raises(ValueError, match="invalid manifest URL"):
        _validate_url("https://m.people.cn/n4/2021/0817/c190-15149190.html")


def test_url_date_parser_recognises_people_cn_and_cctv_com_formats() -> None:
    from policy_analysis.sources.bootstrap import _url_date

    assert _url_date("https://politics.people.com.cn/n1/2021/0817/c1234-56789.html") == date(2021, 8, 17)
    assert _url_date("https://www.people.com.cn/n1/2018/0713/c1-2.html") == date(2018, 7, 13)
    assert _url_date("https://news.cctv.com/2021/08/17/ART12345678.shtml") == date(2021, 8, 17)
    assert _url_date("https://tv.cctv.com/2021/08/17/VIDE8VwZutVkg10dx4mYn9P4180713.shtml") == date(
        2021, 8, 17
    )


def test_bootstrap_default_source_allowed_domains_covers_news_people_cctv() -> None:
    from policy_analysis.sources.bootstrap import _DEFAULT_ALLOWED_DOMAINS

    assert "news.cn" in _DEFAULT_ALLOWED_DOMAINS
    assert "xinhuanet.com" in _DEFAULT_ALLOWED_DOMAINS
    assert "people.com.cn" in _DEFAULT_ALLOWED_DOMAINS
    assert "cctv.com" in _DEFAULT_ALLOWED_DOMAINS


def test_plenum_manifests_cover_each_published_session_once() -> None:
    import re

    scenarios = [spec for spec in seed_bootstrap.DEFAULT_SCENARIOS if spec.key.startswith("central_plenum")]
    entries = [entry for spec in scenarios for entry in load_seed_manifest(spec=spec)]
    pattern = re.compile(r"第(十六|十七|十八|十九|二十)届中央委员会第([一二三四五六七])次全体会议公报")
    meetings = [pattern.search(entry.expected_title).groups() for entry in entries]

    assert Counter(meetings) == Counter(
        (term, session)
        for term, count in (("十六", 7), ("十七", 7), ("十八", 7), ("十九", 7), ("二十", 5))
        for session in "一二三四五六七"[:count]
    )
    assert all(entry.is_verified for entry in entries)


def test_plenum_manifest_links_to_the_complete_17th_first_communique() -> None:
    entries = load_seed_manifest(spec=seed_bootstrap.PLENUM_OFFICIAL_ARCHIVE_SPEC)
    text = next(
        entry for entry in entries if entry.expected_title == "中国共产党第十七届中央委员会第一次全体会议公报"
    )

    assert text.url == "https://www.wzdj.gov.cn/system/2007/10/23/100424362.shtml"


def test_cewc_archive_manifest_covers_each_session_from_2012_to_2024_once() -> None:
    entries = load_seed_manifest(spec=seed_bootstrap.CEWC_ARCHIVE_SPEC)

    assert [entry.expected_published_date.year for entry in entries] == list(range(2012, 2025))
    assert all(entry.is_verified for entry in entries)
    assert all(entry.expected_title.startswith("中央经济工作会议") for entry in entries)
    assert {urlsplit(entry.url).hostname for entry in entries} <= {"www.12371.cn", "news.12371.cn"}


def test_cewc_and_cewc_archive_scenarios_share_one_series_category() -> None:
    assert seed_bootstrap.CEWC_SPEC.category_code == seed_bootstrap.CEWC_ARCHIVE_SPEC.category_code
    assert seed_bootstrap.CEWC_SPEC.category_name == seed_bootstrap.CEWC_ARCHIVE_SPEC.category_name
    assert seed_bootstrap.CEWC_ARCHIVE_SPEC.source_name == "共产党员网"
    assert seed_bootstrap.CEWC_ARCHIVE_SPEC.requires_url_date is False


def test_cewc_npc_archive_manifest_covers_2005_to_2011_except_2009() -> None:
    entries = load_seed_manifest(spec=seed_bootstrap.CEWC_NPC_ARCHIVE_SPEC)

    years = [entry.expected_published_date.year for entry in entries]
    assert years == [2005, 2006, 2007, 2008, 2010, 2011]
    assert all(entry.is_verified for entry in entries)
    assert all(entry.expected_title.startswith("中央经济工作会议") for entry in entries)
    assert {urlsplit(entry.url).hostname for entry in entries} == {"www.npc.gov.cn"}


def test_cewc_npc_archive_allows_plain_http_for_an_https_only_publisher(
    tmp_path: Path,
) -> None:
    # 中国人大网没有 TLS 端口，历史存档只能以 http 保存；默认场景仍只接受 https。
    assert seed_bootstrap.CEWC_NPC_ARCHIVE_SPEC.allow_http is True
    assert all(
        entry.url.startswith("http://")
        for entry in load_seed_manifest(spec=seed_bootstrap.CEWC_NPC_ARCHIVE_SPEC)
    )

    payload = [
        manifest_entry(
            url="http://www.news.cn/politics/leaders/20241212/c_1.htm",
            expected_published_date="2024-12-12",
        )
    ]
    with pytest.raises(SeedManifestError):
        load_seed_manifest(write_manifest(tmp_path / "manifest.json", payload))


def test_cewc_npc_archive_shares_the_cewc_series_category() -> None:
    assert seed_bootstrap.CEWC_NPC_ARCHIVE_SPEC.category_code == seed_bootstrap.CEWC_SPEC.category_code
    assert seed_bootstrap.CEWC_NPC_ARCHIVE_SPEC.category_name == seed_bootstrap.CEWC_SPEC.category_name
    assert seed_bootstrap.CEWC_NPC_ARCHIVE_SPEC.source_name == "中国人大网"
    assert seed_bootstrap.CEWC_NPC_ARCHIVE_SPEC.requires_url_date is False


def test_cewc_current_manifest_pins_the_latest_two_communiques() -> None:
    entries = load_seed_manifest(spec=seed_bootstrap.CEWC_SPEC)

    assert [entry.expected_published_date.year for entry in entries] == [2025, 2026]
    assert {urlsplit(entry.url).hostname for entry in entries} == {"www.news.cn"}
