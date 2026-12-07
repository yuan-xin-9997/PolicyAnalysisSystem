"""Transactional policy deduplication, revisioning, and read services."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from threading import RLock
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from policy_analysis.core.errors import APIError
from policy_analysis.policies.models import Policy, PolicyRevision
from policy_analysis.policies.occurrence import derive_occurred_on, policy_event_signature
from policy_analysis.policies.repository import PolicyRecord, PolicyRepository
from policy_analysis.policies.schemas import (
    MAX_TIMELINE_POINTS,
    PolicyDetail,
    PolicyFilterOptions,
    PolicyListItem,
    PolicyNodeCategory,
    PolicyNodeFeed,
    PolicyNodeGapSummary,
    PolicyNodeItem,
    PolicyNodeSeries,
    PolicyNodeSource,
    PolicyPage,
    PolicyQuery,
    PolicyReferenceRead,
    PolicyTimeline,
    PolicyTimelinePoint,
    PolicyUpsertResult,
    PolicyWrite,
)
from policy_analysis.sources.models import PolicyCategory, Source

# The supported deployment is one FastAPI process. This lock makes the
# select-then-insert content deduplication safe across its worker threads.
_WRITE_LOCK = RLock()

# Beijing time is the canonical "news day" for the policy meeting key: a
# meeting announced at 23:00 Beijing on 2022-04-26 must hash to the same
# date even if its UTC timestamp crosses midnight. Using the Beijing date
# keeps the meeting identity stable across collectors and DB storage.
_BEIJING = ZoneInfo("Asia/Shanghai")

# Source priority for cross-source meeting dedup. A higher number wins when
# the meeting_key lookup finds an existing policy: the new (higher-priority)
# source's content replaces the old one, the old content is preserved as a
# PolicyRevision, and the outcome is "updated". A lower or equal priority
# just records "duplicate" and leaves the existing policy alone.
_XINHUA_DOMAINS = frozenset({"news.cn", "xinhuanet.com"})
_PEOPLE_CN_DOMAIN = "people.com.cn"
_CCTV_DOMAIN = "cctv.com"


class PolicyWriteError(RuntimeError):
    """A sanitized runner-facing write failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PolicyService:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = sessions
        self._now = now or (lambda: datetime.now(UTC))

    def upsert(self, record: PolicyWrite, task_item_id: int) -> PolicyUpsertResult:
        record = _validated_upsert_input(record, task_item_id)
        try:
            with _WRITE_LOCK, self._sessions.begin() as session:
                return self._upsert(session, record, task_item_id)
        except PolicyWriteError:
            raise
        except IntegrityError:
            raise PolicyWriteError(
                "POLICY_WRITE_CONFLICT",
                "政策写入发生冲突，请重试。",
            ) from None
        except SQLAlchemyError:
            raise PolicyWriteError(
                "POLICY_WRITE_FAILED",
                "政策写入暂时失败。",
            ) from None

    def upsert_and_finalize(
        self,
        record: PolicyWrite,
        task_item_id: int,
        finalize: Callable[[Session, PolicyUpsertResult], None],
    ) -> PolicyUpsertResult:
        """Hold the process write lock through finalization and transaction commit."""
        if not callable(finalize):
            raise TypeError("finalize must be callable")
        record = _validated_upsert_input(record, task_item_id)
        try:
            with _WRITE_LOCK, self._sessions.begin() as session:
                result = self._upsert(session, record, task_item_id)
                try:
                    finalize(session, result)
                except SQLAlchemyError:
                    raise PolicyWriteError("POLICY_WRITE_FAILED", "政策写入暂时失败。") from None
                return result
        except PolicyWriteError:
            raise
        except IntegrityError:
            raise PolicyWriteError("POLICY_WRITE_CONFLICT", "政策写入发生冲突，请重试。") from None
        except SQLAlchemyError:
            raise PolicyWriteError("POLICY_WRITE_FAILED", "政策写入暂时失败。") from None

    def _upsert(self, session: Session, record: PolicyWrite, task_item_id: int) -> PolicyUpsertResult:
        repository = PolicyRepository(session)
        if not repository.references_exist(record.source_id, record.category_id, task_item_id):
            raise _reference_error()
        canonical_url = str(record.canonical_url)
        occurred_on = derive_occurred_on(record.title, record.content_text, record.published_at)

        # 1) Same source + same URL is the canonical article. Content edits are
        # revisions even when the body gets shorter (corrections, redactions).
        policy = repository.get_by_source_url(record.source_id, canonical_url)
        if policy is not None:
            canonical = self._canonical_policy(session, policy)
            if canonical.id != policy.id:
                # The URL still belongs to a duplicate that an archive backfill
                # merged into another policy. Re-crawling that duplicate must
                # not move the canonical row onto the merged row's URL: the
                # (source_id, canonical_url) unique constraint would reject it
                # forever. Treat the re-crawl as what it is — a duplicate.
                self._touch_duplicate(session, canonical, record, occurred_on)
                return PolicyUpsertResult(policy_id=canonical.id, outcome="duplicate")
            return self._update_policy(
                session,
                repository,
                canonical,
                record,
                task_item_id,
                occurred_on,
            )

        # 2) A different URL with identical source-scoped content is a reprint.
        policy = repository.get_by_source_hash(record.source_id, record.content_hash)
        if policy is not None:
            policy = self._canonical_policy(session, policy)
            self._touch_duplicate(session, policy, record, occurred_on)
            return PolicyUpsertResult(policy_id=policy.id, outcome="duplicate")

        # 3) Event-level dedup inside the category. The identity combines the
        # occurrence date with a conservative meeting/document signature so a
        # short ``新华社消息`` alert and the full communiqué collapse even when
        # their titles differ by a wire-service prefix.
        signature = policy_event_signature(record.title)
        candidates = [
            candidate
            for candidate in repository.active_policies_for_event(record.category_id, occurred_on)
            if policy_event_signature(candidate.title) == signature
        ]
        if candidates:
            existing = max(candidates, key=lambda candidate: self._policy_rank(session, candidate))
            if self._new_record_is_better(session, existing, record):
                return self._replace_with_record(
                    session,
                    repository,
                    existing,
                    record,
                    task_item_id,
                    occurred_on,
                )
            self._touch_duplicate(session, existing, record, occurred_on)
            return PolicyUpsertResult(policy_id=existing.id, outcome="duplicate")

        policy = Policy(
            source_id=record.source_id,
            category_id=record.category_id,
            title=record.title,
            canonical_url=canonical_url,
            publisher=record.publisher,
            occurred_on=occurred_on,
            published_at=record.published_at,
            content_text=record.content_text,
            content_hash=record.content_hash,
            webfetch_artifact_id=record.webfetch_artifact_id,
            first_crawled_at=record.crawled_at,
            last_crawled_at=record.crawled_at,
        )
        repository.add_policy(policy)
        session.flush()
        return PolicyUpsertResult(policy_id=policy.id, outcome="stored")

    def _update_policy(
        self,
        session: Session,
        repository: PolicyRepository,
        policy: Policy,
        record: PolicyWrite,
        task_item_id: int,
        occurred_on: date,
    ) -> PolicyUpsertResult:
        if policy.content_hash == record.content_hash:
            policy.occurred_on = occurred_on
            if record.crawled_at > policy.last_crawled_at:
                policy.last_crawled_at = record.crawled_at
            session.flush()
            return PolicyUpsertResult(policy_id=policy.id, outcome="duplicate")

        repository.add_revision(
            PolicyRevision(
                policy_id=policy.id,
                content_text=policy.content_text,
                content_hash=policy.content_hash,
                webfetch_artifact_id=policy.webfetch_artifact_id,
                replaced_at=self._aware_now(),
                task_item_id=task_item_id,
            )
        )
        self._apply_record(policy, record, occurred_on)
        policy.last_crawled_at = max(policy.last_crawled_at, record.crawled_at)
        policy.updated_at = self._aware_now()
        session.flush()
        return PolicyUpsertResult(policy_id=policy.id, outcome="updated")

    def _replace_with_record(
        self,
        session: Session,
        repository: PolicyRepository,
        policy: Policy,
        record: PolicyWrite,
        task_item_id: int,
        occurred_on: date,
    ) -> PolicyUpsertResult:
        """Replace a weaker duplicate with the richer/higher-priority record."""

        repository.add_revision(
            PolicyRevision(
                policy_id=policy.id,
                content_text=policy.content_text,
                content_hash=policy.content_hash,
                webfetch_artifact_id=policy.webfetch_artifact_id,
                replaced_at=self._aware_now(),
                task_item_id=task_item_id,
            )
        )
        self._apply_record(policy, record, occurred_on)
        policy.last_crawled_at = max(policy.last_crawled_at, record.crawled_at)
        policy.updated_at = self._aware_now()
        session.flush()
        return PolicyUpsertResult(policy_id=policy.id, outcome="updated")

    @staticmethod
    def _apply_record(policy: Policy, record: PolicyWrite, occurred_on) -> None:
        policy.source_id = record.source_id
        policy.category_id = record.category_id
        policy.title = record.title
        policy.canonical_url = str(record.canonical_url)
        policy.publisher = record.publisher
        policy.occurred_on = occurred_on
        policy.published_at = record.published_at
        policy.content_text = record.content_text
        policy.content_hash = record.content_hash
        policy.webfetch_artifact_id = record.webfetch_artifact_id

    def _touch_duplicate(
        self,
        session: Session,
        policy: Policy,
        record: PolicyWrite,
        occurred_on: date,
    ) -> None:
        if policy.occurred_on is None:
            policy.occurred_on = occurred_on
        if record.crawled_at > policy.last_crawled_at:
            policy.last_crawled_at = record.crawled_at
        session.flush()

    @staticmethod
    def _canonical_policy(session: Session, policy: Policy) -> Policy:
        seen: set[int] = set()
        for _ in range(16):
            if policy.merged_into_policy_id is None or policy.id in seen:
                break
            seen.add(policy.id)
            target = session.get(Policy, policy.merged_into_policy_id)
            if target is None:
                break
            policy = target
        return policy

    @staticmethod
    def _policy_rank(session: Session, policy: Policy) -> tuple[int, int, float, int]:
        source = session.get(Source, policy.source_id)
        priority = _source_priority(source) if source is not None else 0
        return (
            priority,
            len(policy.content_text),
            -policy.published_at.timestamp(),
            -policy.id,
        )

    def _new_record_is_better(self, session: Session, existing: Policy, record: PolicyWrite) -> bool:
        new_source = session.get(Source, record.source_id)
        new_rank = (
            _source_priority(new_source) if new_source is not None else 0,
            len(record.content_text),
            -record.published_at.timestamp(),
        )
        old_rank = self._policy_rank(session, existing)[:3]
        return new_rank > old_rank

    def search(self, query: PolicyQuery) -> PolicyPage:
        with self._sessions() as session:
            records, total = PolicyRepository(session).search(query)
            return PolicyPage(
                items=[_record_to_list_item(record) for record in records],
                total=total,
                page=query.page,
                page_size=query.page_size,
                sort_by=query.sort_by,
                sort_order=query.sort_order,
            )

    def detail(self, policy_id: int) -> PolicyDetail:
        with self._sessions() as session:
            record = PolicyRepository(session).detail(policy_id)
            if record is None:
                raise APIError(status_code=404, code="POLICY_NOT_FOUND", message="政策不存在。")
            item = _record_to_list_item(record)
            return PolicyDetail(**item.model_dump(), content_text=record.policy.content_text)

    def timeline(self) -> PolicyTimeline:
        with self._sessions() as session:
            records, total = PolicyRepository(session).timeline(MAX_TIMELINE_POINTS)
            items = [
                PolicyTimelinePoint(
                    id=record.id,
                    title=record.title,
                    category=PolicyReferenceRead(
                        id=record.category_id,
                        code=record.category_code,
                        name=record.category_name,
                    ),
                    publisher=record.publisher,
                    published_at=record.published_at,
                )
                for record in records
            ]
            return PolicyTimeline(
                items=items,
                total=total,
                truncated=total > len(items),
            )

    def filter_options(self) -> PolicyFilterOptions:
        with self._sessions() as session:
            publishers, categories, sources = PolicyRepository(session).filter_options()
            return PolicyFilterOptions(
                publishers=publishers,
                categories=[_reference_to_read(category) for category in categories],
                sources=[_reference_to_read(source) for source in sources],
            )

    def policy_nodes(
        self,
        *,
        category_id: int | None,
        category_code: str | None,
        occurred_from: date | None,
        occurred_to: date | None,
        updated_since: datetime | None,
        cursor: str | None = None,
        page: int,
        page_size: int,
        order: str,
    ) -> PolicyNodeFeed:
        """Return policy events as discrete, irregularly spaced observations."""

        if category_id is not None and category_code is not None:
            raise APIError(
                status_code=400,
                code="INVALID_CATEGORY_FILTER",
                message="category_id 与 category_code 只能提供一个。",
            )
        if occurred_from is not None and occurred_to is not None and occurred_from > occurred_to:
            raise APIError(
                status_code=400,
                code="INVALID_DATE_RANGE",
                message="occurred_from 不能晚于 occurred_to。",
            )
        normalized_updated_since = updated_since
        if normalized_updated_since is not None and normalized_updated_since.tzinfo is None:
            normalized_updated_since = normalized_updated_since.replace(tzinfo=UTC)
        snapshot_at = self._aware_now()
        after = None
        if cursor is not None:
            try:
                timestamp, day, identifier, direction = cursor.split("|")
                watermark = datetime.fromisoformat(timestamp)
                after = (date.fromisoformat(day), int(identifier))
                if watermark.tzinfo is None or watermark > snapshot_at or not 1 <= after[1] < 2**63:
                    raise ValueError("invalid watermark or identifier")
                if direction != order:
                    raise ValueError("cursor order mismatch")
                snapshot_at = watermark.astimezone(UTC)
            except (ValueError, OverflowError):
                raise APIError(status_code=400, code="INVALID_CURSOR", message="分页游标无效。") from None
        # Coordinate the first watermark with the worker's policy transaction.
        with _WRITE_LOCK, self._sessions() as session:
            if cursor is None:
                snapshot_at = self._aware_now()
            repository = PolicyRepository(session)
            categories = [
                PolicyNodeCategory(
                    id=int(row["id"]),
                    code=str(row["code"]),
                    name=str(row["name"]),
                    node_count=int(row["node_count"]),
                )
                for row in repository.node_categories()
            ]
            selected = None
            if category_id is not None:
                selected = next((category for category in categories if category.id == category_id), None)
            elif category_code is not None:
                selected = next((category for category in categories if category.code == category_code), None)
            if (category_id is not None or category_code is not None) and selected is None:
                raise APIError(
                    status_code=404,
                    code="POLICY_CATEGORY_NOT_FOUND",
                    message="政策类别不存在或暂无可用的政策节点。",
                )
            records, stats, has_more = repository.policy_nodes(
                category_id=selected.id if selected is not None else None,
                occurred_from=occurred_from,
                occurred_to=occurred_to,
                updated_since=normalized_updated_since,
                snapshot_at=snapshot_at,
                after=after,
                page=page,
                page_size=page_size,
                order=order,
            )
        items = [
            PolicyNodeItem(
                policy_id=record.policy_id,
                occurred_on=record.occurred_on,
                title=record.title,
                canonical_url=record.canonical_url,
                publisher=record.publisher,
                published_at=record.published_at,
                updated_at=record.updated_at,
                days_since_previous=(
                    (record.occurred_on - record.previous_on).days if record.previous_on is not None else None
                ),
                category=PolicyReferenceRead(
                    id=record.category_id,
                    code=record.category_code,
                    name=record.category_name,
                ),
                source=PolicyNodeSource(
                    id=record.source_id,
                    code=record.source_code,
                    name=record.source_name,
                ),
            )
            for record in records
        ]
        next_cursor = None
        if has_more:
            last = records[-1]
            next_cursor = f"{snapshot_at.isoformat()}|{last.occurred_on.isoformat()}|{last.policy_id}|{order}"
        return PolicyNodeFeed(
            generated_at=snapshot_at,
            series=PolicyNodeSeries(
                category=(
                    PolicyNodeCategory(
                        id=selected.id,
                        code=selected.code,
                        name=selected.name,
                        node_count=stats.total,
                    )
                    if selected is not None
                    else None
                ),
                node_count=stats.total,
                first_occurred_on=stats.first_occurred_on,
                last_occurred_on=stats.last_occurred_on,
                gap_days=PolicyNodeGapSummary(
                    min_days=stats.min_gap_days,
                    max_days=stats.max_gap_days,
                    mean_days=stats.mean_gap_days,
                ),
            ),
            categories=categories,
            total=stats.total,
            page=page,
            page_size=page_size,
            has_more=has_more,
            next_cursor=next_cursor,
            items=items,
        )

    def revision_count(self, policy_id: int) -> int:
        with self._sessions() as session:
            return PolicyRepository(session).revision_count(policy_id)

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise RuntimeError("政策服务时钟必须返回 aware datetime")
        return value.astimezone(UTC)


def _record_to_list_item(record: PolicyRecord) -> PolicyListItem:
    return PolicyListItem(
        id=record.policy.id,
        title=record.policy.title,
        canonical_url=record.policy.canonical_url,
        publisher=record.policy.publisher,
        occurred_on=record.policy.occurred_on or record.policy.published_at.astimezone(_BEIJING).date(),
        category=_reference_to_read(record.category),
        source=_reference_to_read(record.source),
        published_at=record.policy.published_at,
        first_crawled_at=record.policy.first_crawled_at,
        last_crawled_at=record.policy.last_crawled_at,
        content_hash=record.policy.content_hash,
        latest_task_id=record.latest_task_id,
    )


def _reference_to_read(reference: PolicyCategory | Source) -> PolicyReferenceRead:
    return PolicyReferenceRead(
        id=reference.id,
        code=reference.code,
        name=reference.name,
    )


def _reference_error() -> PolicyWriteError:
    return PolicyWriteError("POLICY_REFERENCE_INVALID", "政策写入引用无效。")


def _revalidate_record(record: PolicyWrite) -> PolicyWrite:
    payload = record.model_dump(mode="python", warnings=False)
    payload["canonical_url"] = str(record.canonical_url)
    try:
        return PolicyWrite.model_validate(payload)
    except ValidationError:
        raise PolicyWriteError("POLICY_WRITE_INVALID", "政策写入数据无效。") from None


def _validated_upsert_input(record: PolicyWrite, task_item_id: int) -> PolicyWrite:
    if type(record) is not PolicyWrite:
        raise TypeError("record must be PolicyWrite")
    if isinstance(task_item_id, bool) or not isinstance(task_item_id, int) or task_item_id < 1:
        raise ValueError("task_item_id must be a positive integer")
    return _revalidate_record(record)


def _source_priority(source: Source) -> int:
    """Return a higher number for the more authoritative source.

    Used to decide which source wins when the same meeting is reported by
    multiple sources. Xinhua wire (news.cn / xinhuanet.com) wins, then
    People's Daily (people.com.cn), then CCTV (cctv.com). Unknown sources
    are lowest priority so they never overwrite a known source.
    """
    domains = _allowed_domains(source)
    if domains & _XINHUA_DOMAINS:
        return 3
    if _PEOPLE_CN_DOMAIN in domains:
        return 2
    if _CCTV_DOMAIN in domains:
        return 1
    return 0


def _source_priority_for_source(session: Session, source_id: int) -> int:
    source = session.get(Source, source_id)
    if source is None:
        return 0
    return _source_priority(source)


def _allowed_domains(source: Source) -> set[str]:
    try:
        return set(json.loads(source.allowed_domains_json))
    except (TypeError, ValueError):
        return set()
