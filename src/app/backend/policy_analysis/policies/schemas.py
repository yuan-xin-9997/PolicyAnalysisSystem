"""Strict write, query, and public response models for policies."""

from __future__ import annotations

import hashlib
import hmac
import unicodedata
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    field_validator,
    model_validator,
)

from policy_analysis.sources.url_validation import normalized_http_hostname

PositiveId = Annotated[int, Field(strict=True, ge=1)]
BoundedTitle = Annotated[str, StringConstraints(min_length=1, max_length=512)]
BoundedPublisher = Annotated[str, StringConstraints(min_length=1, max_length=256)]
BoundedHash = Annotated[
    str,
    StringConstraints(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$"),
]
BoundedArtifactId = Annotated[str, StringConstraints(min_length=1, max_length=256)]
MAX_POLICY_PAGE = 1_000_000
MAX_POLICY_PAGE_SIZE = 10_000
MAX_TIMELINE_POINTS = 10_000


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PolicyWrite(StrictModel):
    """The only accepted runner-to-policy-service write boundary."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    source_id: PositiveId
    category_id: PositiveId
    title: BoundedTitle
    canonical_url: Annotated[HttpUrl, Field(max_length=2048)]
    publisher: BoundedPublisher
    published_at: datetime
    content_text: Annotated[str, StringConstraints(min_length=1)]
    content_hash: BoundedHash
    webfetch_artifact_id: BoundedArtifactId
    crawled_at: datetime

    @field_validator("title", "publisher", "content_hash", "webfetch_artifact_id")
    @classmethod
    def reject_ambiguous_bounded_strings(cls, value: str) -> str:
        if value != value.strip() or any(_is_unsafe_metadata_character(char) for char in value):
            raise ValueError("字符串值必须为无控制字符的规范文本")
        return value

    @field_validator("content_text")
    @classmethod
    def validate_plain_content(cls, value: str) -> str:
        if not value.strip() or any(_is_unsafe_content_character(char) for char in value):
            raise ValueError("正文必须为非空纯文本")
        return value

    @field_validator("canonical_url", mode="before")
    @classmethod
    def validate_canonical_url_input(cls, value: object) -> object:
        if not isinstance(value, str) or value != value.strip() or len(value) > 2048:
            raise ValueError("canonical_url 必须是规范 URL 字符串")
        if any(_is_unsafe_url_character(character) for character in value):
            raise ValueError("canonical_url 包含歧义字符")
        try:
            parsed = urlsplit(value)
            host = normalized_http_hostname(value)
            port = parsed.port
        except (UnicodeError, ValueError):
            raise ValueError("canonical_url 格式无效") from None
        canonical_netloc = host if port is None else f"{host}:{port}"
        canonical = urlunsplit((parsed.scheme, canonical_netloc, parsed.path or "/", parsed.query, ""))
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.scheme != parsed.scheme.lower()
            or parsed.hostname != host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or (parsed.scheme == "http" and port == 80)
            or (parsed.scheme == "https" and port == 443)
            or canonical != value
        ):
            raise ValueError("canonical_url 尚未规范化")
        return value

    @field_validator("published_at", "crawled_at")
    @classmethod
    def normalize_aware_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("时间值必须包含时区信息")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def validate_content_hash(self) -> PolicyWrite:
        try:
            expected = hashlib.sha256(self.content_text.encode("utf-8")).hexdigest()
        except UnicodeEncodeError:
            raise ValueError("正文必须是有效的 UTF-8 文本") from None
        if not hmac.compare_digest(self.content_hash, expected):
            raise ValueError("content_hash 必须是正文的 SHA-256 摘要")
        return self


class PolicyQuery(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    keyword: Annotated[str, StringConstraints(min_length=1, max_length=512)] | None = None
    full_text: Annotated[str, StringConstraints(min_length=1, max_length=512)] | None = None
    published_from: datetime | None = None
    published_to: datetime | None = None
    crawled_from: datetime | None = None
    crawled_to: datetime | None = None
    publisher: Annotated[str, StringConstraints(min_length=1, max_length=256)] | None = None
    category_id: PositiveId | None = None
    source_id: PositiveId | None = None
    page: Annotated[int, Field(strict=True, ge=1, le=MAX_POLICY_PAGE)] = 1
    page_size: Annotated[int, Field(strict=True, ge=1, le=MAX_POLICY_PAGE_SIZE)] = 50
    sort_by: Literal["published_at", "last_crawled_at"] = "published_at"
    sort_order: Literal["asc", "desc"] = "desc"

    @field_validator("keyword", "full_text", "publisher")
    @classmethod
    def reject_untrimmed_query_text(cls, value: str | None) -> str | None:
        if value is not None and (
            value != value.strip() or any(_is_unsafe_metadata_character(character) for character in value)
        ):
            raise ValueError("查询文本必须为规范文本")
        return value

    @field_validator("published_from", "published_to", "crawled_from", "crawled_to")
    @classmethod
    def normalize_query_datetime(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("时间筛选必须包含时区信息")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def validate_ranges(self) -> PolicyQuery:
        if self.published_from and self.published_to and self.published_from > self.published_to:
            raise ValueError("发布时间范围无效")
        if self.crawled_from and self.crawled_to and self.crawled_from > self.crawled_to:
            raise ValueError("抓取时间范围无效")
        return self


class PolicyReferenceRead(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int
    code: str
    name: str


class PolicyFilterOptions(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    publishers: list[str]
    categories: list[PolicyReferenceRead]
    sources: list[PolicyReferenceRead]


class PolicyTimelinePoint(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int
    title: str
    category: PolicyReferenceRead
    publisher: str
    published_at: datetime


class PolicyTimeline(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    items: list[PolicyTimelinePoint]
    total: int = Field(ge=0)
    truncated: bool


class PolicyListItem(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int
    title: str
    canonical_url: str
    publisher: str
    occurred_on: date
    category: PolicyReferenceRead
    source: PolicyReferenceRead
    published_at: datetime
    first_crawled_at: datetime
    last_crawled_at: datetime
    content_hash: str
    latest_task_id: int | None


class PolicyDetail(PolicyListItem):
    content_text: str


class PolicyPage(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    items: list[PolicyListItem]
    total: int = Field(ge=0)
    page: int = Field(ge=1, le=MAX_POLICY_PAGE)
    page_size: int = Field(ge=1, le=MAX_POLICY_PAGE_SIZE)
    sort_by: Literal["published_at", "last_crawled_at"]
    sort_order: Literal["asc", "desc"]


class PolicyUpsertResult(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    policy_id: int = Field(ge=1)
    outcome: Literal["stored", "duplicate", "updated"]


MAX_POLICY_NODE_PAGE_SIZE = 500
POLICY_NODE_STATEMENT = (
    "政策节点是离散标的：仅在政策事件发生时产生一个观测点，不存在按日或按周的连续观测值。"
    "相邻节点之间的日期没有取值，不得按 0 或前值填充为连续时间序列；"
    "按类别订阅时，每个类别各自构成一条离散事件序列。"
)


class PolicyNodeCategory(StrictModel):
    """A policy category that can be subscribed as one discrete series."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int = Field(ge=1)
    code: str
    name: str
    node_count: int = Field(ge=0)


class PolicyNodeSource(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int = Field(ge=1)
    code: str
    name: str


class PolicyNodeGapSummary(StrictModel):
    """Spacing between consecutive nodes; null when fewer than two nodes exist."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    min_days: int | None = Field(default=None, ge=0)
    max_days: int | None = Field(default=None, ge=0)
    mean_days: float | None = Field(default=None, ge=0)


class PolicyNodeSeries(StrictModel):
    """Machine-readable declaration of the discrete event contract."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    kind: Literal["discrete_event"] = "discrete_event"
    regular: Literal[False] = False
    frequency: Literal["irregular"] = "irregular"
    observation_unit: Literal["policy_event"] = "policy_event"
    observation_schedule: Literal["event_driven"] = "event_driven"
    statement: str = POLICY_NODE_STATEMENT
    category: PolicyNodeCategory | None
    node_count: int = Field(ge=0)
    first_occurred_on: date | None
    last_occurred_on: date | None
    gap_days: PolicyNodeGapSummary


class PolicyNodeItem(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    policy_id: int = Field(ge=1)
    occurred_on: date
    title: str
    canonical_url: str
    publisher: str
    published_at: datetime
    updated_at: datetime
    days_since_previous: int | None = Field(default=None, ge=0)
    category: PolicyReferenceRead
    source: PolicyNodeSource


class PolicyNodeFeed(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    generated_at: datetime
    series: PolicyNodeSeries
    categories: list[PolicyNodeCategory]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=MAX_POLICY_NODE_PAGE_SIZE)
    has_more: bool
    next_cursor: str | None = None
    items: list[PolicyNodeItem]


def _is_unsafe_metadata_character(character: str) -> bool:
    return unicodedata.category(character) in {"Cc", "Cf"}


def _is_unsafe_content_character(character: str) -> bool:
    category = unicodedata.category(character)
    return category == "Cf" or (category == "Cc" and character not in "\n\r\t")


def _is_unsafe_url_character(character: str) -> bool:
    return character == "\\" or unicodedata.category(character) in {"Cc", "Cf"}
