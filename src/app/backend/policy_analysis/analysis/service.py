"""Analysis service: task creation, status, and result aggregation."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from policy_analysis.analysis.agenda import AgendaScope, han_chars, scope_for_category
from policy_analysis.analysis.axes import (
    axis_definitions,
    count_subjects,
    per_thousand,
    rejected_axis_notes,
    score_axes,
    subject_definitions,
)
from policy_analysis.analysis.meeting_wording import compare_meetings
from policy_analysis.analysis.models import AnalysisTask
from policy_analysis.analysis.repository import AnalysisRepository, AnalysisRepositoryError
from policy_analysis.analysis.schemas import (
    AnalysisTaskLogItem,
    AnalysisTaskLogPage,
    AnalysisTaskPage,
    AnalysisTaskSummary,
    AxisDefinition,
    AxisValue,
    CreateAnalysisTaskResponse,
    DisappearedTerm,
    FirstUseTerm,
    MeetingAxes,
    MeetingBaseline,
    MeetingWordingResult,
    PolicyComparisonReport,
    PolicySentimentDetail,
    PolicySentimentFeed,
    PolicySentimentFeedItem,
    PolicySentimentPoint,
    PolicySentimentResult,
    RejectedAxis,
    SentimentAxesResult,
    SentimentCategory,
    SentimentCategoryRef,
    SentimentComparison,
    SentimentDeltaPoint,
    SentimentDeltaResult,
    SentimentKeywordCategory,
    SentimentKeywordDefaults,
    SentimentKeywordSettingsResult,
    SentimentModelInfo,
    SentimentSourceRef,
    SentimentTerm,
    SubjectDefinition,
    SubjectValue,
    WordFrequencyItem,
    WordFrequencyResult,
    WordRelationItem,
    WordRelationResult,
)
from policy_analysis.analysis.sentiment import (
    DEVELOPMENT_KEYWORDS,
    LABEL_THRESHOLD,
    MODEL_DESCRIPTION,
    MODEL_NAME,
    MODEL_VERSION,
    SECURITY_KEYWORDS,
    analyze_sentiment,
    unscored_sentiment,
)
from policy_analysis.analysis.vocabulary import term_lifecycle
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

    def sentiment_keyword_settings(self) -> SentimentKeywordSettingsResult:
        categories = self.repository.all_policy_categories()
        settings = self.repository.sentiment_keyword_settings()
        return SentimentKeywordSettingsResult(
            defaults=SentimentKeywordDefaults(
                development_keywords=list(DEVELOPMENT_KEYWORDS),
                security_keywords=list(SECURITY_KEYWORDS),
            ),
            categories=[self._keyword_category(row, settings.get(int(row["id"]))) for row in categories],
        )

    def update_sentiment_keyword_settings(
        self,
        category_id: int,
        development_keywords: list[str],
        security_keywords: list[str],
        *,
        updated_by: int | None,
    ) -> SentimentKeywordCategory:
        category = next(
            (row for row in self.repository.all_policy_categories() if int(row["id"]) == category_id),
            None,
        )
        if category is None:
            raise APIError(status_code=404, code="POLICY_CATEGORY_NOT_FOUND", message="政策类别不存在。")
        development = _normalize_keywords(development_keywords)
        security = _normalize_keywords(security_keywords)
        if not development and not security:
            raise APIError(
                status_code=400,
                code="SENTIMENT_KEYWORDS_EMPTY",
                message="发展关键词和安全关键词不能同时为空。",
            )
        self.repository.upsert_sentiment_keyword_setting(
            category_id=category_id,
            development_keywords=development,
            security_keywords=security,
            updated_by=updated_by,
            now=self._now(),
        )
        refreshed = next(
            (row for row in self.repository.all_policy_categories() if int(row["id"]) == category_id),
            None,
        )
        if refreshed is None:  # pragma: no cover - category cannot disappear mid-request
            raise APIError(status_code=404, code="POLICY_CATEGORY_NOT_FOUND", message="政策类别不存在。")
        settings = self.repository.sentiment_keyword_settings()
        return self._keyword_category(refreshed, settings.get(category_id))

    def reset_sentiment_keyword_settings(self, category_id: int) -> SentimentKeywordCategory:
        category = next(
            (row for row in self.repository.all_policy_categories() if int(row["id"]) == category_id),
            None,
        )
        if category is None:
            raise APIError(status_code=404, code="POLICY_CATEGORY_NOT_FOUND", message="政策类别不存在。")
        self.repository.delete_sentiment_keyword_setting(category_id)
        refreshed = next(
            (row for row in self.repository.all_policy_categories() if int(row["id"]) == category_id),
            None,
        )
        if refreshed is None:  # pragma: no cover - category cannot disappear mid-request
            raise APIError(status_code=404, code="POLICY_CATEGORY_NOT_FOUND", message="政策类别不存在。")
        return self._keyword_category(refreshed, None)

    def _keyword_category(self, row, setting) -> SentimentKeywordCategory:
        if setting is None:
            development = list(DEVELOPMENT_KEYWORDS)
            security = list(SECURITY_KEYWORDS)
            updated_at = None
        else:
            development = _json_keywords(setting.development_keywords_json)
            security = _json_keywords(setting.security_keywords_json)
            updated_at = setting.updated_at
        return SentimentKeywordCategory(
            id=int(row["id"]),
            code=str(row["code"]),
            name=str(row["name"]),
            policy_count=int(row["policy_count"]),
            keyword_config_version=int(row["keyword_config_version"]),
            is_customized=setting is not None,
            development_keywords=development,
            security_keywords=security,
            updated_at=updated_at,
        )

    def _keywords_for_category(
        self,
        category_id: int,
    ) -> tuple[tuple[str, ...] | None, tuple[str, ...] | None]:
        setting = self.repository.sentiment_keyword_settings().get(category_id)
        if setting is None:
            return None, None
        return (
            tuple(_json_keywords(setting.development_keywords_json)),
            tuple(_json_keywords(setting.security_keywords_json)),
        )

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
        settings = self.repository.sentiment_keyword_settings()
        items = []
        for policy, source, category in rows:
            setting = settings.get(category.id)
            if setting is None:
                development_keywords, security_keywords = None, None
            else:
                development_keywords = tuple(_json_keywords(setting.development_keywords_json))
                security_keywords = tuple(_json_keywords(setting.security_keywords_json))
            result, agenda = _score_with_agenda(
                policy.title,
                policy.content_text,
                category.code,
                development_keywords,
                security_keywords,
            )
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
                    keyword_config_version=category.sentiment_keyword_version,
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
                        keyword_source="category" if setting is not None else "default",
                        agenda_kind=agenda.kind,
                        agenda_label=agenda.label,
                        agenda_note=agenda.reason,
                        scored=agenda.scored,
                    ),
                )
            )
        categories = [
            SentimentCategory(
                id=int(row["id"]),
                code=str(row["code"]),
                name=str(row["name"]),
                policy_count=int(row["policy_count"]),
                keyword_config_version=int(row["keyword_config_version"]),
            )
            for row in self.repository.sentiment_categories()
        ]
        return PolicySentimentFeed(
            generated_at=self._now(),
            keyword_config_version=_keyword_config_version(categories),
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

    def meeting_wording(self, policy_id: int | None, comparison: MeetingBaseline) -> MeetingWordingResult:
        category = next(
            (row for row in self.repository.sentiment_categories() if row["code"] == "politburo_meeting"),
            None,
        )
        policies = self.repository.sentiment_policies(int(category["id"])) if category else []
        result = compare_meetings(policies, policy_id, comparison)
        if result is None:
            raise APIError(
                status_code=404,
                code="ECONOMIC_MEETING_NOT_FOUND",
                message="未找到可用于对照的政治局经济会议。",
            )
        return result

    def policy_sentiment(self, category_id: int | None) -> PolicySentimentResult:
        categories = [
            SentimentCategory(
                id=int(row["id"]),
                code=str(row["code"]),
                name=str(row["name"]),
                policy_count=int(row["policy_count"]),
                keyword_config_version=int(row["keyword_config_version"]),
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
            development_keywords, security_keywords = self._keywords_for_category(selected.id)
            for policy in self.repository.sentiment_policies(selected.id):
                result, agenda = _score_with_agenda(
                    policy.title,
                    policy.content_text,
                    selected.code,
                    development_keywords,
                    security_keywords,
                )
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
                        agenda_kind=agenda.kind,
                        agenda_label=agenda.label,
                        scored=agenda.scored,
                    )
                )
            items.sort(key=lambda item: (item.occurred_on, item.policy_id))
        return PolicySentimentResult(
            categories=categories,
            category=selected,
            items=items,
            total=len(items),
        )

    def sentiment_deltas(
        self, category_id: int | None, comparison: SentimentComparison
    ) -> SentimentDeltaResult:
        """Score change against a baseline, plus the words that went silent."""
        categories, selected = self._sentiment_category(category_id)

        model = SentimentModelInfo(
            name=MODEL_NAME,
            version=MODEL_VERSION,
            score_min=-100,
            score_max=100,
            threshold=LABEL_THRESHOLD,
            description=MODEL_DESCRIPTION,
        )
        if selected is None:
            return SentimentDeltaResult(
                category=None, comparison=comparison, model=model, excluded=0, items=[]
            )

        development_keywords, security_keywords = self._keywords_for_category(selected.id)
        scored, excluded = self._scored_meetings(selected)

        if not scored:
            return SentimentDeltaResult(
                category=selected, comparison=comparison, model=model, excluded=excluded, items=[]
            )

        texts = [policy.content_text for policy, _ in scored]
        days = [_meeting_day(policy) for policy, _ in scored]
        scores = [
            analyze_sentiment(
                policy.title,
                scope.text,
                development_keywords=development_keywords,
                security_keywords=security_keywords,
            )
            for policy, scope in scored
        ]

        items: list[SentimentDeltaPoint] = []
        for index, (policy, _scope) in enumerate(scored):
            baseline_index = _baseline_for(index, days, comparison)
            current = scores[index]
            if baseline_index is None:
                baseline = None
                delta = None
                development_delta = None
                security_delta = None
                disappeared: list[DisappearedTerm] = []
                first_use: list[FirstUseTerm] = []
            else:
                baseline = scored[baseline_index][0]
                baseline_score = scores[baseline_index]
                delta = round(current.score - baseline_score.score, 1)
                development_delta = current.development_count - baseline_score.development_count
                security_delta = current.security_count - baseline_score.security_count
                appeared, silenced = term_lifecycle(
                    texts[index],
                    texts[:index],
                    texts[baseline_index],
                )
                disappeared = [
                    DisappearedTerm(
                        term=item["term"],
                        topic=item["topic"],
                        baseline_count=item["baseline"],
                        consecutive_before=item["consecutive_before"],
                    )
                    for item in silenced
                ]
                first_use = [
                    FirstUseTerm(term=item["term"], topic=item["topic"], count=item["current"])
                    for item in appeared
                ]

            items.append(
                SentimentDeltaPoint(
                    policy_id=policy.id,
                    title=policy.title,
                    occurred_on=days[index],
                    score=current.score,
                    label=current.label,
                    baseline_policy_id=None if baseline is None else baseline.id,
                    baseline_occurred_on=None if baseline is None else _meeting_day(baseline),
                    baseline_score=None if baseline is None else scores[baseline_index].score,
                    delta=delta,
                    development_delta=development_delta,
                    security_delta=security_delta,
                    disappeared=disappeared,
                    first_use=first_use,
                )
            )

        return SentimentDeltaResult(
            category=selected,
            comparison=comparison,
            model=model,
            excluded=excluded,
            items=items,
        )

    def _sentiment_category(
        self, category_id: int | None
    ) -> tuple[list[SentimentCategory], SentimentCategory | None]:
        categories = [
            SentimentCategory(
                id=int(row["id"]),
                code=str(row["code"]),
                name=str(row["name"]),
                policy_count=int(row["policy_count"]),
                keyword_config_version=int(row["keyword_config_version"]),
            )
            for row in self.repository.sentiment_categories()
        ]
        if category_id is None:
            return categories, (categories[0] if categories else None)
        selected = next((category for category in categories if category.id == category_id), None)
        if selected is None:
            raise APIError(
                status_code=404,
                code="POLICY_CATEGORY_NOT_FOUND",
                message="政策类别不存在或暂无可分析政策。",
            )
        return categories, selected

    def _scored_meetings(self, category: SentimentCategory) -> tuple[list[tuple[object, object]], int]:
        """Return ``[(policy, agenda_scope)]`` chronologically, plus excluded count."""
        policies = sorted(self.repository.sentiment_policies(category.id), key=lambda policy: policy.id)
        policies.sort(key=lambda policy: (_meeting_day(policy), policy.id))
        scored: list[tuple[object, object]] = []
        excluded = 0
        for policy in policies:
            scope = scope_for_category(category.code, policy.content_text)
            if not scope.scored:
                excluded += 1
                continue
            scored.append((policy, scope))
        return scored, excluded

    def sentiment_axes(self, category_id: int | None, comparison: SentimentComparison) -> SentimentAxesResult:
        """Per-meeting dial positions plus a subject mention ledger."""
        _categories, selected = self._sentiment_category(category_id)
        if selected is None:
            return SentimentAxesResult(
                category=None,
                comparison=comparison,
                axes=[],
                subjects=[],
                rejected_axes=[],
                excluded=0,
                items=[],
            )

        scored, excluded = self._scored_meetings(selected)
        days = [_meeting_day(policy) for policy, _scope in scored]
        axis_scores = [score_axes(scope.text) for _policy, scope in scored]
        subject_counts = [count_subjects(scope.text) for _policy, scope in scored]
        texts = [scope.text for _policy, scope in scored]

        items: list[MeetingAxes] = []
        for index, (policy, scope) in enumerate(scored):
            baseline_index = _baseline_for(index, days, comparison)
            axes: list[AxisValue] = []
            for position, current_axis in enumerate(axis_scores[index]):
                baseline_axis = axis_scores[baseline_index][position] if baseline_index is not None else None
                baseline_score = None if baseline_axis is None else baseline_axis.score
                delta = (
                    round(current_axis.score - baseline_score, 1)
                    if current_axis.score is not None and baseline_score is not None
                    else None
                )
                axes.append(
                    AxisValue(
                        key=current_axis.key,
                        left_count=current_axis.left_count,
                        right_count=current_axis.right_count,
                        score=current_axis.score,
                        baseline_score=baseline_score,
                        delta=delta,
                        left_terms=[
                            SentimentTerm(term=term, count=count) for term, count in current_axis.left_terms
                        ],
                        right_terms=[
                            SentimentTerm(term=term, count=count) for term, count in current_axis.right_terms
                        ],
                    )
                )

            subjects: list[SubjectValue] = []
            for position, current_subject in enumerate(subject_counts[index]):
                baseline_subject = (
                    subject_counts[baseline_index][position] if baseline_index is not None else None
                )
                current_rate = per_thousand(current_subject.count, texts[index])
                baseline_rate = (
                    None
                    if baseline_index is None or baseline_subject is None
                    else per_thousand(baseline_subject.count, texts[baseline_index])
                )
                subjects.append(
                    SubjectValue(
                        key=current_subject.key,
                        count=current_subject.count,
                        per_thousand=current_rate,
                        baseline_count=None if baseline_subject is None else baseline_subject.count,
                        baseline_per_thousand=baseline_rate,
                        delta_per_thousand=(
                            None if baseline_rate is None else round(current_rate - baseline_rate, 2)
                        ),
                        terms=[
                            SentimentTerm(term=term, count=count) for term, count in current_subject.terms
                        ],
                    )
                )

            items.append(
                MeetingAxes(
                    policy_id=policy.id,
                    title=policy.title,
                    occurred_on=days[index],
                    han_chars=han_chars(scope.text),
                    baseline_policy_id=(None if baseline_index is None else scored[baseline_index][0].id),
                    baseline_occurred_on=None if baseline_index is None else days[baseline_index],
                    axes=axes,
                    subjects=subjects,
                )
            )

        return SentimentAxesResult(
            category=selected,
            comparison=comparison,
            axes=[
                AxisDefinition(
                    key=axis.key,
                    name=axis.name,
                    left_label=axis.left_label,
                    right_label=axis.right_label,
                    description=axis.description,
                )
                for axis in axis_definitions()
            ],
            subjects=[
                SubjectDefinition(key=subject.key, name=subject.name, description=subject.description)
                for subject in subject_definitions()
            ],
            rejected_axes=[
                RejectedAxis(key=item["key"], name=item["name"], reason=item["reason"])
                for item in rejected_axis_notes()
            ],
            excluded=excluded,
            items=items,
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


def _keyword_config_version(categories: list[SentimentCategory]) -> str:
    payload = {
        "model_version": MODEL_VERSION,
        "defaults": {
            "development": list(DEVELOPMENT_KEYWORDS),
            "security": list(SECURITY_KEYWORDS),
        },
        "categories": [[category.id, category.keyword_config_version] for category in categories],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()[:16]


def _normalize_keywords(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        keyword = value.strip()
        if keyword and keyword not in result:
            result.append(keyword)
    return result


def _json_keywords(raw: str) -> list[str]:
    value = json.loads(raw)
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError("SENTIMENT_KEYWORDS_INVALID")
    return value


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


def _score_with_agenda(
    title: str,
    content: str,
    category_code: str,
    development_keywords: tuple[str, ...] | None,
    security_keywords: tuple[str, ...] | None,
) -> tuple[object, AgendaScope]:
    """Score only the economic agenda; out-of-scope meetings are not scored."""
    scope = scope_for_category(category_code, content)
    if not scope.scored:
        return unscored_sentiment(), scope
    return (
        analyze_sentiment(
            title,
            scope.text,
            development_keywords=development_keywords,
            security_keywords=security_keywords,
        ),
        scope,
    )


def _meeting_day(policy) -> date:
    return policy.occurred_on or policy.published_at.astimezone(ZoneInfo("Asia/Shanghai")).date()


def _baseline_for(index: int, days: list[date], comparison: SentimentComparison) -> int | None:
    """Return the index of the baseline meeting, or None.

    ``year_over_year`` needs the same calendar month a year earlier; ``previous``
    takes the immediately preceding scored meeting.
    """
    day = days[index]
    for candidate in range(index - 1, -1, -1):
        other = days[candidate]
        if comparison == "previous":
            return candidate
        if other.year == day.year - 1 and other.month == day.month:
            return candidate
    return None
