"""Analysis service: task creation, status, and result aggregation."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from policy_analysis.analysis.models import AnalysisTask
from policy_analysis.analysis.repository import AnalysisRepository, AnalysisRepositoryError
from policy_analysis.analysis.schemas import (
    AnalysisTaskLogItem,
    AnalysisTaskLogPage,
    AnalysisTaskPage,
    AnalysisTaskSummary,
    CreateAnalysisTaskResponse,
    PolicyComparisonReport,
    PolicySentimentDetail,
    PolicySentimentFeed,
    PolicySentimentFeedItem,
    PolicySentimentPoint,
    PolicySentimentResult,
    SentimentCategory,
    SentimentCategoryRef,
    SentimentModelInfo,
    SentimentSourceRef,
    SentimentTerm,
    WordFrequencyItem,
    WordFrequencyResult,
    WordRelationItem,
    WordRelationResult,
)
from policy_analysis.analysis.sentiment import MODEL_DESCRIPTION, MODEL_NAME, MODEL_VERSION, analyze_sentiment
from policy_analysis.core.errors import APIError


class AnalysisService:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = sessions
        self._now = now or (lambda: datetime.now(UTC))

    @property
    def repository(self) -> AnalysisRepository:
        return AnalysisRepository(self._sessions)

    def create_task(
        self, policy_ids: list[int], *, requested_by: int | None, task_type: str = "word_frequency"
    ) -> CreateAnalysisTaskResponse:
        try:
            task = self.repository.create_task(
                policy_ids, self._now(), requested_by=requested_by, task_type=task_type
            )
        except AnalysisRepositoryError as error:
            if error.code == "POLICY_NOT_FOUND":
                raise APIError(status_code=404, code="POLICY_NOT_FOUND", message="部分政策不存在。") from None
            raise APIError(status_code=400, code=error.code, message=str(error)) from None
        return CreateAnalysisTaskResponse(task_id=task.id, status=task.status)

    def policy_sentiment_feed(
        self,
        *,
        category_id: int | None,
        occurred_from: date | None,
        occurred_to: date | None,
        updated_since: datetime | None,
        page: int,
        page_size: int,
        order: str,
    ) -> PolicySentimentFeed:
        if occurred_from is not None and occurred_to is not None and occurred_from > occurred_to:
            raise APIError(
                status_code=400,
                code="INVALID_DATE_RANGE",
                message="occurred_from 不能晚于 occurred_to。",
            )
        normalized_updated_since = updated_since
        if normalized_updated_since is not None and normalized_updated_since.tzinfo is None:
            normalized_updated_since = normalized_updated_since.replace(tzinfo=UTC)
        rows, total = self.repository.sentiment_feed(
            category_id=category_id,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
            updated_since=normalized_updated_since,
            page=page,
            page_size=page_size,
            order=order,
        )
        items = []
        for policy, source, category in rows:
            result = analyze_sentiment(policy.title, policy.content_text)
            occurred_on = (
                policy.occurred_on or policy.published_at.astimezone(ZoneInfo("Asia/Shanghai")).date()
            )
            items.append(
                PolicySentimentFeedItem(
                    policy_id=policy.id,
                    title=policy.title,
                    publisher=policy.publisher,
                    canonical_url=policy.canonical_url,
                    occurred_on=occurred_on,
                    published_at=policy.published_at,
                    updated_at=policy.updated_at,
                    source=SentimentSourceRef(id=source.id, code=source.code, name=source.name),
                    category=SentimentCategoryRef(id=category.id, code=category.code, name=category.name),
                    sentiment=PolicySentimentDetail(
                        score=result.score,
                        label=result.label,
                        development_count=result.development_count,
                        security_count=result.security_count,
                        development_terms=[
                            SentimentTerm(term=term.term, count=term.count)
                            for term in result.development_terms
                        ],
                        security_terms=[
                            SentimentTerm(term=term.term, count=term.count) for term in result.security_terms
                        ],
                    ),
                )
            )
        categories = [
            SentimentCategory(
                id=int(row["id"]),
                code=str(row["code"]),
                name=str(row["name"]),
                policy_count=int(row["policy_count"]),
            )
            for row in self.repository.sentiment_categories()
        ]
        return PolicySentimentFeed(
            generated_at=self._now(),
            model=SentimentModelInfo(
                name=MODEL_NAME,
                version=MODEL_VERSION,
                score_min=-100,
                score_max=100,
                threshold=15.0,
                description=MODEL_DESCRIPTION,
            ),
            categories=categories,
            total=total,
            page=page,
            page_size=page_size,
            has_more=page * page_size < total,
            items=items,
        )

    def policy_sentiment(self, category_id: int | None) -> PolicySentimentResult:
        categories = [
            SentimentCategory(
                id=int(row["id"]),
                code=str(row["code"]),
                name=str(row["name"]),
                policy_count=int(row["policy_count"]),
            )
            for row in self.repository.sentiment_categories()
        ]
        if category_id is None:
            selected = categories[0] if categories else None
        else:
            selected = next((category for category in categories if category.id == category_id), None)
            if selected is None:
                raise APIError(
                    status_code=404,
                    code="POLICY_CATEGORY_NOT_FOUND",
                    message="政策类别不存在或暂无可分析政策。",
                )

        items: list[PolicySentimentPoint] = []
        if selected is not None:
            for policy in self.repository.sentiment_policies(selected.id):
                result = analyze_sentiment(policy.title, policy.content_text)
                occurred_on = (
                    policy.occurred_on or policy.published_at.astimezone(ZoneInfo("Asia/Shanghai")).date()
                )
                items.append(
                    PolicySentimentPoint(
                        policy_id=policy.id,
                        title=policy.title,
                        occurred_on=occurred_on.isoformat(),
                        published_at=policy.published_at,
                        score=result.score,
                        label=result.label,
                        development_count=result.development_count,
                        security_count=result.security_count,
                        development_terms=[
                            SentimentTerm(term=term.term, count=term.count)
                            for term in result.development_terms
                        ],
                        security_terms=[
                            SentimentTerm(term=term.term, count=term.count) for term in result.security_terms
                        ],
                    )
                )
            items.sort(key=lambda item: (item.occurred_on, item.policy_id))
        return PolicySentimentResult(
            categories=categories,
            category=selected,
            items=items,
            total=len(items),
        )

    def get_comparison_report(self, task_id: int) -> PolicyComparisonReport:
        task = self.repository.get(task_id)
        if task is None:
            raise APIError(status_code=404, code="ANALYSIS_TASK_NOT_FOUND", message="分析任务不存在。")
        if task.task_type != "policy_comparison":
            raise APIError(status_code=400, code="NOT_COMPARISON_TASK", message="该任务不是政策比对任务。")
        report = self.repository.get_comparison_report(task_id)
        if report is None:
            raise APIError(
                status_code=409,
                code="COMPARISON_REPORT_NOT_READY",
                message="政策比对报告尚未生成。",
            )
        return PolicyComparisonReport.model_validate(report)

    def get_task(self, task_id: int) -> AnalysisTaskSummary:
        task = self.repository.get(task_id)
        if task is None:
            raise APIError(status_code=404, code="ANALYSIS_TASK_NOT_FOUND", message="分析任务不存在。")
        return _task_to_summary(task)

    def list_tasks(self, *, page: int, page_size: int) -> AnalysisTaskPage:
        offset = (page - 1) * page_size
        tasks, total = self.repository.list_tasks(offset=offset, limit=page_size)
        return AnalysisTaskPage(
            items=[_task_to_summary(task) for task in tasks],
            total=total,
            page=page,
            page_size=page_size,
        )

    def list_words(
        self, task_id: int, *, top: int, sort_by: str, policy_id: int | None
    ) -> WordFrequencyResult:
        self._require_task(task_id)
        rows = self.repository.list_words(task_id, top=top, sort_by=sort_by, policy_id=policy_id)
        items = [
            WordFrequencyItem(
                word=row["word"],
                frequency=row["frequency"],
                tfidf=row["tfidf"],
                doc_count=row["doc_count"],
            )
            for row in rows
        ]
        return WordFrequencyResult(items=items, total=len(items))

    def list_relations(self, task_id: int, *, top: int) -> WordRelationResult:
        self._require_task(task_id)
        relations, nodes = self.repository.list_relations(task_id, top=top)
        return WordRelationResult(
            items=[WordRelationItem(word1=r.word1, word2=r.word2, co_count=r.co_count) for r in relations],
            nodes=nodes,
        )

    def list_logs(self, task_id: int, *, page: int, page_size: int) -> AnalysisTaskLogPage:
        self._require_task(task_id)
        offset = (page - 1) * page_size
        logs, total = self.repository.list_logs(task_id, offset=offset, limit=page_size)
        return AnalysisTaskLogPage(
            items=[
                AnalysisTaskLogItem(
                    id=log.id,
                    level=log.level,
                    message=log.message,
                    context=json.loads(log.context_json),
                    created_at=log.created_at,
                )
                for log in logs
            ],
            total=total,
            page=page,
            page_size=page_size,
        )

    def _require_task(self, task_id: int) -> None:
        if self.repository.get(task_id) is None:
            raise APIError(status_code=404, code="ANALYSIS_TASK_NOT_FOUND", message="分析任务不存在。")


def _task_to_summary(task: AnalysisTask) -> AnalysisTaskSummary:
    return AnalysisTaskSummary(
        id=task.id,
        task_type=task.task_type,
        status=task.status,
        policy_count=task.policy_count,
        requested_by=task.requested_by,
        started_at=task.started_at,
        finished_at=task.finished_at,
        error_summary=task.error_summary,
        created_at=task.created_at,
    )


__all__ = ["AnalysisService"]
