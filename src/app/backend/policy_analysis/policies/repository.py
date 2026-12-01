"""Session-bound policy persistence and parameterized search operations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date as _date
from datetime import datetime

from sqlalchemy import column, func, select, table, text, tuple_
from sqlalchemy.orm import Session

from policy_analysis.policies.models import Policy, PolicyRevision
from policy_analysis.policies.schemas import PolicyQuery
from policy_analysis.sources.models import PolicyCategory, Source
from policy_analysis.tasks.models import CrawlTaskItem


@dataclass(frozen=True, slots=True)
class PolicyRecord:
    policy: Policy
    source: Source
    category: PolicyCategory
    latest_task_id: int | None


@dataclass(frozen=True, slots=True)
class PolicyNodeRecord:
    policy_id: int
    occurred_on: _date
    previous_on: _date | None
    title: str
    canonical_url: str
    publisher: str
    published_at: datetime
    updated_at: datetime
    category_id: int
    category_code: str
    category_name: str
    source_id: int
    source_code: str
    source_name: str


@dataclass(frozen=True, slots=True)
class PolicyNodeStats:
    total: int
    first_occurred_on: _date | None
    last_occurred_on: _date | None
    min_gap_days: int | None
    max_gap_days: int | None
    mean_gap_days: float | None


@dataclass(frozen=True, slots=True)
class PolicyTimelineRecord:
    id: int
    title: str
    category_id: int
    category_code: str
    category_name: str
    publisher: str
    published_at: datetime


class PolicyRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_source_url(self, source_id: int, canonical_url: str) -> Policy | None:
        return self._session.scalar(
            select(Policy).where(
                Policy.source_id == source_id,
                Policy.canonical_url == canonical_url,
            )
        )

    def get_by_source_hash(self, source_id: int, content_hash: str) -> Policy | None:
        return self._session.scalar(
            select(Policy)
            .where(
                Policy.source_id == source_id,
                Policy.content_hash == content_hash,
            )
            .order_by(Policy.id)
            .limit(1)
        )

    def active_policies_for_event(self, category_id: int, occurred_on: _date) -> list[Policy]:
        """Return active canonical policies for one category and event date."""

        return list(
            self._session.scalars(
                select(Policy)
                .where(
                    Policy.category_id == category_id,
                    Policy.occurred_on == occurred_on,
                    Policy.merged_into_policy_id.is_(None),
                )
                .order_by(Policy.id)
            )
        )

    def get_by_meeting_key(
        self,
        category_id: int,
        title: str,
        published_date: _date,
    ) -> Policy | None:
        """Return the earliest policy matching the cross-source meeting key.

        The meeting key is ``(category_id, title, published_at)`` where
        ``published_at`` is treated as a calendar date. This is the primary
        cross-source dedup path: two articles about the same meeting reported
        by different sources (news.cn / people.com.cn / cctv.com) carry the
        same title and date even when their bodies differ in page chrome.
        """

        return self._session.scalar(
            select(Policy)
            .where(
                Policy.category_id == category_id,
                Policy.title == title,
                func.date(Policy.published_at) == published_date,
            )
            .order_by(Policy.id)
            .limit(1)
        )

    def references_exist(self, source_id: int, category_id: int, task_item_id: int) -> bool:
        return (
            self._session.get(Source, source_id) is not None
            and self._session.get(PolicyCategory, category_id) is not None
            and self._session.get(CrawlTaskItem, task_item_id) is not None
        )

    def add_policy(self, policy: Policy) -> None:
        self._session.add(policy)

    def add_revision(self, revision: PolicyRevision) -> None:
        self._session.add(revision)

    def revision_count(self, policy_id: int) -> int:
        statement = select(func.count(PolicyRevision.id)).where(PolicyRevision.policy_id == policy_id)
        return int(self._session.scalar(statement) or 0)

    def search(self, query: PolicyQuery) -> tuple[list[PolicyRecord], int]:
        conditions = [Policy.merged_into_policy_id.is_(None), *_search_conditions(query)]
        count_statement = select(func.count(Policy.id)).where(*conditions)
        total = int(self._session.scalar(count_statement) or 0)

        latest_task_id = (
            select(CrawlTaskItem.task_id)
            .where(CrawlTaskItem.policy_id == Policy.id)
            .order_by(CrawlTaskItem.id.desc())
            .limit(1)
            .correlate(Policy)
            .scalar_subquery()
        )
        statement = (
            select(Policy, Source, PolicyCategory, latest_task_id.label("latest_task_id"))
            .join(Source, Source.id == Policy.source_id)
            .join(PolicyCategory, PolicyCategory.id == Policy.category_id)
            .where(*conditions)
            .order_by(*_sort_expressions(query))
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        )
        rows = self._session.execute(statement).all()
        return (
            [
                PolicyRecord(
                    policy=row[0],
                    source=row[1],
                    category=row[2],
                    latest_task_id=row[3],
                )
                for row in rows
            ],
            total,
        )

    def node_categories(self) -> list[dict[str, object]]:
        """Return active categories that currently have visible policies."""

        rows = self._session.execute(
            select(
                PolicyCategory.id,
                PolicyCategory.code,
                PolicyCategory.name,
                func.count(Policy.id),
            )
            .join(Policy, Policy.category_id == PolicyCategory.id)
            .where(Policy.merged_into_policy_id.is_(None))
            .where(PolicyCategory.is_active.is_(True))
            .group_by(PolicyCategory.id, PolicyCategory.code, PolicyCategory.name)
            .order_by(PolicyCategory.name, PolicyCategory.id)
        ).all()
        return [{"id": row[0], "code": row[1], "name": row[2], "node_count": row[3]} for row in rows]

    def policy_nodes(
        self,
        *,
        category_id: int | None,
        occurred_from: _date | None,
        occurred_to: _date | None,
        updated_since: datetime | None,
        snapshot_at: datetime,
        after: tuple[_date, int] | None,
        page: int,
        page_size: int,
        order: str,
    ) -> tuple[list[PolicyNodeRecord], PolicyNodeStats, bool]:
        """Return discrete policy events and their spacing within each category.

        The window function partitions by category so ``days_since_previous``
        never bridges two unrelated series. Absent days have no row at all;
        this endpoint never generates zero-filled observations.
        """

        occurred_on = func.coalesce(Policy.occurred_on, func.date(Policy.published_at, "+8 hours"))
        previous_on = func.lag(occurred_on).over(
            partition_by=Policy.category_id,
            order_by=(occurred_on.asc(), Policy.id.asc()),
        )
        conditions: list[object] = [
            Policy.merged_into_policy_id.is_(None),
            Policy.updated_at <= snapshot_at,
        ]
        if category_id is not None:
            conditions.append(Policy.category_id == category_id)
        if occurred_from is not None:
            conditions.append(occurred_on >= occurred_from)
        if occurred_to is not None:
            conditions.append(occurred_on <= occurred_to)

        events = (
            select(
                Policy.id.label("policy_id"),
                occurred_on.label("occurred_on"),
                previous_on.label("previous_on"),
                Policy.title.label("title"),
                Policy.canonical_url.label("canonical_url"),
                Policy.publisher.label("publisher"),
                Policy.published_at.label("published_at"),
                Policy.updated_at.label("updated_at"),
                PolicyCategory.id.label("category_id"),
                PolicyCategory.code.label("category_code"),
                PolicyCategory.name.label("category_name"),
                Source.id.label("source_id"),
                Source.code.label("source_code"),
                Source.name.label("source_name"),
            )
            .join(Source, Source.id == Policy.source_id)
            .join(PolicyCategory, PolicyCategory.id == Policy.category_id)
            .where(*conditions)
            .subquery()
        )
        gap_days = func.julianday(events.c.occurred_on) - func.julianday(events.c.previous_on)
        matching = () if updated_since is None else (events.c.updated_at >= updated_since,)
        summary = self._session.execute(
            select(
                func.count(events.c.policy_id),
                func.min(events.c.occurred_on),
                func.max(events.c.occurred_on),
                func.min(gap_days),
                func.max(gap_days),
                func.avg(gap_days),
            ).where(*matching)
        ).one()
        ordering = (
            (events.c.occurred_on.desc(), events.c.policy_id.desc())
            if order == "desc"
            else (events.c.occurred_on.asc(), events.c.policy_id.asc())
        )
        query = select(events).where(*matching).order_by(*ordering)
        if after is None:
            query = query.offset((page - 1) * page_size)
        else:
            key = tuple_(events.c.occurred_on, events.c.policy_id)
            boundary = tuple_(after[0].isoformat(), after[1])
            query = query.where(key < boundary if order == "desc" else key > boundary)
        rows = self._session.execute(query.limit(page_size + 1)).all()
        records = [
            PolicyNodeRecord(
                policy_id=row.policy_id,
                occurred_on=_node_date(row.occurred_on),
                previous_on=_node_date(row.previous_on) if row.previous_on is not None else None,
                title=row.title,
                canonical_url=row.canonical_url,
                publisher=row.publisher,
                published_at=row.published_at,
                updated_at=row.updated_at,
                category_id=row.category_id,
                category_code=row.category_code,
                category_name=row.category_name,
                source_id=row.source_id,
                source_code=row.source_code,
                source_name=row.source_name,
            )
            for row in rows[:page_size]
        ]
        stats = PolicyNodeStats(
            total=int(summary[0] or 0),
            first_occurred_on=_node_date(summary[1]) if summary[1] is not None else None,
            last_occurred_on=_node_date(summary[2]) if summary[2] is not None else None,
            min_gap_days=_node_days(summary[3]),
            max_gap_days=_node_days(summary[4]),
            mean_gap_days=round(float(summary[5]), 2) if summary[5] is not None else None,
        )
        return records, stats, len(rows) > page_size

    def timeline(self, limit: int) -> tuple[list[PolicyTimelineRecord], int]:
        """Return lightweight, date-ordered points for the policy timeline."""

        active = Policy.merged_into_policy_id.is_(None)
        total = int(self._session.scalar(select(func.count(Policy.id)).where(active)) or 0)
        statement = (
            select(
                Policy.id,
                Policy.title,
                Policy.category_id,
                PolicyCategory.code,
                PolicyCategory.name,
                Policy.publisher,
                Policy.published_at,
            )
            .join(PolicyCategory, PolicyCategory.id == Policy.category_id)
            .where(active)
            .order_by(Policy.published_at.asc(), Policy.id.asc())
            .limit(limit)
        )
        rows = self._session.execute(statement).all()
        return (
            [
                PolicyTimelineRecord(
                    id=row[0],
                    title=row[1],
                    category_id=row[2],
                    category_code=row[3],
                    category_name=row[4],
                    publisher=row[5],
                    published_at=row[6],
                )
                for row in rows
            ],
            total,
        )

    def filter_options(self) -> tuple[list[str], list[PolicyCategory], list[Source]]:
        active = Policy.merged_into_policy_id.is_(None)
        publishers = list(
            self._session.scalars(
                select(Policy.publisher).where(active).distinct().order_by(Policy.publisher)
            )
        )
        categories = list(
            self._session.scalars(
                select(PolicyCategory)
                .join(Policy, Policy.category_id == PolicyCategory.id)
                .where(active)
                .distinct()
                .order_by(PolicyCategory.name, PolicyCategory.id)
            )
        )
        sources = list(
            self._session.scalars(
                select(Source)
                .join(Policy, Policy.source_id == Source.id)
                .where(active)
                .distinct()
                .order_by(Source.name, Source.id)
            )
        )
        return publishers, categories, sources

    def detail(self, policy_id: int) -> PolicyRecord | None:
        policy = self._session.get(Policy, policy_id)
        if policy is None:
            return None
        for _ in range(16):
            if policy.merged_into_policy_id is None:
                break
            target = self._session.get(Policy, policy.merged_into_policy_id)
            if target is None:
                break
            policy = target
        policy_id = policy.id
        latest_task_id = (
            select(CrawlTaskItem.task_id)
            .where(CrawlTaskItem.policy_id == Policy.id)
            .order_by(CrawlTaskItem.id.desc())
            .limit(1)
            .correlate(Policy)
            .scalar_subquery()
        )
        statement = (
            select(Policy, Source, PolicyCategory, latest_task_id.label("latest_task_id"))
            .join(Source, Source.id == Policy.source_id)
            .join(PolicyCategory, PolicyCategory.id == Policy.category_id)
            .where(Policy.id == policy_id)
        )
        row = self._session.execute(statement).one_or_none()
        if row is None:
            return None
        return PolicyRecord(policy=row[0], source=row[1], category=row[2], latest_task_id=row[3])


def _search_conditions(query: PolicyQuery) -> list[object]:
    conditions: list[object] = []
    if query.keyword is not None:
        conditions.append(Policy.title.like(_literal_like_pattern(query.keyword), escape="\\"))
    if query.full_text is not None:
        conditions.append(_full_text_condition(query.full_text))
    if query.published_from is not None:
        conditions.append(Policy.published_at >= query.published_from)
    if query.published_to is not None:
        conditions.append(Policy.published_at <= query.published_to)
    if query.crawled_from is not None:
        conditions.append(Policy.last_crawled_at >= query.crawled_from)
    if query.crawled_to is not None:
        conditions.append(Policy.last_crawled_at <= query.crawled_to)
    if query.publisher is not None:
        conditions.append(Policy.publisher == query.publisher)
    if query.category_id is not None:
        conditions.append(Policy.category_id == query.category_id)
    if query.source_id is not None:
        conditions.append(Policy.source_id == query.source_id)
    return conditions


def _full_text_condition(full_text: str) -> object:
    # FTS5 trigram does not index one- or two-character terms. The escaped LIKE
    # fallback keeps those common Chinese searches literal and parameterized.
    if len(full_text) < 3:
        return Policy.content_text.like(_literal_like_pattern(full_text), escape="\\")

    fts = table("policies_fts", column("rowid"))
    literal_phrase = f'content_text : "{full_text.replace(chr(34), chr(34) * 2)}"'
    match = text("policies_fts MATCH :fts_query").bindparams(fts_query=literal_phrase)
    return Policy.id.in_(select(fts.c.rowid).where(match))


def _literal_like_pattern(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _sort_expressions(query: PolicyQuery) -> tuple[object, object]:
    sort_column = {
        "published_at": Policy.published_at,
        "last_crawled_at": Policy.last_crawled_at,
    }[query.sort_by]
    direction = "asc" if query.sort_order == "asc" else "desc"
    return getattr(sort_column, direction)(), getattr(Policy.id, direction)()


def _node_date(value: object) -> _date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, _date):
        return value
    return _date.fromisoformat(str(value))


def _node_days(value: object) -> int | None:
    return None if value is None else int(round(float(value)))
