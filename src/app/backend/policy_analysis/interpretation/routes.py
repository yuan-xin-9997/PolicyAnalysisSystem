"""Meeting interpretation API (Politburo, Central Economic Work Conference)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request

from policy_analysis.analysis.repository import AnalysisRepositoryError
from policy_analysis.auth.permissions import PageCode, require_admin_csrf, require_page, require_page_csrf
from policy_analysis.auth.service import PublicUser
from policy_analysis.core.errors import APIError
from policy_analysis.interpretation.repository import InterpretationRepositoryError
from policy_analysis.interpretation.schemas import (
    CreateInterpretationRequest,
    CreateInterpretationResponse,
    InterpretationDetail,
    InterpretationSummaryList,
    MeetingOptionList,
    PredictionItem,
    PredictionReviewRequest,
    PredictionStats,
    ScanRequest,
    ScanResponse,
)
from policy_analysis.interpretation.service import InterpretationService

router = APIRouter(prefix="/api/v1/analysis/politburo", tags=["politburo-interpretation"])

PositiveIdPath = Annotated[int, Path(ge=1)]
require_analysis_page = require_page(PageCode.ANALYSIS)
require_analysis_page_csrf = require_page_csrf(PageCode.ANALYSIS)


def get_service(request: Request) -> InterpretationService:
    sessions = request.app.state.database_sessions
    if sessions is None:
        raise APIError(status_code=503, code="DATABASE_UNAVAILABLE", message="数据库暂时不可用。")
    settings = request.app.state.settings
    return InterpretationService(sessions, llm=settings.llm if settings else None)


def _submit(request: Request) -> None:
    worker = getattr(request.app.state, "analysis_worker", None)
    if worker is not None and worker.can_run_tasks:
        worker.submit_next()


@router.get("/meetings", response_model=MeetingOptionList)
def list_meetings(
    series: Annotated[Literal["politburo", "cewc"] | None, Query()] = None,
    _user: PublicUser = Depends(require_analysis_page),
    service: InterpretationService = Depends(get_service),
) -> MeetingOptionList:
    return MeetingOptionList(items=service.meeting_options(series=series))


@router.get("/interpretations", response_model=InterpretationSummaryList)
def list_interpretations(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    _user: PublicUser = Depends(require_analysis_page),
    service: InterpretationService = Depends(get_service),
) -> InterpretationSummaryList:
    return InterpretationSummaryList(items=service.repository.list_summaries(limit=limit))


@router.get("/interpretations/{task_id}", response_model=InterpretationDetail)
def get_interpretation(
    task_id: PositiveIdPath,
    _user: PublicUser = Depends(require_analysis_page),
    service: InterpretationService = Depends(get_service),
) -> InterpretationDetail:
    detail = service.repository.get_detail(task_id=task_id)
    if detail is None:
        raise APIError(status_code=404, code="INTERPRETATION_NOT_FOUND", message="该任务尚无解读结果。")
    return InterpretationDetail(**detail)


@router.get("/policies/{policy_id}/interpretation", response_model=InterpretationDetail)
def get_interpretation_by_policy(
    policy_id: PositiveIdPath,
    _user: PublicUser = Depends(require_analysis_page),
    service: InterpretationService = Depends(get_service),
) -> InterpretationDetail:
    detail = service.repository.get_detail(policy_id=policy_id)
    if detail is None:
        raise APIError(status_code=404, code="INTERPRETATION_NOT_FOUND", message="该会议尚未解读。")
    return InterpretationDetail(**detail)


@router.post("/interpretations", response_model=CreateInterpretationResponse)
def create_interpretation(
    request: Request,
    body: CreateInterpretationRequest,
    user: PublicUser = Depends(require_analysis_page_csrf),
    service: InterpretationService = Depends(get_service),
) -> CreateInterpretationResponse:
    try:
        task_id = service.create_task(body.policy_id, requested_by=user.id)
    except AnalysisRepositoryError as error:
        status = 404 if error.code in {"POLICY_NOT_FOUND", "POLICY_NOT_INTERPRETABLE_MEETING"} else 400
        raise APIError(status_code=status, code=error.code, message=str(error)) from None
    _submit(request)
    return CreateInterpretationResponse(task_id=task_id, status="pending")


@router.post("/scan", response_model=ScanResponse)
def scan_uninterpreted(
    request: Request,
    body: ScanRequest,
    user: PublicUser = Depends(require_admin_csrf),
    service: InterpretationService = Depends(get_service),
) -> ScanResponse:
    pending = service.uninterpreted_meetings(limit=body.limit)
    task_ids = service.scan_and_enqueue(limit=body.limit, requested_by=user.id)
    _submit(request)
    return ScanResponse(task_ids=task_ids, skipped=max(0, len(pending) - len(task_ids)))


def _prediction(item: dict[str, Any]) -> PredictionItem:
    return PredictionItem(**item)


@router.get("/predictions", response_model=list[PredictionItem])
def list_predictions(
    include_reviewed: Annotated[bool, Query()] = True,
    _user: PublicUser = Depends(require_analysis_page),
    service: InterpretationService = Depends(get_service),
) -> list[PredictionItem]:
    return [_prediction(item) for item in service.repository.predictions(include_reviewed=include_reviewed)]


@router.get("/predictions/stats", response_model=PredictionStats)
def prediction_stats(
    _user: PublicUser = Depends(require_analysis_page),
    service: InterpretationService = Depends(get_service),
) -> PredictionStats:
    return PredictionStats(**service.repository.stats())


@router.post("/predictions/{prediction_id}/review", response_model=PredictionItem)
def review_prediction(
    prediction_id: PositiveIdPath,
    body: PredictionReviewRequest,
    user: PublicUser = Depends(require_admin_csrf),
    service: InterpretationService = Depends(get_service),
) -> PredictionItem:
    try:
        record = service.repository.review(
            prediction_id,
            outcome=body.outcome,
            note=body.note,
            reviewed_by=user.id,
            now=datetime.now(UTC),
        )
    except InterpretationRepositoryError as error:
        status = 404 if error.code == "PREDICTION_NOT_FOUND" else 409
        raise APIError(status_code=status, code=error.code, message=str(error)) from None
    return _prediction(record)
