"""Request and response models for the policy analysis API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_POLICY_IDS = 100
MAX_TOP_WORDS = 500
MAX_ANALYSIS_PAGE = 1_000_000
MAX_ANALYSIS_PAGE_SIZE = 100


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CreateAnalysisTaskRequest(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    policy_ids: list[Annotated[int, Field(strict=True, ge=1)]] = Field(
        min_length=1, max_length=MAX_POLICY_IDS
    )


class CreateComparisonTaskRequest(StrictModel):
    policy_ids: list[Annotated[int, Field(strict=True, ge=1)]] = Field(
        min_length=2, max_length=MAX_POLICY_IDS
    )


class CreateAnalysisTaskResponse(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    task_id: int = Field(ge=1)
    status: str


class AnalysisTaskSummary(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int
    task_type: str
    status: str
    policy_count: int = Field(ge=0)
    requested_by: int | None
    started_at: datetime | None
    finished_at: datetime | None
    error_summary: str | None
    created_at: datetime


class AnalysisTaskPage(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    items: list[AnalysisTaskSummary]
    total: int = Field(ge=0)
    page: int = Field(ge=1, le=MAX_ANALYSIS_PAGE)
    page_size: int = Field(ge=1, le=MAX_ANALYSIS_PAGE_SIZE)


class WordFrequencyItem(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    word: str
    frequency: int = Field(ge=0)
    tfidf: float = Field(ge=0)
    doc_count: int = Field(ge=0)


class WordFrequencyResult(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    items: list[WordFrequencyItem]
    total: int = Field(ge=0)


class WordRelationItem(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    word1: str
    word2: str
    co_count: int = Field(ge=0)


class WordRelationResult(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    items: list[WordRelationItem]
    nodes: list[str]


class SentimentCategory(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int = Field(ge=1)
    code: str
    name: str
    policy_count: int = Field(ge=0)
    keyword_config_version: int = Field(ge=0)


class SentimentTerm(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    term: str
    count: int = Field(ge=1)


class PolicySentimentPoint(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    policy_id: int = Field(ge=1)
    title: str
    occurred_on: str
    published_at: datetime
    score: float = Field(ge=-100, le=100)
    label: str
    development_count: int = Field(ge=0)
    security_count: int = Field(ge=0)
    development_terms: list[SentimentTerm]
    security_terms: list[SentimentTerm]
    agenda_kind: Literal["economic", "non_economic", "unspecified"]
    agenda_label: str
    scored: bool = Field(
        description="false 表示该政策不含可计分的经济议程，score 恒为 0，不应绘入发展↔安全轴"
    )


class SentimentSourceRef(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int = Field(ge=1)
    code: str
    name: str


class SentimentCategoryRef(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int = Field(ge=1)
    code: str
    name: str


class PolicySentimentDetail(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    score: float = Field(ge=-100, le=100)
    label: str
    development_count: int = Field(ge=0)
    security_count: int = Field(ge=0)
    development_terms: list[SentimentTerm]
    security_terms: list[SentimentTerm]
    keyword_source: str
    agenda_kind: Literal["economic", "non_economic", "unspecified"]
    agenda_label: str
    agenda_note: str
    scored: bool


class SentimentKeywordDefaults(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    development_keywords: list[str]
    security_keywords: list[str]


class SentimentKeywordCategory(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int = Field(ge=1)
    code: str
    name: str
    policy_count: int = Field(ge=0)
    keyword_config_version: int = Field(ge=0)
    is_customized: bool
    development_keywords: list[str]
    security_keywords: list[str]
    updated_at: datetime | None


class SentimentKeywordSettingsResult(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    defaults: SentimentKeywordDefaults
    categories: list[SentimentKeywordCategory]


Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class SentimentKeywordUpdateRequest(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    development_keywords: list[Keyword] = Field(max_length=200)
    security_keywords: list[Keyword] = Field(max_length=200)


class SentimentModelInfo(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    name: str
    version: int = Field(ge=1)
    score_min: int
    score_max: int
    threshold: float = Field(ge=0)
    description: str


class PolicySentimentFeedItem(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    policy_id: int = Field(ge=1)
    title: str
    publisher: str
    canonical_url: str
    occurred_on: date
    published_at: datetime
    updated_at: datetime
    source: SentimentSourceRef
    category: SentimentCategoryRef
    keyword_config_version: int = Field(ge=0)
    sentiment: PolicySentimentDetail


class PolicySentimentFeed(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    generated_at: datetime
    keyword_config_version: str
    model: SentimentModelInfo
    categories: list[SentimentCategory]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    has_more: bool
    items: list[PolicySentimentFeedItem]


class PolicySentimentResult(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    categories: list[SentimentCategory]
    category: SentimentCategory | None
    items: list[PolicySentimentPoint]
    total: int = Field(ge=0)


SentimentComparison = Literal["year_over_year", "previous"]


class DisappearedTerm(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    term: str
    topic: str
    baseline_count: int = Field(ge=0)
    consecutive_before: int = Field(
        ge=0,
        description="本次之前连续多少场会议用过该词；0 表示只在基准那一场用过",
    )


class FirstUseTerm(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    term: str
    topic: str
    count: int = Field(ge=1)


class SentimentDeltaPoint(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    policy_id: int = Field(ge=1)
    title: str
    occurred_on: date
    score: float = Field(ge=-100, le=100)
    label: str
    baseline_policy_id: int | None
    baseline_occurred_on: date | None
    baseline_score: float | None
    delta: float | None
    development_delta: int | None
    security_delta: int | None
    disappeared: list[DisappearedTerm]
    first_use: list[FirstUseTerm]


class SentimentDeltaResult(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    category: SentimentCategory | None
    comparison: SentimentComparison
    model: SentimentModelInfo
    excluded: int = Field(ge=0, description="该类别中因不含经济议程而未计入差分轴的会议数")
    items: list[SentimentDeltaPoint]


class AxisDefinition(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    key: str
    name: str
    left_label: str
    right_label: str
    description: str


class SubjectDefinition(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    key: str
    name: str
    description: str


class RejectedAxis(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    key: str
    name: str
    reason: str


class AxisValue(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    key: str
    left_count: int = Field(ge=0)
    right_count: int = Field(ge=0)
    score: float | None = Field(
        default=None,
        description="-100..100；命中数不足时为空，表示证据不足，不给出刻度",
    )
    baseline_score: float | None
    delta: float | None
    left_terms: list[SentimentTerm]
    right_terms: list[SentimentTerm]


class SubjectValue(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    key: str
    count: int = Field(ge=0)
    per_thousand: float = Field(ge=0)
    baseline_count: int | None
    baseline_per_thousand: float | None
    delta_per_thousand: float | None
    terms: list[SentimentTerm]


class MeetingAxes(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    policy_id: int = Field(ge=1)
    title: str
    occurred_on: date
    han_chars: int = Field(ge=0)
    baseline_policy_id: int | None
    baseline_occurred_on: date | None
    axes: list[AxisValue]
    subjects: list[SubjectValue]


class SentimentAxesResult(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    category: SentimentCategory | None
    comparison: SentimentComparison
    axes: list[AxisDefinition]
    subjects: list[SubjectDefinition]
    rejected_axes: list[RejectedAxis]
    excluded: int = Field(ge=0, description="因不含经济议程而未参与计算的会议数")
    items: list[MeetingAxes]


MeetingBaseline = Literal["year_over_year", "previous"]


class EconomicMeetingRef(StrictModel):
    policy_id: int
    title: str
    canonical_url: str
    occurred_on: date
    slot: Literal["regular", "extra"]
    han_chars: int


class WordingFrequency(StrictModel):
    count: int
    per_thousand: float


class WordingTermChange(StrictModel):
    term: str
    current: WordingFrequency
    baseline: WordingFrequency
    delta_per_thousand: float


class WordingQuotePart(StrictModel):
    text: str
    changed: bool


class WordingEvidence(StrictModel):
    subject: str
    current: list[WordingQuotePart]
    baseline: list[WordingQuotePart]


class WordingTopicChange(StrictModel):
    key: str
    name: str
    current: WordingFrequency
    baseline: WordingFrequency
    delta_per_thousand: float
    terms: list[WordingTermChange]
    evidence: WordingEvidence | None


class MeetingWordingResult(StrictModel):
    lexicon_version: int
    comparison: MeetingBaseline
    status: Literal["ready", "no_meetings", "missing_baseline", "insufficient_text"]
    meetings: list[EconomicMeetingRef]
    current: EconomicMeetingRef | None
    baseline: EconomicMeetingRef | None
    topics: list[WordingTopicChange]


class AnalysisTaskLogItem(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: int
    level: str
    message: str
    context: dict[str, object]
    created_at: datetime


class AnalysisTaskLogPage(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    items: list[AnalysisTaskLogItem]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)


class ComparisonPolicyItem(StrictModel):
    id: int = Field(ge=1)
    title: str
    publisher: str
    published_at: str
    top_keywords: list[str]


class PolicyPairDifference(StrictModel):
    left_policy_id: int = Field(ge=1)
    right_policy_id: int = Field(ge=1)
    similarity: float = Field(ge=0, le=1)
    shared_keywords: list[str]
    left_only_keywords: list[str]
    right_only_keywords: list[str]


class PolicyComparisonReport(StrictModel):
    task_id: int = Field(ge=1)
    summary: str
    common_keywords: list[str]
    policies: list[ComparisonPolicyItem]
    pair_differences: list[PolicyPairDifference]


BoundedWord = Annotated[str, StringConstraints(min_length=1, max_length=128)]
