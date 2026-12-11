"""Request and response models for Politburo meeting interpretation."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_SCAN_LIMIT = 20


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class CreateInterpretationRequest(StrictModel):
    policy_id: Annotated[int, Field(strict=True, ge=1)]


class CreateInterpretationResponse(StrictModel):
    task_id: int = Field(ge=1)
    status: str


class ScanRequest(StrictModel):
    limit: Annotated[int, Field(strict=True, ge=1, le=MAX_SCAN_LIMIT)] = 10


class ScanResponse(StrictModel):
    task_ids: list[int]
    skipped: int


class MeetingOption(StrictModel):
    policy_id: int
    title: str
    occurred_on: date
    series: Literal["politburo", "cewc"] = "politburo"
    series_label: str = "中共中央政治局会议"
    meeting_type: str
    agenda_kind: str
    han_chars: int
    canonical_url: str
    interpreted: bool
    llm_status: Literal["disabled", "succeeded", "failed"] | None = None
    upgradeable: bool = False


class MeetingOptionList(StrictModel):
    items: list[MeetingOption]


class PredictionItem(StrictModel):
    id: int
    interpretation_id: int
    claim: str
    confidence: Literal["low", "medium", "high"]
    verify_indicator: str
    verify_by: date
    falsified_if: str
    outcome: Literal["hit", "miss", "unclear"] | None
    reviewed_at: datetime | None
    reviewed_by: int | None
    review_note: str | None
    overdue: bool


class PredictionReviewRequest(StrictModel):
    outcome: Literal["hit", "miss", "unclear"]
    note: Annotated[str, Field(max_length=1000)] | None = None


class ConfidenceBucket(StrictModel):
    hit: int = 0
    miss: int = 0
    unclear: int = 0
    total: int = 0
    hit_rate: float | None = None


class PredictionStats(StrictModel):
    total: int
    reviewed: int
    pending: int
    overdue: int
    by_confidence: dict[str, ConfidenceBucket]


class InterpretationDetail(StrictModel):
    interpretation_id: int
    task_id: int
    policy_id: int
    baseline_policy_id: int | None
    meeting_type: str
    agenda_kind: str
    lexicon_version: int
    llm_status: Literal["disabled", "succeeded", "failed"]
    llm_model: str | None
    created_at: datetime
    diff: dict[str, Any]
    narrative: dict[str, Any] | None
    guard: dict[str, Any]
    predictions: list[PredictionItem]


class InterpretationSummary(StrictModel):
    interpretation_id: int
    task_id: int
    policy_id: int
    meeting_type: str
    agenda_kind: str
    llm_status: Literal["disabled", "succeeded", "failed"]
    created_at: datetime


class InterpretationSummaryList(StrictModel):
    items: list[InterpretationSummary]
