"""Deterministic word-level sentiment scoring for policy text.

The model is intentionally transparent: it counts two curated vocabularies
(development and security) and places a policy on a -100..100 axis. It is not
an LLM judgment and does not attempt to infer intent beyond the words present.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

DEVELOPMENT_KEYWORDS: tuple[str, ...] = (
    "发展",
    "经济",
    "市场",
    "资本",
    "投资",
    "科技",
    "创新",
    "改革",
    "增长",
    "产业",
    "金融",
    "消费",
    "就业",
    "民营",
    "开放",
    "融资",
    "上市",
    "证券",
    "基金",
    "保险",
    "银行",
    "企业",
    "项目",
    "需求",
    "贸易",
    "外资",
    "营商",
    "创业",
    "数字化",
    "智能",
    "绿色",
    "转型",
    "升级",
    "效率",
    "质量",
    "活力",
    "竞争力",
    "新质生产力",
    "稳增长",
    "扩大内需",
    "提振消费",
    "扩大有效投资",
    "稳定预期",
    "稳外贸",
    "稳外资",
    "统一大市场",
    "高水平开放",
    "专精特新",
    "止跌回稳",
    "挑大梁",
)

SECURITY_KEYWORDS: tuple[str, ...] = (
    "安全",
    "风险",
    "防范",
    "化解",
    "监管",
    "底线",
    "防控",
    "隐患",
    "应急",
    "救灾",
    "防汛",
    "抗旱",
    "维稳",
    "处置",
    "打击",
    "违法",
    "犯罪",
    "腐败",
    "纪律",
    "巡视",
    "问责",
    "事故",
    "救援",
    "抢险",
    "灾害",
    "防护",
    "监测",
    "预警",
    "排查",
    "整治",
    "执法",
    "司法",
    "系统性风险",
    "风险外溢",
    "风险隐患",
    "存量风险",
    "增量风险",
    "地方债务",
    "隐性债务",
    "金融稳定",
    "社会稳定",
    "社会大局稳定",
    "安全生产",
    "保交房",
)

SENTIMENT_DEVELOPMENT = "发展"
SENTIMENT_SECURITY = "安全"
SENTIMENT_BALANCED = "均衡"
# Meetings whose communique carries no economic agenda are kept off the axis
# entirely rather than being scored on unrelated wording.
SENTIMENT_UNSCORED = "非经济"
MODEL_NAME = "development-security-word"
MODEL_VERSION = 3
MODEL_DESCRIPTION = (
    "按政策标题与正文统计发展类和安全类词频；默认词表优先匹配较长短语，同一处文字只计一次，"
    "得分=(发展词-安全词)/(发展词+安全词)×100；正值偏向发展，负值偏向安全，±15 以内为均衡。"
)

# A 15-point dead band prevents one incidental keyword from labelling a long
# document as a development or security policy.
LABEL_THRESHOLD = 15.0
TOP_TERMS = 5
DEFAULT_TERM_PATTERN = re.compile(
    "|".join(
        re.escape(term)
        for term in sorted(set(DEVELOPMENT_KEYWORDS + SECURITY_KEYWORDS), key=lambda term: (-len(term), term))
    )
)


@dataclass(frozen=True, slots=True)
class SentimentTerm:
    term: str
    count: int


@dataclass(frozen=True, slots=True)
class SentimentScore:
    score: float
    label: str
    development_count: int
    security_count: int
    development_terms: tuple[SentimentTerm, ...]
    security_terms: tuple[SentimentTerm, ...]


def analyze_sentiment(
    title: str,
    content: str,
    *,
    development_keywords: tuple[str, ...] | None = None,
    security_keywords: tuple[str, ...] | None = None,
) -> SentimentScore:
    """Score policy wording from -100 (security) to +100 (development)."""

    text = f"{title}\n{content}" if title else content
    if development_keywords is None and security_keywords is None:
        counts = Counter(DEFAULT_TERM_PATTERN.findall(text))
        development = _terms(DEVELOPMENT_KEYWORDS, counts.__getitem__)
        security = _terms(SECURITY_KEYWORDS, counts.__getitem__)
    else:
        development = _terms(
            DEVELOPMENT_KEYWORDS if development_keywords is None else development_keywords,
            text.count,
        )
        security = _terms(SECURITY_KEYWORDS if security_keywords is None else security_keywords, text.count)
    development_count = sum(item.count for item in development)
    security_count = sum(item.count for item in security)
    total = development_count + security_count
    score = 0.0 if total == 0 else round((development_count - security_count) / total * 100, 1)
    if score >= LABEL_THRESHOLD:
        label = SENTIMENT_DEVELOPMENT
    elif score <= -LABEL_THRESHOLD:
        label = SENTIMENT_SECURITY
    else:
        label = SENTIMENT_BALANCED
    return SentimentScore(
        score=score,
        label=label,
        development_count=development_count,
        security_count=security_count,
        development_terms=development[:TOP_TERMS],
        security_terms=security[:TOP_TERMS],
    )


def unscored_sentiment() -> SentimentScore:
    """Placeholder for a document that is out of scope for the axis."""
    return SentimentScore(
        score=0.0,
        label=SENTIMENT_UNSCORED,
        development_count=0,
        security_count=0,
        development_terms=(),
        security_terms=(),
    )


def _terms(keywords: tuple[str, ...], count_term: Callable[[str], int]) -> tuple[SentimentTerm, ...]:
    items = [SentimentTerm(term=term, count=count) for term in keywords if (count := count_term(term)) > 0]
    items.sort(key=lambda item: (-item.count, item.term))
    return tuple(items)


__all__ = [
    "DEVELOPMENT_KEYWORDS",
    "SECURITY_KEYWORDS",
    "SENTIMENT_BALANCED",
    "SENTIMENT_DEVELOPMENT",
    "SENTIMENT_SECURITY",
    "SENTIMENT_UNSCORED",
    "MODEL_NAME",
    "MODEL_VERSION",
    "MODEL_DESCRIPTION",
    "SentimentScore",
    "SentimentTerm",
    "analyze_sentiment",
    "unscored_sentiment",
]
