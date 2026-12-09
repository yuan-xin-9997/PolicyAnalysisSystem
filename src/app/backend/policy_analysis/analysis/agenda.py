"""Agenda scoping for sentiment scoring.

A Politburo communique can carry several agendas at once: economic work, party
discipline, legislation, disaster response, personnel. Scoring the whole text on
a "development ↔ security" axis therefore mixes incomparable material — a
meeting that adds a discipline block reads as "more security-leaning" purely
because ``纪律``/``腐败`` are security words.

This module decides what part of a communique the score is allowed to see, and
classifies meetings that have no economic agenda at all so they can be kept off
the axis instead of being scored misleadingly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

POLITBURO_CATEGORY_CODE = "politburo_meeting"

AGENDA_ECONOMIC = "economic"
AGENDA_NON_ECONOMIC = "non_economic"
AGENDA_UNSPECIFIED = "unspecified"

AGENDA_LABELS = {
    AGENDA_ECONOMIC: "经济议程",
    AGENDA_NON_ECONOMIC: "非经济议程",
    AGENDA_UNSPECIFIED: "未区分议程",
}

# A paragraph carrying these is core economic policy even if it also mentions
# emergency work. The July communique's risk section talks about 房地产/化债 while
# also referencing 防汛, and it must stay on the economic side.
STRONG_ECONOMIC = re.compile(
    r"房地产|资本市场|财政|货币|金融|中小金融机构|化债|债务|消费|投资|就业"
    r"|产业|外贸|外资|市场主体|民营|内需|重大工程|专项债|减税"
)
DISCIPLINE = re.compile(r"中央纪委|党风廉政|纪检监察|反腐败|全面从严治党|巡视|纪律检查|八项规定|换届纪律")
# Non-economic agendas that are not party discipline (legislation, emergency
# response, personnel) — checked after the economic markers above.
NON_ECONOMIC = re.compile(
    r"中央纪委|党风廉政|纪检监察|反腐败|全面从严治党|巡视|纪律检查|八项规定|换届纪律"
    r"|依法治国|法治体系|法治国家|依法执政|党领导立法"
    r"|防汛|抗旱|抢险救援|灾害|抗震|应急抢险|恢复重建"
    r"|职务调整|任免"
)
ECONOMIC = re.compile(
    r"经济|财政|货币|金融|市场|产业|就业|消费|投资|外贸|外资|房地产|资本市场"
    r"|改革|开放|科技|创新|民生|预期|需求|企业|发展|生产|供给|收入|债务|风险"
)
# The opening paragraph is a table of contents: it lists the agendas and says
# nothing about policy direction.
AGENDA_OPENING = re.compile(r"(召开|举行)会议")
AGENDA_LISTING = re.compile(r"分析研究|听取|审议|研究部署|决定召开|部署")
FOOTER = re.compile(r"(【纠错】|【责任编辑|责任编辑[：:]|阅读下一篇)")

MIN_ECONOMIC_HAN = 40


@dataclass(frozen=True)
class AgendaScope:
    kind: str
    text: str
    reason: str
    paragraphs: int
    economic_paragraphs: int

    @property
    def scored(self) -> bool:
        return self.kind in {AGENDA_ECONOMIC, AGENDA_UNSPECIFIED}

    @property
    def label(self) -> str:
        return AGENDA_LABELS.get(self.kind, self.kind)


def han_chars(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def split_paragraphs(content: str) -> list[str]:
    lines = []
    for raw in content.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if line and not FOOTER.search(line):
            lines.append(line)
    return lines


def classify_paragraph(paragraph: str) -> str:
    """Return ``opening`` / ``non_economic`` / ``economic`` / ``other``.

    Order matters: party-discipline wording always excludes a paragraph, but
    strong economic markers beat emergency/legislation wording, because the risk
    section of an economic meeting routinely mentions 防汛 or 安全生产.
    """
    if AGENDA_OPENING.search(paragraph) and AGENDA_LISTING.search(paragraph):
        return "opening"
    if DISCIPLINE.search(paragraph):
        return AGENDA_NON_ECONOMIC
    if STRONG_ECONOMIC.search(paragraph):
        return AGENDA_ECONOMIC
    if NON_ECONOMIC.search(paragraph):
        return AGENDA_NON_ECONOMIC
    if ECONOMIC.search(paragraph):
        return AGENDA_ECONOMIC
    return "other"


def scope_text(content: str) -> AgendaScope:
    """Keep only the economic paragraphs of a Politburo communique."""
    candidates = split_paragraphs(content)
    if not candidates:
        return AgendaScope(AGENDA_UNSPECIFIED, content, "正文为空", 0, 0)

    economic: list[str] = []
    non_economic: list[str] = []
    for paragraph in candidates:
        kind = classify_paragraph(paragraph)
        if kind == AGENDA_ECONOMIC:
            economic.append(paragraph)
        elif kind == AGENDA_NON_ECONOMIC:
            non_economic.append(paragraph)

    economic_han = sum(han_chars(paragraph) for paragraph in economic)
    if economic_han >= MIN_ECONOMIC_HAN:
        if non_economic:
            reason = (
                f"剔除 {len(non_economic)} 段非经济议程（纪检/法治/应急等），仅计 {len(economic)} 段经济内容"
            )
        else:
            reason = f"全篇为经济议程，计 {len(economic)} 段"
        return AgendaScope(
            AGENDA_ECONOMIC,
            "\n".join(economic),
            reason,
            len(candidates),
            len(economic),
        )
    reason = (
        "未识别到经济议程（非经济会议，不计入发展↔安全轴）"
        if non_economic
        else "正文过短或未匹配到经济议程（不计入发展↔安全轴）"
    )
    return AgendaScope(AGENDA_NON_ECONOMIC, "", reason, len(candidates), 0)


def scope_for_category(category_code: str, content: str) -> AgendaScope:
    """Agenda scoping only applies where agendas actually mix."""
    if category_code != POLITBURO_CATEGORY_CODE:
        return AgendaScope(AGENDA_UNSPECIFIED, content, "该类别的通稿不区分议程", 0, 0)
    return scope_text(content)


__all__ = [
    "AGENDA_ECONOMIC",
    "AGENDA_LABELS",
    "AGENDA_NON_ECONOMIC",
    "AGENDA_UNSPECIFIED",
    "AgendaScope",
    "classify_paragraph",
    "han_chars",
    "scope_for_category",
    "scope_text",
    "split_paragraphs",
]
