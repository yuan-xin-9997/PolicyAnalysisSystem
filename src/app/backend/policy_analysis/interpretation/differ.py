"""Deterministic character-level differencing of two communiques.

Six change classes are emitted, matching the methodology's taxonomy:

``add`` / ``delete`` / ``rewrite`` / ``reorder`` / ``frequency`` / ``punctuation``

Chinese communiques are written as very long sentences: one paragraph is usually
one sentence of 200+ characters. Pairing whole paragraphs produces changes too
coarse to quote, so text is first cut into clause units and, for matched pairs,
narrowed down to the character spans that actually differ. Every emitted change
is derived from stored text, so the narrative layer can be checked against it
instead of trusted.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from policy_analysis.analysis.vocabulary import (
    LEXICON_VERSION,
    Lexicon,
    load_lexicon,
    term_lifecycle,
)
from policy_analysis.interpretation.profiles import (
    ROLE_LABELS,
    MeetingRecord,
    Paragraph,
    agenda_kind,
    agenda_label,
    han_chars,
    meeting_summary,
    meeting_type,
    paragraphs,
)

MATCH_THRESHOLD = 0.42
NEAR_IDENTICAL = 0.995
MIN_UNIT_HAN = 6
MAX_CHANGES = 160
FRAGMENT_CONTEXT = 24
LONG_UNIT_HAN = 56
TARGET_CHUNK_HAN = 34
MAX_FRAGMENTS_PER_PAIR = 4

CLAUSE_SPLIT = re.compile(r"(?<=[。！？；])")
COMMA_SPLIT = re.compile(r"(?<=[，、])")


# --------------------------------------------------------------------------
# text units
# --------------------------------------------------------------------------


def split_units(text: str) -> list[str]:
    """Cut a paragraph into clause units that are short enough to quote."""
    units: list[str] = []
    for clause in CLAUSE_SPLIT.split(text):
        clause = clause.strip()
        if not clause:
            continue
        if han_chars(clause) <= LONG_UNIT_HAN:
            units.append(clause)
            continue
        buffer = ""
        for piece in COMMA_SPLIT.split(clause):
            if not piece:
                continue
            buffer += piece
            if han_chars(buffer) >= TARGET_CHUNK_HAN:
                units.append(buffer.strip())
                buffer = ""
        if buffer.strip():
            units.append(buffer.strip())
    return [unit for unit in units if han_chars(unit) >= MIN_UNIT_HAN] or (
        [text.strip()] if han_chars(text) >= MIN_UNIT_HAN else []
    )


def _units_by_role(paragraph_list: list[Paragraph]) -> list[tuple[str, int, str]]:
    """[(role, paragraph_index, unit)] preserving reading order."""
    result: list[tuple[str, int, str]] = []
    for paragraph in paragraph_list:
        for unit in split_units(paragraph.text):
            result.append((paragraph.role, paragraph.index, unit))
    return result


def _pair_units(
    current: list[tuple[str, int, str]], baseline: list[tuple[str, int, str]]
) -> tuple[list[tuple[tuple[str, int, str], tuple[str, int, str], float]], list, list]:
    scored: list[tuple[float, int, int]] = []
    for index_new, (role_new, _, new_text) in enumerate(current):
        for index_old, (role_old, _, old_text) in enumerate(baseline):
            ratio = SequenceMatcher(None, old_text, new_text, autojunk=False).ratio()
            # Cross-role pairs are only credible when the wording is nearly the
            # same; otherwise a re-labelled paragraph would silently pair a
            # discipline clause with an economic one.
            if ratio >= MATCH_THRESHOLD and (role_new == role_old or ratio >= 0.8):
                scored.append((ratio, index_new, index_old))
    scored.sort(reverse=True)
    used_new: set[int] = set()
    used_old: set[int] = set()
    pairs = []
    for ratio, index_new, index_old in scored:
        if index_new in used_new or index_old in used_old:
            continue
        used_new.add(index_new)
        used_old.add(index_old)
        pairs.append((current[index_new], baseline[index_old], round(ratio, 4)))
    added = [unit for index, unit in enumerate(current) if index not in used_new]
    deleted = [unit for index, unit in enumerate(baseline) if index not in used_old]
    return pairs, added, deleted


def _fragments(before: str, after: str) -> list[dict[str, Any]]:
    """Character-level spans that changed, each with a quotable context window."""
    fragments: list[dict[str, Any]] = []
    matcher = SequenceMatcher(None, before, after, autojunk=False)
    for opcode, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if opcode == "equal":
            continue
        removed = before[old_start:old_end]
        inserted = after[new_start:new_end]
        if not removed and not inserted:
            continue
        fragments.append(
            {
                "before": removed,
                "after": inserted,
                "context": (
                    after[max(0, new_start - FRAGMENT_CONTEXT) : new_end + FRAGMENT_CONTEXT]
                    or before[max(0, old_start - FRAGMENT_CONTEXT) : old_end + FRAGMENT_CONTEXT]
                ),
                "before_context": before[max(0, old_start - FRAGMENT_CONTEXT) : old_end + FRAGMENT_CONTEXT],
                "after_context": after[max(0, new_start - FRAGMENT_CONTEXT) : new_end + FRAGMENT_CONTEXT],
                "span": han_chars(removed) + han_chars(inserted),
            }
        )
        if len(fragments) >= MAX_FRAGMENTS_PER_PAIR:
            break
    return fragments


def build_diff(
    current: MeetingRecord,
    baseline: MeetingRecord | None,
    history: list[MeetingRecord],
    lexicon: Lexicon | None = None,
) -> dict[str, Any]:
    lexicon = lexicon or load_lexicon()
    current_paragraphs = paragraphs(current.content_text)
    baseline_paragraphs = paragraphs(baseline.content_text) if baseline else []
    current_units = _units_by_role(current_paragraphs)
    baseline_units = _units_by_role(baseline_paragraphs) if baseline_paragraphs else []

    changes: list[dict[str, Any]] = []
    counter = 0

    def emit(**item: Any) -> None:
        nonlocal counter
        counter += 1
        changes.append({"change_id": f"{item['kind']}-{counter}", **item})

    pairs, added, deleted = _pair_units(current_units, baseline_units)

    for new_unit, old_unit, ratio in pairs:
        if ratio >= NEAR_IDENTICAL:
            continue
        role, index, new_text = new_unit
        old_text = old_unit[2]
        fragments = _fragments(old_text, new_text)
        changed = sum(fragment["span"] for fragment in fragments)
        longest = max(han_chars(old_text), han_chars(new_text), 1)
        # Prefer narrow spans whenever the edit is a local change to a shared
        # sentence; fall back to the whole clause when most of it was rewritten.
        if fragments and changed / longest <= 0.55:
            for fragment in fragments:
                kind = "punctuation" if fragment["span"] <= 4 else "rewrite"
                emit(
                    kind=kind,
                    role=role,
                    role_label=ROLE_LABELS.get(role, role),
                    paragraph_index=index,
                    before=fragment["before"],
                    after=fragment["after"],
                    before_context=fragment["before_context"],
                    after_context=fragment["after_context"],
                    similarity=ratio,
                    scope="fragment",
                )
        else:
            emit(
                kind="rewrite",
                role=role,
                role_label=ROLE_LABELS.get(role, role),
                paragraph_index=index,
                before=old_text,
                after=new_text,
                before_context=old_text,
                after_context=new_text,
                similarity=ratio,
                scope="clause",
            )

    for unit in added:
        role, index, text = unit
        emit(
            kind="add",
            role=role,
            role_label=ROLE_LABELS.get(role, role),
            paragraph_index=index,
            before="",
            after=text,
            before_context="",
            after_context=text,
            similarity=0.0,
            scope="clause",
        )

    for unit in deleted:
        role, index, text = unit
        emit(
            kind="delete",
            role=role,
            role_label=ROLE_LABELS.get(role, role),
            paragraph_index=index,
            before=text,
            after="",
            before_context=text,
            after_context="",
            similarity=0.0,
            scope="clause",
        )

    if baseline is not None:
        changes.extend(_reorder_changes(current_paragraphs, baseline_paragraphs))

    changes.sort(
        key=lambda item: (-max(han_chars(item["after"]), han_chars(item["before"])), item["change_id"])
    )
    truncated = changes[:MAX_CHANGES]

    current_text = current.content_text
    baseline_text = baseline.content_text if baseline else ""
    matrix = _term_matrix(current_text, baseline_text, history, lexicon)
    first_use, disappeared = _term_lifecycle(current_text, history, baseline_text, lexicon)

    stats = {
        "add": sum(1 for item in truncated if item["kind"] == "add"),
        "delete": sum(1 for item in truncated if item["kind"] == "delete"),
        "rewrite": sum(1 for item in truncated if item["kind"] == "rewrite"),
        "punctuation": sum(1 for item in truncated if item["kind"] == "punctuation"),
        "reorder": sum(1 for item in truncated if item["kind"] == "reorder"),
        "frequency": sum(1 for row in matrix["topics"] if abs(row["delta"]) >= 2),
        "total_changes": len(changes),
        "returned_changes": len(truncated),
    }

    confounders = _confounders(
        current, baseline, current_paragraphs, baseline_paragraphs, current_text, baseline_text
    )

    return {
        "lexicon_version": lexicon.version,
        "confounders": confounders,
        "meeting": meeting_summary(current),
        "meeting_type_label": _meeting_type_label(current),
        "agenda_label": agenda_label(agenda_kind(current.title, current.content_text)),
        "baseline": meeting_summary(baseline) if baseline else None,
        "structure": {
            "current_han": han_chars(current_text),
            "baseline_han": han_chars(baseline_text),
            "paragraphs": _paragraph_table(current_paragraphs, baseline_paragraphs),
            "roles_current": [paragraph.role for paragraph in current_paragraphs],
            "roles_baseline": [paragraph.role for paragraph in baseline_paragraphs],
        },
        "changes": truncated,
        "term_matrix": matrix,
        "first_use": first_use,
        "disappeared": disappeared,
        "stats": stats,
    }


def _confounders(
    current: MeetingRecord,
    baseline: MeetingRecord | None,
    current_paragraphs: list[Paragraph],
    baseline_paragraphs: list[Paragraph],
    current_text: str,
    baseline_text: str,
) -> list[dict[str, str]]:
    """Non-policy explanations that the data itself proves are on the table.

    These are handed to the narrative stage as mandatory competing hypotheses:
    a difference that coincides with an agenda change or a length change must be
    read against that confounder before it is read as a policy turn.
    """
    items: list[dict[str, str]] = []
    if baseline is None:
        items.append(
            {"key": "no_baseline", "detail": "没有可用的历史基线，任何对比都不成立，只能做单篇结构描述。"}
        )
        return items

    current_agenda = agenda_kind(current.title, current.content_text)
    baseline_agenda = agenda_kind(baseline.title, baseline.content_text)
    if current_agenda != baseline_agenda:
        items.append(
            {
                "key": "agenda_change",
                "detail": (
                    f"基准通稿议程为「{agenda_label(baseline_agenda)}」，本次为「{agenda_label(current_agenda)}」；"
                    "只出现在一侧的段落很可能是议程变化，不是政策转向。"
                ),
            }
        )

    current_roles: dict[str, int] = {}
    for paragraph in current_paragraphs:
        current_roles[paragraph.role] = current_roles.get(paragraph.role, 0) + paragraph.han_chars
    baseline_roles: dict[str, int] = {}
    for paragraph in baseline_paragraphs:
        baseline_roles[paragraph.role] = baseline_roles.get(paragraph.role, 0) + paragraph.han_chars
    vanished = [role for role in baseline_roles if role not in current_roles]
    appeared = [role for role in current_roles if role not in baseline_roles]
    if vanished or appeared:
        items.append(
            {
                "key": "role_shift",
                "detail": (
                    "本次新增段落类型："
                    + ("、".join(ROLE_LABELS.get(role, role) for role in appeared) or "无")
                    + "；本次消失段落类型："
                    + ("、".join(ROLE_LABELS.get(role, role) for role in vanished) or "无")
                ),
            }
        )

    current_han = han_chars(current_text)
    baseline_han = han_chars(baseline_text)
    if baseline_han:
        delta = (current_han - baseline_han) / baseline_han
        if abs(delta) >= 0.1:
            items.append(
                {
                    "key": "length_change",
                    "detail": (
                        f"篇幅由 {baseline_han} 字变为 {current_han} 字（{delta:+.0%}）；"
                        "篇幅压缩本身就足以让某些表述被删掉，删词不等于政策退场。"
                    ),
                }
            )
    items.append(
        {
            "key": "convention",
            "detail": (
                "年度通稿存在表述轮换与重复合并，同一个意思换一种说法是常态，不是每次换词都有政策含义。"
            ),
        }
    )
    return items


def _meeting_type_label(meeting: MeetingRecord) -> str:
    mapping = {
        "april": "4 月会议（分析一季度、定调二季度）",
        "july": "7 月会议（部署下半年）",
        "december": "12 月会议（定调次年经济工作）",
        "extra": "临时会议（非 4/7/12 月）",
    }
    return mapping[meeting_type(meeting.occurred_on)]


def _paragraph_table(current: list[Paragraph], baseline: list[Paragraph]) -> list[dict[str, Any]]:
    baseline_by_role: dict[str, int] = {}
    for paragraph in baseline:
        baseline_by_role[paragraph.role] = baseline_by_role.get(paragraph.role, 0) + paragraph.han_chars
    current_by_role: dict[str, int] = {}
    for paragraph in current:
        current_by_role[paragraph.role] = current_by_role.get(paragraph.role, 0) + paragraph.han_chars
    table: list[dict[str, Any]] = []
    for paragraph in current:
        previous = baseline_by_role.get(paragraph.role)
        table.append(
            {
                "index": paragraph.index,
                "role": paragraph.role,
                "role_label": ROLE_LABELS.get(paragraph.role, paragraph.role),
                "han_chars": paragraph.han_chars,
                "role_total_han_chars": current_by_role.get(paragraph.role),
                "role_baseline_han_chars": previous,
                "role_delta": None if previous is None else current_by_role.get(paragraph.role, 0) - previous,
            }
        )
    return table


def _reorder_changes(current: list[Paragraph], baseline: list[Paragraph]) -> list[dict[str, Any]]:
    current_roles = [paragraph.role for paragraph in current]
    baseline_roles = [paragraph.role for paragraph in baseline]
    if current_roles == baseline_roles:
        return []
    shared_current = [role for role in current_roles if role in baseline_roles]
    shared_baseline = [role for role in baseline_roles if role in current_roles]
    if shared_current == shared_baseline:
        return []
    return [
        {
            "change_id": "reorder-0",
            "kind": "reorder",
            "role": "structure",
            "role_label": "段落结构",
            "paragraph_index": 0,
            "before": " → ".join(ROLE_LABELS.get(role, role) for role in shared_baseline),
            "after": " → ".join(ROLE_LABELS.get(role, role) for role in shared_current),
            "before_context": "",
            "after_context": "",
            "similarity": 0.0,
            "scope": "structure",
        }
    ]


def _count_terms(text: str, terms: tuple[str, ...]) -> dict[str, int]:
    return {term: text.count(term) for term in terms}


def _term_matrix(
    current_text: str,
    baseline_text: str,
    history: list[MeetingRecord],
    lexicon: Lexicon,
) -> dict[str, Any]:
    current_counts = _count_terms(current_text, lexicon.all_terms)
    baseline_counts = _count_terms(baseline_text, lexicon.all_terms) if baseline_text else {}
    history_counts: dict[str, int] = {}
    for meeting in history:
        for term, count in _count_terms(meeting.content_text, lexicon.all_terms).items():
            if count:
                history_counts[term] = history_counts.get(term, 0) + 1

    rows: list[dict[str, Any]] = []
    for topic in lexicon.topics:
        terms = []
        for term in topic.terms:
            new = current_counts.get(term, 0)
            old = baseline_counts.get(term, 0)
            if not new and not old:
                continue
            terms.append(
                {
                    "term": term,
                    "current": new,
                    "baseline": old,
                    "delta": new - old,
                    "meetings_in_history": history_counts.get(term, 0),
                }
            )
        terms.sort(key=lambda item: (-abs(item["delta"]), -item["current"]))
        current_total = sum(current_counts.get(term, 0) for term in topic.terms)
        baseline_total = sum(baseline_counts.get(term, 0) for term in topic.terms)
        rows.append(
            {
                "key": topic.key,
                "name": topic.name,
                "current": current_total,
                "baseline": baseline_total,
                "delta": current_total - baseline_total,
                "terms": terms,
            }
        )
    rows.sort(key=lambda row: (-abs(row["delta"]), -row["current"]))
    return {"topics": rows, "vocabulary": len(lexicon.all_terms), "history_meetings": len(history)}


def _term_lifecycle(
    current_text: str,
    history: list[MeetingRecord],
    baseline_text: str,
    lexicon: Lexicon,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return term_lifecycle(current_text, [meeting.content_text for meeting in history], baseline_text, lexicon)


_WS = re.compile(r"\s+")


def normalize_quote(text: str) -> str:
    return _WS.sub("", text)


__all__ = [
    "LEXICON_VERSION",
    "Lexicon",
    "build_diff",
    "load_lexicon",
    "normalize_quote",
    "split_units",
]
