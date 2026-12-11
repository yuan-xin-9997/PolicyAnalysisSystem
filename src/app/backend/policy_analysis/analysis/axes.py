"""Multi-axis reading of a communique, plus a subject-mention ledger.

Only axes whose two poles are dense enough to move reliably are shipped. The
candidates that failed a density check are recorded in ``rejected_axis_notes``
so the omission is visible instead of looking like an oversight.

Axis score uses the same normalisation as the sentiment model:

    (left − right) / (left + right) × 100

so it is length-invariant and in ``-100..100``. When a meeting lacks enough
mentions the axis reports ``score=None`` ("证据不足") rather than a number
computed from one or two words.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from policy_analysis.analysis.agenda import han_chars
from policy_analysis.analysis.sentiment import (
    DEVELOPMENT_KEYWORDS,
    SECURITY_KEYWORDS,
    SENTIMENT_DEVELOPMENT,
    SENTIMENT_SECURITY,
)

AXES_VERSION = 1
MIN_AXIS_EVIDENCE = 3
TOP_TERMS = 5

_HAN = re.compile(r"[\u4e00-\u9fff]")


@dataclass(frozen=True)
class Axis:
    key: str
    name: str
    left_label: str
    right_label: str
    description: str
    left_terms: tuple[str, ...]
    right_terms: tuple[str, ...]

    @property
    def terms(self) -> tuple[str, ...]:
        return self.left_terms + self.right_terms


@dataclass(frozen=True)
class Subject:
    key: str
    name: str
    description: str
    terms: tuple[str, ...]


@dataclass(frozen=True)
class AxisScore:
    key: str
    left_count: int
    right_count: int
    score: float | None
    left_terms: tuple[tuple[str, int], ...]
    right_terms: tuple[tuple[str, int], ...]

    @property
    def has_evidence(self) -> bool:
        return self.score is not None


@dataclass(frozen=True)
class SubjectCount:
    key: str
    count: int
    terms: tuple[tuple[str, int], ...]


def _pattern(terms: tuple[str, ...]) -> re.Pattern[str]:
    # Longest first so 「扩大内需」 is not also counted as 「内需」.
    ordered = sorted({term for term in terms if term}, key=lambda term: (-len(term), term))
    return re.compile("|".join(re.escape(term) for term in ordered))


def _count(text: str, pattern: re.Pattern[str]) -> Counter[str]:
    return Counter(pattern.findall(text))


@lru_cache(maxsize=1)
def _definitions() -> tuple[tuple[Axis, ...], tuple[Subject, ...], tuple[dict[str, str], ...]]:
    raw = (
        resources.files("policy_analysis.analysis.resources")
        .joinpath("axes.json")
        .read_text(encoding="utf-8")
    )
    data = json.loads(raw)
    development_axis = Axis(
        key="development_security",
        name="发展 ↔ 安全",
        left_label=SENTIMENT_DEVELOPMENT,
        right_label=SENTIMENT_SECURITY,
        description="沿用情绪模型的词表：一极是发展、市场、产业，另一极是安全、风险、防线。",
        left_terms=tuple(DEVELOPMENT_KEYWORDS),
        right_terms=tuple(SECURITY_KEYWORDS),
    )
    axes = [development_axis] + [
        Axis(
            key=item["key"],
            name=item["name"],
            left_label=item["left_label"],
            right_label=item["right_label"],
            description=item["description"],
            left_terms=tuple(item["left_terms"]),
            right_terms=tuple(item["right_terms"]),
        )
        for item in data["axes"]
    ]
    subjects = tuple(
        Subject(
            key=item["key"],
            name=item["name"],
            description=item["description"],
            terms=tuple(item["terms"]),
        )
        for item in data["subjects"]
    )
    rejected = tuple(data.get("rejected_axes", ()))
    return tuple(axes), subjects, rejected


def axis_definitions() -> tuple[Axis, ...]:
    return _definitions()[0]


def subject_definitions() -> tuple[Subject, ...]:
    return _definitions()[1]


def rejected_axis_notes() -> tuple[dict[str, str], ...]:
    return _definitions()[2]


def score_axes(text: str) -> list[AxisScore]:
    results: list[AxisScore] = []
    for axis in axis_definitions():
        left = _count(text, _pattern(axis.left_terms))
        right = _count(text, _pattern(axis.right_terms))
        left_total = sum(left.values())
        right_total = sum(right.values())
        total = left_total + right_total
        score = round((left_total - right_total) / total * 100, 1) if total >= MIN_AXIS_EVIDENCE else None
        results.append(
            AxisScore(
                key=axis.key,
                left_count=left_total,
                right_count=right_total,
                score=score,
                left_terms=tuple(left.most_common(TOP_TERMS)),
                right_terms=tuple(right.most_common(TOP_TERMS)),
            )
        )
    return results


def count_subjects(text: str) -> list[SubjectCount]:
    results: list[SubjectCount] = []
    for subject in subject_definitions():
        counts = _count(text, _pattern(subject.terms))
        results.append(
            SubjectCount(
                key=subject.key,
                count=sum(counts.values()),
                terms=tuple(counts.most_common(TOP_TERMS)),
            )
        )
    return results


def per_thousand(count: int, text: str) -> float:
    total = han_chars(text)
    return round(count * 1000 / total, 2) if total else 0.0


__all__ = [
    "AXES_VERSION",
    "MIN_AXIS_EVIDENCE",
    "Axis",
    "AxisScore",
    "Subject",
    "SubjectCount",
    "axis_definitions",
    "count_subjects",
    "per_thousand",
    "rejected_axis_notes",
    "score_axes",
    "subject_definitions",
]
