from __future__ import annotations

from datetime import date

from policy_analysis.policies.models import Policy
from policy_analysis.sources.models import PolicyCategory, Source
from sqlalchemy import select

from scripts.import_archived_politburo import import_archive, load_dataset


def test_packaged_archive_dataset_covers_2008_to_2012() -> None:
    entries = load_dataset()

    assert len(entries) == 43
    dates = [date.fromisoformat(str(entry["meeting_date"])) for entry in entries]
    assert min(dates) == date(2008, 1, 29)
    assert max(dates) == date(2012, 10, 22)
    assert {value.year for value in dates} == {2008, 2009, 2010, 2011, 2012}
    assert all("政治局" in str(entry["title"]) for entry in entries)
    assert all(len(str(entry["content_text"])) >= 300 for entry in entries)
    assert all("web.archive.org/web/" in str(entry["archive_url"]) for entry in entries)
    assert all(str(entry["original_url"]).startswith("http://news.xinhuanet.com/") for entry in entries)


def test_archive_import_is_idempotent_and_uses_dedicated_source(database_sessions) -> None:
    with database_sessions.begin() as database:
        database.add(
            PolicyCategory(
                code="politburo_meeting",
                name="中央政治局会议",
                description="测试类别",
                is_active=True,
            )
        )
    entries = load_dataset()[:2]

    first = import_archive(database_sessions, entries, apply=True)
    second = import_archive(database_sessions, entries, apply=True)

    assert (first["inserted"], first["skipped"]) == (2, 0)
    assert (second["inserted"], second["skipped"]) == (0, 2)
    with database_sessions() as database:
        source = database.scalar(select(Source).where(Source.code == "web_archive"))
        assert source is not None
        assert source.name == "互联网档案馆"
        policies = list(database.scalars(select(Policy).where(Policy.source_id == source.id)))
        assert len(policies) == 2
        by_url = {policy.canonical_url: policy for policy in policies}
        for entry in entries:
            policy = by_url[str(entry["archive_url"])]
            assert policy.title == entry["title"]
            assert policy.occurred_on == date.fromisoformat(str(entry["occurred_on"]))
            assert policy.publisher == "新华社"


def test_archive_import_dry_run_does_not_write(database_sessions) -> None:
    with database_sessions.begin() as database:
        database.add(
            PolicyCategory(
                code="politburo_meeting",
                name="中央政治局会议",
                description="测试类别",
                is_active=True,
            )
        )

    result = import_archive(database_sessions, load_dataset()[:1], apply=False)

    assert result == {"entries": 1, "inserted": 0, "skipped": 0, "applied": False}
    with database_sessions() as database:
        assert database.scalar(select(Source).where(Source.code == "web_archive")) is None
        assert database.scalar(select(Policy.id)) is None
