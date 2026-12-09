"""Shared policy vocabulary: topic-grouped terms plus lifecycle detection.

The lexicon lives here rather than in the interpretation package because both
the meeting interpretation pipeline and the sentiment deltas need it, and this
package (``analysis``) is the lower layer of the two.

``term_lifecycle`` answers the two questions this project keeps asking of a
communique: which words appear here for the first time in the recorded history,
and which words used to appear but are now gone.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any

LEXICON_VERSION = 2
MAX_FIRST_USE = 30
MAX_DISAPPEARED = 30


@dataclass(frozen=True)
class Topic:
    key: str
    name: str
    terms: tuple[str, ...]


@dataclass(frozen=True)
class Lexicon:
    version: int
    topics: tuple[Topic, ...]
    absolutes: tuple[str, ...]
    downgrades: dict[str, str]
    non_policy_explanations: tuple[str, ...]

    @property
    def all_terms(self) -> tuple[str, ...]:
        seen: dict[str, str] = {}
        for topic in self.topics:
            for term in topic.terms:
                seen.setdefault(term, topic.key)
        return tuple(seen)

    @property
    def topic_of(self) -> dict[str, str]:
        return {term: topic.name for topic in self.topics for term in topic.terms}


@lru_cache(maxsize=1)
def load_lexicon() -> Lexicon:
    raw = (
        resources.files("policy_analysis.analysis.resources")
        .joinpath("terms.json")
        .read_text(encoding="utf-8")
    )
    data = json.loads(raw)
    topics = tuple(
        Topic(key=item["key"], name=item["name"], terms=tuple(item["terms"])) for item in data["topics"]
    )
    return Lexicon(
        version=int(data.get("version", 1)),
        topics=topics,
        absolutes=tuple(data.get("unsupported_absolutes", ())),
        downgrades=dict(data.get("certainty_downgrade", {})),
        non_policy_explanations=tuple(data.get("non_policy_explanations", ())),
    )


def term_lifecycle(
    current_text: str,
    history_texts: Sequence[str],
    baseline_text: str,
    lexicon: Lexicon | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return ``(first_use, disappeared)`` for one document against its history.

    ``history_texts`` must be ordered oldest → newest and exclude ``current_text``.

    - *first use*: present now, absent from every historical document;
    - *disappeared*: absent now, but either present in the baseline document or
      present in at least two consecutive most-recent documents. The latter is
      the interesting case: a formulation that had become routine and then went
      silent.
    """
    lexicon = lexicon or load_lexicon()
    topic_of = lexicon.topic_of
    first_use: list[dict[str, Any]] = []
    disappeared: list[dict[str, Any]] = []
    for term in lexicon.all_terms:
        if not term:
            continue
        now_count = current_text.count(term)
        prior_counts = [text.count(term) for text in history_texts]
        if now_count and not any(prior_counts):
            first_use.append({"term": term, "topic": topic_of.get(term, ""), "current": now_count})
            continue
        if now_count:
            continue
        baseline_count = baseline_text.count(term) if baseline_text else 0
        trailing = 0
        for count in reversed(prior_counts):
            if count:
                trailing += 1
            else:
                break
        if baseline_count or trailing >= 2:
            disappeared.append(
                {
                    "term": term,
                    "topic": topic_of.get(term, ""),
                    "baseline": baseline_count,
                    "consecutive_before": trailing,
                }
            )
    disappeared.sort(key=lambda item: (-item["baseline"], -item["consecutive_before"]))
    return first_use[:MAX_FIRST_USE], disappeared[:MAX_DISAPPEARED]


__all__ = [
    "LEXICON_VERSION",
    "Lexicon",
    "Topic",
    "load_lexicon",
    "term_lifecycle",
]
