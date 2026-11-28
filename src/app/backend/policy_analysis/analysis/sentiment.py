"""Deterministic word-level sentiment scoring for policy text.

The model is intentionally transparent: it counts two curated vocabularies
(development and security) and places a policy on a -100..100 axis. It is not
an LLM judgment and does not attempt to infer intent beyond the words present.
"""

from __future__ import annotations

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
)

SECURITY_KEYWORDS: tuple[str, ...] = (
    "安全",
    "风险",
    "防范",
    "化解",
    "监管",
    "稳定",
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
)

SENTIMENT_DEVELOPMENT = "发展"
SENTIMENT_SECURITY = "安全"
SENTIMENT_BALANCED = "均衡"
MODEL_NAME = "development-security-word"
MODEL_VERSION = 1
MODEL_DESCRIPTION = (
    "按政策标题与正文统计发展类和安全类词频，得分=(发展词-安全词)/(发展词+安全词)×100；"
    "正值偏向发展，负值偏向安全，±15 以内为均衡。"
)

# A 15-point dead band prevents one incidental keyword from labelling a long
# document as a development or security policy.
LABEL_THRESHOLD = 15.0
TOP_TERMS = 5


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
    development = _terms(
        DEVELOPMENT_KEYWORDS if development_keywords is None else development_keywords,
        text,
    )
    security = _terms(
        SECURITY_KEYWORDS if security_keywords is None else security_keywords,
        text,
    )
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


def _terms(keywords: tuple[str, ...], text: str) -> tuple[SentimentTerm, ...]:
    items = [SentimentTerm(term=term, count=count) for term in keywords if (count := text.count(term)) > 0]
    items.sort(key=lambda item: (-item.count, item.term))
    return tuple(items)


__all__ = [
    "DEVELOPMENT_KEYWORDS",
    "SECURITY_KEYWORDS",
    "SENTIMENT_BALANCED",
    "SENTIMENT_DEVELOPMENT",
    "SENTIMENT_SECURITY",
    "MODEL_NAME",
    "MODEL_VERSION",
    "MODEL_DESCRIPTION",
    "SentimentScore",
    "SentimentTerm",
    "analyze_sentiment",
]
