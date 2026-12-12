"""Three-year stance rotation: the script half of "what is the meeting turning to".

A year-over-year diff answers "what changed in the wording". It does not answer the
question readers actually ask: *which way is policy leaning now, and away from
what*. That question needs a longer window, because a single turn of phrase is
noise while the same move across three meetings is a stance change.

The method encoded here is deliberately mechanical, and follows how experienced
policy readers work a communique:

1. **Fixed domains, paired stances.** For each policy domain we hold two term
   sets: the *previous* stance (what the earlier meetings kept pushing) and the
   *incoming* stance (what the newest meeting pushes instead). Counting both in
   every year turns "tone" into a number that can be checked.
2. **Turn detection, not vibes.** A domain is reported as a turn only when the
   dominant stance flips between the last two years, or when the lead widens
   sharply. Everything else stays flat and is not reported.
3. **Where it sits in the text.** A domain's location is the paragraph that hits
   its terms hardest; a domain that moved paragraphs moved in priority order,
   which is a signal the wording alone does not carry.
4. **Graded qualifiers.** Some goals are stated at different strengths
   ("止跌回稳" > "着力稳定" > "努力稳住"). We rank the phrase used in each year so
   a downgrade is visible as a level delta rather than a judgement call.
5. **Cuts.** Long phrases present last year and gone this year are handed to the
   model with their sentences, so "what was dropped" becomes evidence instead of
   an impression.

Nothing here calls a model. The narrative layer receives this structure and may
only explain it; every quote it writes is checked back against the same text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from policy_analysis.interpretation.profiles import (
    SERIES_LABELS,
    MeetingRecord,
    Paragraph,
    han_chars,
    paragraphs,
)

ROTATION_VERSION = 1
WINDOW_YEARS = 3
MIN_FLIP_STRENGTH = 2
MIN_SHIFT_STRENGTH = 4
MAX_CANDIDATES = 12
MAX_TERMS_PER_STANCE = 6
HEADING_CHARS = 26
MIN_CUT_HAN = 8
QUALIFIER_WINDOW = 24

_SENTENCE_END = re.compile(r"[。！？；]")


@dataclass(frozen=True)
class Stance:
    """One side of a domain's argument, expressed only as checkable phrases."""

    key: str
    label: str
    terms: tuple[str, ...]


@dataclass(frozen=True)
class Domain:
    """A policy domain and the two stances whose balance we track."""

    key: str
    label: str
    previous: Stance
    incoming: Stance
    question: str


@dataclass(frozen=True)
class Qualifier:
    """A goal stated at graded strengths, strongest first.

    ``near`` keeps the match honest: "止跌回稳" attached to investment is not a
    statement about housing, so a qualifier only counts when its subject appears
    within ``QUALIFIER_WINDOW`` characters of the phrase.
    """

    key: str
    label: str
    options: tuple[tuple[str, int], ...]
    near: str | None = None


def _stance(key: str, label: str, terms: tuple[str, ...]) -> Stance:
    return Stance(key=key, label=label, terms=terms)


DOMAINS: tuple[Domain, ...] = (
    Domain(
        key="employment_ai",
        label="就业与人工智能",
        previous=_stance(
            "efficiency",
            "技术效率优先",
            ("人工智能+", "数字产业", "降本增效", "机器换人", "无人化", "自动化替代"),
        ),
        incoming=_stance(
            "jobs",
            "就业吸纳优先",
            (
                "就业优先",
                "就业友好型",
                "就业影响",
                "职业技能培训",
                "以工代赈",
                "稳岗",
                "高校毕业生",
                "重点群体就业",
            ),
        ),
        question="技术投入是被当作效率工具，还是被要求先过就业关？",
    ),
    Domain(
        key="distribution",
        label="分配与共同富裕",
        previous=_stance(
            "redistribution",
            "二次分配托底",
            ("二次分配", "社会保障", "兜底", "困难群众", "救助", "低保", "医保补助"),
        ),
        incoming=_stance(
            "primary",
            "初次分配切蛋糕",
            ("共同富裕", "劳动报酬", "两个比重", "欠薪", "外包", "初次分配", "居民收入", "增收"),
        ),
        question="民生政策停留在给社保托底，还是开始动工资与分账比例？",
    ),
    Domain(
        key="demand",
        label="消费与产能",
        previous=_stance(
            "supply",
            "补贴生产扩产",
            ("设备更新", "产能", "扩大生产", "供给", "制造业", "技术改造", "两重"),
        ),
        incoming=_stance(
            "consumption",
            "刺激终端消费",
            ("以旧换新", "服务消费", "银发经济", "文旅", "消费扩容", "促消费", "消费场景", "家政"),
        ),
        question="财政资源是继续贴生产线，还是转去激活终端消费？",
    ),
    Domain(
        key="housing",
        label="房地产",
        previous=_stance(
            "land_finance",
            "土地与增量逻辑",
            ("因城施策", "控增量", "去库存", "收购存量商品房", "好房子", "止跌回稳", "房地产融资协调"),
        ),
        incoming=_stance(
            "new_model",
            "现房流通与新模式",
            ("现房销售", "发展新模式", "城市更新", "居住", "租购并举", "房地产发展新模式", "好房子建设"),
        ),
        question="房地产还在靠批地、控增量维持，还是转向现房流通与新模式？",
    ),
    Domain(
        key="infrastructure",
        label="基建与投资",
        previous=_stance(
            "traditional",
            "传统基建",
            ("基础设施投资", "交通", "水利", "铁路", "公路", "重大项目开工", "投资拉动"),
        ),
        incoming=_stance(
            "network",
            "新质生产力联网",
            ("六张网", "重大工程", "新质生产力", "跨区", "新型政策性金融工具", "算力", "电网"),
        ),
        question="稳投资靠地方修路架桥，还是靠中央统筹的跨区网络？",
    ),
    Domain(
        key="local_finance",
        label="地方财政与化债",
        previous=_stance(
            "leverage",
            "举债扩表",
            ("专项债", "隐性债务", "融资平台", "土地出让", "卖地", "举债", "城投"),
        ),
        incoming=_stance(
            "cashflow",
            "存量资产造血",
            (
                "零基预算",
                "三保",
                "公用事业价格",
                "存量资产",
                "现金流",
                "融资平台退出",
                "转移支付",
                "资产盘活",
            ),
        ),
        question="地方账本靠继续举债扩表，还是靠砍支出、让存量资产自己造现金流？",
    ),
    Domain(
        key="capital_market",
        label="资本市场",
        previous=_stance(
            "financing",
            "为募资服务",
            ("投融资综合改革", "直接融资", "注册制", "首发", "上市融资", "提高直接融资比重"),
        ),
        incoming=_stance(
            "stability",
            "为稳定服务",
            ("稳市机制", "中长期资金", "社保基金", "保险资金", "平稳健康", "投资者保护", "稳市"),
        ),
        question="二级市场的任务是替企业募资，还是替金融安全与居民财富稳住波动？",
    ),
    Domain(
        key="innovation_capital",
        label="创新与资本来源",
        previous=_stance(
            "market_vc",
            "市场化风投引领",
            ("社会资本", "创业投资", "风险投资", "外资研发", "国际科创中心", "创投"),
        ),
        incoming=_stance(
            "state_capital",
            "国资金融带动",
            ("原始创新", "知识产权", "无形资产", "耐心资本", "科技金融", "国资", "央企"),
        ),
        question="长周期创新靠市场化 VC，还是靠国资金融接手？",
    ),
    Domain(
        key="regional",
        label="区域布局",
        previous=_stance(
            "big_provinces",
            "大省挑大梁",
            ("经济大省", "挑大梁", "东部", "都市圈", "县域", "城市群"),
        ),
        incoming=_stance(
            "west",
            "西部与高载能西移",
            ("西部", "高载能", "找矿", "新能源富集", "产业转移", "碳双控", "腹地"),
        ),
        question="产业纵深继续压在东部大省，还是往西部与能源富集地区挪？",
    ),
    Domain(
        key="trade",
        label="外贸外资",
        previous=_stance(
            "export",
            "出口与顺差",
            ("出口", "自贸试验区", "自贸港", "稳外贸", "顺差", "服务出口", "外商"),
        ),
        incoming=_stance(
            "import",
            "扩进口与人民币国际化",
            ("扩大进口", "贸易平衡", "人民币国际化", "进口", "关税", "经贸摩擦"),
        ),
        question="对外经贸是继续冲出口攒顺差，还是扩进口换缓冲、推人民币出去？",
    ),
    Domain(
        key="green",
        label="绿色转型",
        previous=_stance(
            "energy_cap",
            "能耗双控",
            ("能耗双控", "碳达峰", "节能减排", "淘汰落后"),
        ),
        incoming=_stance(
            "carbon_cap",
            "碳排放双控",
            ("碳排放双控", "绿电", "新能源", "碳市场", "绿色低碳", "新型能源体系"),
        ),
        question="绿色约束还按能耗总量卡，还是改为按碳排放卡、给绿电让路？",
    ),
)


QUALIFIERS: tuple[Qualifier, ...] = (
    Qualifier(
        key="housing_target",
        label="房地产目标措辞",
        options=(("止跌回稳", 3), ("着力稳定", 2), ("努力稳住", 1), ("持续用力推动房地产市场止跌回稳", 3)),
        near="房地产|楼市|住房|房价",
    ),
    Qualifier(
        key="fiscal_stance",
        label="财政政策力度",
        options=(("更加积极", 3), ("积极有为", 2), ("积极", 2), ("稳健", 1)),
        near="财政",
    ),
    Qualifier(
        key="monetary_stance",
        label="货币政策取向",
        options=(("适度宽松", 3), ("稳健", 2), ("从紧", 1)),
        near="货币政策",
    ),
    Qualifier(
        key="deficit_wording",
        label="赤字与债务表述",
        options=(
            ("保持必要的财政赤字", 2),
            ("保持适当的财政赤字", 1),
            ("必要的财政赤字", 2),
            ("适当的财政赤字", 1),
        ),
        near="赤字",
    ),
    Qualifier(
        key="platform_exit",
        label="融资平台退出要求",
        options=(("确保融资平台按时退出", 2), ("推动融资平台改革转型", 1)),
        near="融资平台",
    ),
)


@dataclass
class _YearTerms:
    year: int
    policy_id: int
    text: str
    paragraphs: list[Paragraph] = field(default_factory=list)


def _count_term(text: str, term: str) -> int:
    return text.count(term) if term else 0


def _stance_hits(text: str, stance: Stance) -> tuple[int, list[dict[str, Any]]]:
    terms: list[dict[str, Any]] = []
    total = 0
    for term in stance.terms:
        hits = _count_term(text, term)
        if hits:
            terms.append({"term": term, "hits": hits})
            total += hits
    terms.sort(key=lambda item: (-item["hits"], -len(item["term"])))
    return total, terms[:MAX_TERMS_PER_STANCE]


def _heading(paragraph: Paragraph) -> str:
    body = paragraph.text.strip()
    match = _SENTENCE_END.search(body[: HEADING_CHARS + 12])
    if match and match.start() <= HEADING_CHARS + 12:
        body = body[: match.start()]
    return body[:HEADING_CHARS]


def _domain_location(record: _YearTerms, domain: Domain) -> dict[str, Any] | None:
    terms = (*domain.previous.terms, *domain.incoming.terms)
    best: tuple[int, Paragraph] | None = None
    for paragraph in record.paragraphs:
        hits = sum(_count_term(paragraph.text, term) for term in terms)
        if hits and (best is None or hits > best[0]):
            best = (hits, paragraph)
    if best is None:
        return None
    return {"year": record.year, "index": best[1].index, "heading": _heading(best[1]), "hits": best[0]}


def _turn(
    years: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Compare the last two years of one domain and decide whether it turned."""
    if len(years) < 2:
        return None
    previous, current = years[-2], years[-1]
    a_previous, b_previous = previous["a_hits"], previous["b_hits"]
    a_current, b_current = current["a_hits"], current["b_hits"]
    lead_previous = a_previous - b_previous
    lead_current = a_current - b_current
    flipped = lead_previous > 0 > lead_current or lead_previous < 0 < lead_current
    strength = abs(lead_previous) + abs(lead_current)
    if flipped and strength >= MIN_FLIP_STRENGTH:
        kind = "flip"
    elif not flipped and abs(lead_current) - abs(lead_previous) >= MIN_SHIFT_STRENGTH:
        kind = "shift"
    else:
        return None
    toward_previous = lead_current > lead_previous
    return {
        "kind": kind,
        "direction": "previous" if toward_previous else "incoming",
        "strength": strength,
        "lead_previous": lead_previous,
        "lead_current": lead_current,
        "from_year": previous["year"],
        "to_year": current["year"],
    }


def _near_subject(text: str, start: int, end: int, subject: str | None) -> bool:
    if not subject:
        return True
    window = text[max(0, start - QUALIFIER_WINDOW) : end + QUALIFIER_WINDOW]
    return re.search(subject, window) is not None


def _qualifier_year(record: _YearTerms, qualifier: Qualifier) -> dict[str, Any] | None:
    """Longest option wins among occurrences that sit next to the qualifier's subject."""
    text = record.text
    best: tuple[int, str, int] | None = None
    for phrase, level in qualifier.options:
        start = text.find(phrase)
        while start != -1:
            if _near_subject(text, start, start + len(phrase), qualifier.near):
                if (
                    best is None
                    or len(phrase) > len(best[1])
                    or (len(phrase) == len(best[1]) and level > best[0])
                ):
                    best = (level, phrase, text.count(phrase))
                break
            start = text.find(phrase, start + 1)
    if best is None:
        return None
    return {"year": record.year, "phrase": best[1], "level": best[0], "hits": best[2]}


def _domain_terms() -> tuple[str, ...]:
    terms: list[str] = []
    for domain in DOMAINS:
        terms.extend(domain.previous.terms)
        terms.extend(domain.incoming.terms)
    return tuple(terms)


DOMAIN_TERMS = _domain_terms()


def _is_rewrite(candidate: str, current_text: str, *, threshold: float = 0.62) -> bool:
    """A cut that is really a reworded sentence belongs to the diff, not to this list."""
    for sentence in _SENTENCE_END.split(current_text):
        other = sentence.strip()
        if not other:
            continue
        if abs(len(other) - len(candidate)) > max(len(candidate), len(other)) * 0.5:
            continue
        if SequenceMatcher(None, candidate, other).ratio() >= threshold:
            return True
    return False


def _cut_sentences(current: _YearTerms, previous: _YearTerms, *, limit: int = 6) -> list[dict[str, Any]]:
    """Policy sentences that existed last year and vanished this year.

    Three filters keep the list quotable: the sentence must be long enough to
    carry a policy, must mention at least one tracked domain term (which drops
    attendee lists and boilerplate), and must not be a rewrite of a sentence that
    is still there.
    """
    cuts: list[dict[str, Any]] = []
    for paragraph in previous.paragraphs:
        for sentence in _SENTENCE_END.split(paragraph.text):
            candidate = sentence.strip()
            if han_chars(candidate) < MIN_CUT_HAN or han_chars(candidate) < 24:
                continue
            if candidate in current.text:
                continue
            if not any(term in candidate for term in DOMAIN_TERMS):
                continue
            if _is_rewrite(candidate, current.text):
                continue
            cuts.append({"year": previous.year, "text": candidate, "han_chars": han_chars(candidate)})
    cuts.sort(key=lambda item: -item["han_chars"])
    return cuts[:limit]


def _align_years(meetings: list[MeetingRecord], current: MeetingRecord) -> list[MeetingRecord]:
    """Up to ``WINDOW_YEARS`` meetings of the same series, one per year, ending at ``current``."""
    same_series = [
        meeting
        for meeting in meetings
        if meeting.series == current.series
        and (meeting.occurred_on, meeting.published_at) <= (current.occurred_on, current.published_at)
    ]
    by_year: dict[int, MeetingRecord] = {}
    for meeting in same_series:
        year = meeting.occurred_on.year
        existing = by_year.get(year)
        if existing is None or (existing.occurred_on, existing.published_at) < (
            meeting.occurred_on,
            meeting.published_at,
        ):
            by_year[year] = meeting
    ordered = [by_year[year] for year in sorted(by_year) if year <= current.occurred_on.year]
    return ordered[-WINDOW_YEARS:]


def build_rotation(
    meetings: list[MeetingRecord],
    current: MeetingRecord,
    *,
    diff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute the three-year stance-rotation evidence for one meeting.

    ``meetings`` may be the full history; only the same series and the calendar
    years up to ``current`` are used, so a Politburo record can never leak into a
    CEWC window.
    """
    window = _align_years(meetings, current)
    records = [
        _YearTerms(
            year=meeting.occurred_on.year,
            policy_id=meeting.policy_id,
            text=meeting.content_text,
            paragraphs=paragraphs(meeting.content_text),
        )
        for meeting in window
    ]

    domains: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    for domain in DOMAINS:
        per_year: list[dict[str, Any]] = []
        locations: list[dict[str, Any]] = []
        for record in records:
            a_hits, a_terms = _stance_hits(record.text, domain.previous)
            b_hits, b_terms = _stance_hits(record.text, domain.incoming)
            per_year.append(
                {
                    "year": record.year,
                    "policy_id": record.policy_id,
                    "a_hits": a_hits,
                    "b_hits": b_hits,
                    "a_terms": a_terms,
                    "b_terms": b_terms,
                }
            )
            location = _domain_location(record, domain)
            if location is not None:
                locations.append(location)
        turn = _turn(per_year)
        moved = len({(item["index"], item["heading"]) for item in locations}) > 1
        entry = {
            "key": domain.key,
            "label": domain.label,
            "previous": domain.previous.label,
            "incoming": domain.incoming.label,
            "question": domain.question,
            "years": per_year,
            "sections": locations,
            "moved": moved,
            "turn": turn,
        }
        domains.append(entry)
        if turn is not None:
            candidates.append(
                {
                    "domain": domain.key,
                    "label": domain.label,
                    "from": domain.previous.label
                    if turn["direction"] == "incoming"
                    else domain.incoming.label,
                    "to": domain.incoming.label if turn["direction"] == "incoming" else domain.previous.label,
                    "question": domain.question,
                    "kind": turn["kind"],
                    "strength": turn["strength"],
                    "from_year": turn["from_year"],
                    "to_year": turn["to_year"],
                    "evidence_previous": per_year[-2]["a_terms"]
                    if turn["direction"] == "incoming"
                    else per_year[-2]["b_terms"],
                    "evidence_current": per_year[-1]["b_terms"]
                    if turn["direction"] == "incoming"
                    else per_year[-1]["a_terms"],
                    "sections": locations,
                }
            )

    candidates.sort(key=lambda item: (-item["strength"], item["domain"]))

    qualifiers: list[dict[str, Any]] = []
    for qualifier in QUALIFIERS:
        values = [value for record in records if (value := _qualifier_year(record, qualifier)) is not None]
        if not values:
            continue
        delta = None
        direction = "flat"
        if len(values) >= 2:
            delta = values[-1]["level"] - values[-2]["level"]
            direction = "upgrade" if delta > 0 else ("downgrade" if delta < 0 else "flat")
        qualifiers.append(
            {
                "key": qualifier.key,
                "label": qualifier.label,
                "years": values,
                "delta": delta,
                "direction": direction,
            }
        )

    cuts: list[dict[str, Any]] = []
    if len(records) >= 2:
        cuts = _cut_sentences(records[-1], records[-2])

    first_use = list((diff or {}).get("first_use") or [])[:12]
    disappeared = list((diff or {}).get("disappeared") or [])[:12]

    return {
        "version": ROTATION_VERSION,
        "series": current.series,
        "series_label": SERIES_LABELS.get(current.series, SERIES_LABELS["politburo"]),
        "window_years": WINDOW_YEARS,
        "years": [
            {
                "year": meeting.occurred_on.year,
                "policy_id": meeting.policy_id,
                "title": meeting.title,
                "occurred_on": meeting.occurred_on.isoformat(),
                "han_chars": meeting.han_chars,
            }
            for meeting in window
        ],
        "domains": domains,
        "candidates": candidates[:MAX_CANDIDATES],
        "qualifiers": qualifiers,
        "cuts": cuts,
        "first_use": first_use,
        "disappeared": disappeared,
        "coverage": {
            "years": len(records),
            "sufficient": len(records) >= 2,
            "note": "只有 1 场会议时无法判断取向迁移，仅输出词频与限定词。" if len(records) < 2 else "",
        },
    }


def rotation_summary(rotation: dict[str, Any]) -> dict[str, Any]:
    """Small, log-friendly digest used by the task centre."""
    return {
        "years": [item["year"] for item in rotation.get("years", [])],
        "candidates": len(rotation.get("candidates", [])),
        "qualifier_changes": [
            item["key"] for item in rotation.get("qualifiers", []) if item.get("direction") != "flat"
        ],
        "cuts": len(rotation.get("cuts", [])),
    }


def format_rotation_markdown(rotation: dict[str, Any]) -> str:
    """Render the script layer as a Markdown report (used by the CLI script)."""
    years = rotation.get("years", [])
    header = " | ".join(str(item["year"]) for item in years)
    lines = [
        f"# {rotation.get('series_label', '')} 取向迁移（{years[0]['year'] if years else '-'}"
        f"–{years[-1]['year'] if years else '-'}）",
        "",
        f"| 领域 | 旧取向 | 新取向 | {header} | 判定 |",
        "| --- | --- | --- | " + " | ".join("---" for _ in years) + " | --- |",
    ]
    for domain in rotation.get("domains", []):
        counts = " | ".join(f"{item['a_hits']}/{item['b_hits']}" for item in domain["years"])
        turn = domain.get("turn")
        verdict = "—"
        if turn:
            verdict = (
                f"{'翻转' if turn['kind'] == 'flip' else '强化'}"
                f"（{turn['from_year']}→{turn['to_year']}，强度 {turn['strength']}）"
            )
        lines.append(
            f"| {domain['label']} | {domain['previous']} | {domain['incoming']} | {counts} | {verdict} |"
        )
    lines.append("")
    if rotation.get("candidates"):
        lines.append("## 候选转向")
        for item in rotation["candidates"]:
            lines.append(
                f"- **{item['label']}**：{item['from']} → {item['to']}"
                f"（{item['kind']}，强度 {item['strength']}）— {item['question']}"
            )
        lines.append("")
    changed = [item for item in rotation.get("qualifiers", []) if item.get("direction") != "flat"]
    if changed:
        lines.append("## 限定词升降")
        for item in changed:
            trail = " → ".join(f"{value['year']} {value['phrase']}" for value in item["years"])
            lines.append(f"- {item['label']}：{trail}（{item['direction']}）")
        lines.append("")
    if rotation.get("cuts"):
        lines.append("## 今年被删掉的整句")
        for item in rotation["cuts"]:
            lines.append(f"- {item['year']}：{item['text']}")
        lines.append("")
    return "\n".join(lines)
