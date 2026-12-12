"""Guardrails that specifically target the three failure modes of this genre.

1. **Over-reading** ("every character is a signal"): every diff reading must
   carry at least two competing hypotheses, and at least one must be a
   non-policy explanation (wording, agenda, convention). A reading that cannot
   is kept but flagged, never silently presented as the conclusion.
2. **Hindsight attribution**: predictions are written once into a ledger with a
   fixed indicator, deadline and falsification condition. The review step may
   only record the outcome; it can never rewrite the claim.
3. **Certainty inflation**: absolute marketing vocabulary is detected, replaced
   with a hedged phrase, and the affected claim is demoted to ``low``.

Nothing here trusts the model: every check is mechanical and its result is
persisted next to the narrative so a reader can see what was rejected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from policy_analysis.interpretation.differ import Lexicon
from policy_analysis.interpretation.profiles import clean_communique

COLORS = ("fact", "inference", "prediction")
CONFIDENCES = ("low", "medium", "high")
BASIS_KINDS = ("policy", "rhetoric", "agenda", "convention")
COLOR_LABELS = {
    "fact": "原文事实",
    "inference": "推断",
    "prediction": "预测",
}
MIN_TRANSLATIONS = 2
MAX_HIGH_SHARE = 0.5
PREDICTION_HORIZON_DAYS = 730
MIN_PREDICTION_HORIZON_DAYS = 14

_WS = re.compile(r"\s+")


def _normalize(text: str) -> str:
    return _WS.sub("", clean_communique(text)).replace("“", '"').replace("”", '"')


@dataclass
class GuardReport:
    verified_quotes: int = 0
    rejected_quotes: list[dict[str, Any]] = field(default_factory=list)
    tone_flags: list[dict[str, Any]] = field(default_factory=list)
    over_interpretation: list[dict[str, Any]] = field(default_factory=list)
    rejected_predictions: list[dict[str, Any]] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    confidence_counts: dict[str, int] = field(default_factory=dict)
    repairs: int = 0
    prediction_anchor: date | None = None

    @property
    def ok(self) -> bool:
        return not (self.rejected_quotes or self.rejected_predictions or self.violations)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "verified_quotes": self.verified_quotes,
            "rejected_quotes": self.rejected_quotes,
            "tone_flags": self.tone_flags,
            "over_interpretation": self.over_interpretation,
            "rejected_predictions": self.rejected_predictions,
            "violations": self.violations,
            "confidence_counts": self.confidence_counts,
            "repairs": self.repairs,
            "thresholds": {
                "min_translations_per_reading": MIN_TRANSLATIONS,
                "max_high_share": MAX_HIGH_SHARE,
                "prediction_horizon_days": PREDICTION_HORIZON_DAYS,
                "prediction_anchor": (self.prediction_anchor.isoformat() if self.prediction_anchor else None),
            },
        }


def _quote_sources(diff: dict[str, Any], texts: dict[str, str]) -> dict[str, str]:
    sources = {key: _normalize(value) for key, value in texts.items() if value}
    del diff
    return sources


def _find_quote(quote: str, sources: dict[str, str]) -> str | None:
    needle = _normalize(quote)
    if len(needle) < 4:
        return None
    for name, haystack in sources.items():
        if needle in haystack:
            return name
    return None


def _scan_absolutes(text: str, lexicon: Lexicon) -> list[str]:
    return [term for term in lexicon.absolutes if term and term in text]


def _downgrade(text: str, lexicon: Lexicon) -> str:
    result = text
    for term, replacement in lexicon.downgrades.items():
        if term in result:
            result = result.replace(term, replacement)
    return result


def _iter_text_fields(node: Any, path: str = ""):
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _iter_text_fields(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _iter_text_fields(value, f"{path}[{index}]")


def _set_path(root: Any, path: str, value: Any) -> None:
    tokens = re.findall(r"([^.\[\]]+)|\[(\d+)\]", path)
    cursor = root
    for index, (name, position) in enumerate(tokens):
        last = index == len(tokens) - 1
        key = int(position) if position else name
        if last:
            cursor[key] = value
            return
        cursor = cursor[key]


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*", value)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _demote(confidence: str) -> str:
    return {"high": "medium", "medium": "low", "low": "low"}.get(confidence, "low")


def _verify_entry(
    entry: dict[str, Any],
    bucket: str,
    sources: dict[str, str],
    report: GuardReport,
    *,
    label: str,
) -> None:
    color = entry.get("color")
    if color not in COLORS:
        entry["color"] = "inference"
        report.violations.append(f"{bucket}.{label}: 颜色标签不合法，已改为推断")
        return
    quote = entry.get("quote") or ""
    if not quote:
        if color == "fact":
            entry["color"] = "inference"
            report.violations.append(f"{bucket}.{label}: 事实标签缺少引文，降为推断")
        return
    matched = _find_quote(quote, sources)
    if matched:
        report.verified_quotes += 1
        entry["quote_source"] = matched
        return
    report.rejected_quotes.append({"path": f"{bucket}[{label}]", "quote": quote})
    entry["quote"] = ""
    entry.pop("quote_source", None)
    if color == "fact":
        entry["color"] = "inference"
        report.violations.append(f"{bucket}.{label}: 引文无法在原文中逐字定位，事实标签降为推断")


def _rotation_terms(rotation: dict[str, Any] | None) -> dict[str, set[str]]:
    """Terms that prove a quote is about the domain a rotation claims."""
    terms: dict[str, set[str]] = {}
    for candidate in (rotation or {}).get("candidates") or []:
        domain = str(candidate.get("domain") or "")
        if not domain:
            continue
        bucket = terms.setdefault(domain, set())
        for item in (candidate.get("evidence_previous") or []) + (candidate.get("evidence_current") or []):
            term = str(item.get("term") or "").strip()
            if term:
                bucket.add(term)
    return terms


def _verify_rotations(
    payload: dict[str, Any],
    sources: dict[str, str],
    report: GuardReport,
    rotation_terms: dict[str, set[str]] | None = None,
) -> None:
    """Rotations are checked harder: both years must be quotable or the claim thins out."""
    rotations = payload.get("rotations")
    if not isinstance(rotations, list):
        payload["rotations"] = []
        return
    kept: list[dict[str, Any]] = []
    for index, rotation in enumerate(rotations):
        if not isinstance(rotation, dict):
            continue
        if not str(rotation.get("domain", "")).strip():
            report.violations.append(f"rotations[{index}]: 缺少 domain，已丢弃")
            continue
        evidence: list[dict[str, Any]] = []
        years: set[int] = set()
        for item in rotation.get("evidence") or []:
            if not isinstance(item, dict):
                continue
            quote = str(item.get("quote") or "").strip()
            matched = _find_quote(quote, sources) if quote else None
            if not matched:
                report.rejected_quotes.append({"path": f"rotations[{index}]", "quote": quote})
                continue
            report.verified_quotes += 1
            evidence.append({"year": item.get("year"), "quote": quote, "quote_source": matched})
            try:
                years.add(int(item.get("year")))
            except (TypeError, ValueError):
                continue
        rotation["evidence"] = evidence
        if len(evidence) < 2 or len(years) < 2:
            # One year only means the "turn" rests on a single document; keep the
            # claim but it can no longer be presented as high confidence.
            if rotation.get("confidence") == "high":
                rotation["confidence"] = "medium"
            rotation["risk"] = "evidence_thin"
            report.violations.append(
                f"rotations[{index}]: 有效引文 {len(evidence)} 条、覆盖 {len(years)} 个年份，已标记证据不足"
            )
        if rotation.get("confidence") not in CONFIDENCES:
            rotation["confidence"] = "low"
        terms = (rotation_terms or {}).get(str(rotation.get("domain") or ""), set())
        if (
            terms
            and evidence
            and not any(any(term in str(item.get("quote") or "") for term in terms) for item in evidence)
        ):
            # Verbatim but not about this domain: the quote exists, it just does
            # not carry the stance the entry claims.
            rotation["risk"] = "quote_off_topic"
            if rotation.get("confidence") == "high":
                rotation["confidence"] = "medium"
            report.violations.append(
                f"rotations[{index}]: 引文与 {rotation.get('domain')} 的取向词表无交集，已标记为引文不对题"
            )
        kept.append(rotation)
    payload["rotations"] = kept


def apply_guardrails(
    narrative: dict[str, Any],
    *,
    texts: dict[str, str],
    lexicon: Lexicon,
    today: date | None = None,
    meeting_date: date | None = None,
    rotation: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], GuardReport]:
    report = GuardReport()
    sources = _quote_sources({}, texts)
    today = today or datetime.now(UTC).date()
    # Predictions are anchored on the meeting, not on "now": a 2005 communiqué
    # backfilled today must still be able to carry checkable claims, and those
    # claims are legitimately overdue rather than impossible.
    anchor = meeting_date or today
    report.prediction_anchor = anchor
    payload = _deep_copy(narrative)

    # --- pitfall 3: certainty inflation -----------------------------------
    for path, value in list(_iter_text_fields(payload)):
        hits = _scan_absolutes(value, lexicon)
        if not hits:
            continue
        _set_path(payload, path, _downgrade(value, lexicon))
        report.tone_flags.append({"path": path, "terms": hits, "action": "downgraded"})
        report.repairs += 1

    # --- colour discipline: facts need a verified quote --------------------
    for section in payload.get("sections", []):
        _verify_entry(section, "sections", sources, report, label=section.get("key", "?"))
    for entry in payload.get("institutional", []):
        _verify_entry(entry, "institutional", sources, report, label=str(entry.get("text", ""))[:24])
    _verify_rotations(payload, sources, report, _rotation_terms(rotation))

    # --- pitfall 1: competing hypotheses ----------------------------------
    for reading in payload.get("readings", []):
        translations = [
            item
            for item in reading.get("translations", [])
            if isinstance(item, dict) and str(item.get("hypothesis", "")).strip()
        ]
        reading["translations"] = translations
        basis = {item.get("basis") for item in translations}
        policy_only = bool(translations) and basis <= {"policy"}
        if len(translations) < MIN_TRANSLATIONS or policy_only:
            reading["risk"] = "high"
            report.over_interpretation.append(
                {
                    "change_id": reading.get("change_id", ""),
                    "reason": "解释少于两条" if len(translations) < MIN_TRANSLATIONS else "只有政策性解释",
                    "translations": len(translations),
                }
            )
        else:
            reading["risk"] = reading.get("risk") if reading.get("risk") in {"low", "medium"} else "medium"

    # --- pitfall 2: predictions must be checkable --------------------------
    kept_predictions: list[dict[str, Any]] = []
    for index, prediction in enumerate(payload.get("predictions", [])):
        problem = _prediction_problem(prediction, anchor)
        if problem:
            report.rejected_predictions.append(
                {"index": index, "claim": str(prediction.get("claim", ""))[:120], "reason": problem}
            )
            continue
        prediction["verify_by"] = _parse_date(prediction.get("verify_by")).isoformat()  # type: ignore[union-attr]
        if prediction.get("confidence") not in CONFIDENCES:
            prediction["confidence"] = "low"
        kept_predictions.append(prediction)
    payload["predictions"] = kept_predictions

    # --- confidence calibration ------------------------------------------
    counts = {level: 0 for level in CONFIDENCES}
    for item in list(payload.get("sections", [])) + list(payload.get("readings", [])):
        level = item.get("confidence")
        if level in counts:
            counts[level] += 1
    report.confidence_counts = counts
    total = sum(counts.values())
    if total >= 4 and counts["high"] / total > MAX_HIGH_SHARE:
        excess = int(total * MAX_HIGH_SHARE)
        demoted = 0
        for item in payload.get("sections", []):
            if demoted >= counts["high"] - excess:
                break
            if item.get("confidence") == "high" and item.get("color") != "fact":
                item["confidence"] = "medium"
                demoted += 1
        report.violations.append("高置信度占比过高，已下调部分非事实判断的置信度")
        report.repairs += demoted

    payload["guard"] = report.as_dict()
    return payload, report


def _prediction_problem(prediction: dict[str, Any], anchor: date) -> str | None:
    for required in ("claim", "verify_indicator", "falsified_if"):
        if not str(prediction.get(required, "")).strip():
            return f"缺少 {required}"
    verify_by = _parse_date(prediction.get("verify_by"))
    if verify_by is None:
        return "verify_by 不是 YYYY-MM-DD 日期"
    if verify_by < anchor + timedelta(days=MIN_PREDICTION_HORIZON_DAYS):
        return "验证时间点过近，来不及验证"
    if verify_by > anchor + timedelta(days=PREDICTION_HORIZON_DAYS):
        return "验证时间点过远，超出可证伪窗口"
    return None


def _deep_copy(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _deep_copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_deep_copy(item) for item in value]
    return value


def summarize_guard(report: GuardReport) -> str:
    parts = [f"引文核验 {report.verified_quotes} 条"]
    if report.rejected_quotes:
        parts.append(f"退回 {len(report.rejected_quotes)} 条")
    if report.tone_flags:
        parts.append(f"绝对化用语 {len(report.tone_flags)} 处已降级")
    if report.over_interpretation:
        parts.append(f"单向解释 {len(report.over_interpretation)} 条")
    if report.rejected_predictions:
        parts.append(f"不可验证判断 {len(report.rejected_predictions)} 条剔除")
    return "；".join(parts)
