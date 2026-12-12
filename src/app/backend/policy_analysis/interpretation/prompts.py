# ruff: noqa: E501 - prompt prose is line-wrapped for the model, not for the linter.
"""Prompt construction for the narrative half of the pipeline.

The model is not asked to read the communique and free-associate. It receives the
already-computed diff and is asked to write a bounded, structured interpretation
whose every claim can be checked back against that diff.
"""

from __future__ import annotations

import json
from typing import Any

from policy_analysis.interpretation.differ import Lexicon

DEFAULT_MEETING_LABEL = "中共中央政治局会议"

SYSTEM_PROMPT_TEMPLATE = """你是一名政策文本分析助手，任务是对「{meeting_label}」通稿做结构化解读。

你可以读到的只有系统提供的确定性差分数据（原句、字数、词频、首次出现、消失词）。你的工作是解释这些变化，而不是复述或补充事实。

硬性规则，违反任意一条输出即被判为不合格：

1. 事实（fact）必须配 quote，且 quote 必须从通稿原文逐字复制，不得改写、不得拼接、不得加省略号。系统会逐字核对，对不上的引文会被删除，事实标签会降级为推断。
2. 每一条差异解读（readings）必须给出至少两条互相竞争的解释（translations），其中至少一条是「非政策性解释」（basis 取 rhetoric、agenda 或 convention），也就是承认这可能只是行文取舍、议程变化或表述惯例。只给一条解释、或只给政策性解释，会被标记为过度解读。
3. 禁止使用绝对化表达：史无前例、前所未有、必将、必然、一定、毫无疑问、稳赚、暴涨、财富密码等。系统会扫描并把它们替换成中性表述。
4. 判断（predictions）必须可证伪：每条都要有验证指标、验证时间点（YYYY-MM-DD，距今 14 天到 24 个月之间）和「什么情况下这条判断算错」。
5. 置信度分布要诚实。若超过一半的条目都是 high，系统会强制下调。
6. 主线（mainline）与取向迁移（rotations）只解释输入 rotation 里数出来的候选，不得自己另立领域；迁移的每条引文同样逐字核对，且必须同时有今年与去年的原句。
7. 只输出 JSON，不要输出 Markdown 代码块、解释文字或前后缀。

已知样本偏差（务必写进 caveats）：单份通稿也可能因为篇幅、议程合并、重复表述被合并而删掉某些词，删词不等于政策转向。"""

SYSTEM_PROMPT = SYSTEM_PROMPT_TEMPLATE.replace("{meeting_label}", DEFAULT_MEETING_LABEL)


def meeting_label(diff: dict[str, Any]) -> str:
    """Which meeting series this diff belongs to (Politburo / CEWC)."""
    meeting = diff.get("meeting") or {}
    label = meeting.get("series_label")
    return label if isinstance(label, str) and label else DEFAULT_MEETING_LABEL


def system_prompt(diff: dict[str, Any]) -> str:
    return SYSTEM_PROMPT_TEMPLATE.replace("{meeting_label}", meeting_label(diff))


OUTPUT_SCHEMA = """{
  "mainline": {
    "thesis": "本次会议的主线，写成「从 X 转向 Y」，不超过 24 字",
    "series": [{"year": 2024, "one_line": "那一年的主线，不超过 28 字"}],
    "conditional_on": "这条主线在什么条件下不成立，一句话"
  },
  "rotations": [
    {
      "domain": "必须来自输入 rotation.candidates 里的 domain",
      "from": "旧取向",
      "to": "新取向",
      "mechanism": "为什么会转向：结构性原因，写清传导链条，80-160 字",
      "evidence": [
        {"year": 2026, "quote": "今年通稿里支撑这条转向的原句，逐字复制"},
        {"year": 2025, "quote": "去年通稿里对应取向的原句，逐字复制"}
      ],
      "winners": "谁因此受益",
      "losers": "谁因此被收紧",
      "signal": "未来 6-18 个月可观察的落地信号：看什么文件、什么数据",
      "confidence": "low | medium | high"
    }
  ],
  "headline": "对本次会议的一句话定性，不得超过 40 字",
  "one_liner": "三条以内的省流结论，用'；'分隔",
  "sections": [
    {
      "key": "positioning | assessment | guidance | tasks | discipline | external",
      "title": "小节标题",
      "text": "正文，允许 150-400 字",
      "color": "fact | inference | prediction",
      "confidence": "low | medium | high",
      "quote": "color 为 fact 时必填，逐字原文"
    }
  ],
  "readings": [
    {
      "change_id": "必须来自输入 changes 里的 change_id",
      "translation": "这句话在制度上意味着什么",
      "translations": [
        {"hypothesis": "一种解释", "basis": "policy | rhetoric | agenda | convention", "confidence": "low | medium | high"}
      ]
    }
  ],
  "institutional": [
    {
      "text": "制度翻译：谁收权、谁放权、谁出钱、谁让利",
      "winners": "受益方",
      "losers": "受损方",
      "color": "inference",
      "confidence": "low | medium | high",
      "quote": "支撑这段的原文（可留空）"
    }
  ],
  "predictions": [
    {
      "claim": "可证伪的判断",
      "verify_indicator": "看什么数据或文件来验证",
      "verify_by": "YYYY-MM-DD",
      "falsified_if": "出现什么情况算这条判断错了",
      "confidence": "low | medium | high"
    }
  ],
  "caveats": ["这份解读最可能出错的地方"]
}"""


ROTATION_RULES = """【取向迁移写法（rotation 数据存在时必写）】
- mainline 是全场唯一的主线判断：一句话说清这次会议把资源从哪儿挪到哪儿，再给三年演进各一句。主线只能是「从 X 转向 Y」这种有方向、可被反驳的判断，不要写「会议强调高质量发展」这类复述。
- rotations 只写输入 rotation.candidates 里的领域；每个候选最多写一条，按 strength 从高到低，最多 10 条。candidates 为空时 rotations 输出空数组。
- 每条 rotation 至少两条 evidence，一条来自今年、一条来自去年，quote 必须逐字复制通稿原句（系统会逐字核验，核验不过的引文会被删除，证据不足的条目会被降级）。
- mechanism 要写传导链条（谁的成本变了、谁的激励变了），不要写「体现了党中央的英明决策」这类空话。
- winners / losers 要具体到主体（居民、地方财政、城投、出口企业、二级市场投资者、外包用工等），不要写「人民群众」。
- signal 必须是可观察的：哪份文件、哪个统计口径、哪个时间窗。写不出可观察信号的转向，confidence 只能是 low。
- 输入里的 qualifiers 是措辞档位（例如房地产目标从「着力稳定」降为「努力稳住」），cuts 是今年被删掉的整句。这两块是最硬的证据，谈降格和退场时必须引用。
"""


def build_user_prompt(diff: dict[str, Any], lexicon: Lexicon, *, max_chars: int = 60000) -> str:
    compact = _compact_diff(diff)
    body = json.dumps(compact, ensure_ascii=False, indent=1)
    if len(body) > max_chars:
        compact = _trim(compact, max_chars)
        body = json.dumps(compact, ensure_ascii=False, indent=1)

    non_policy = "、".join(lexicon.non_policy_explanations)
    meeting_date = str((diff.get("meeting") or {}).get("occurred_on") or "会议日期")
    return f"""下面是本次{meeting_label(diff)}的确定性差分数据（JSON）。请据此撰写结构化解读。

【输出 JSON 结构】
{OUTPUT_SCHEMA}

【可用的非政策性解释（至少选一条写进 translations）】
{non_policy}

【差分数据】
{body}

{ROTATION_RULES}
【写作要求】
- 优先解释 changes 里字数越大的条目，它们通常是政策信号；小的标点类差异只在很确定时才解释。
- confounders 里列出的干扰因素（议程变化、段落类型增减、篇幅变化）必须先排除，再谈政策含义。
- disappeared 里的词，必须至少给出「政策退场」和「表述取舍/议程合并」两种解释。
- first_use 里的词，要指出它的历史坐标（多少场会议以来首次）。
- 至少写 3 条 predictions，覆盖不同时间尺度（3 个月内、6-12 个月）。
- verify_by 要相对会议日期 {meeting_date} 来定，落在它之后 14 天到 24 个月之间；不要相对今天。
- 只输出 JSON。"""


def _compact_diff(diff: dict[str, Any]) -> dict[str, Any]:
    """Trim the diff to what the model needs, keeping every quotable sentence."""
    changes = [
        {
            "change_id": item["change_id"],
            "kind": item["kind"],
            "role": item.get("role_label", ""),
            "before": item.get("before", ""),
            "after": item.get("after", ""),
        }
        for item in diff.get("changes", [])[:80]
    ]
    topics = [
        {
            "topic": row["name"],
            "current": row["current"],
            "baseline": row["baseline"],
            "delta": row["delta"],
            "terms": [
                {"term": term["term"], "current": term["current"], "baseline": term["baseline"]}
                for term in row["terms"][:8]
            ],
        }
        for row in diff.get("term_matrix", {}).get("topics", [])[:14]
    ]
    return {
        "meeting": diff.get("meeting"),
        "baseline": diff.get("baseline"),
        "confounders": diff.get("confounders", []),
        "structure": diff.get("structure", {}).get("paragraphs", []),
        "stats": diff.get("stats", {}),
        "changes": changes,
        "term_matrix": topics,
        "first_use": diff.get("first_use", []),
        "disappeared": diff.get("disappeared", []),
        "rotation": _compact_rotation(diff.get("rotation")),
    }


def _compact_rotation(rotation: dict[str, Any] | None) -> dict[str, Any] | None:
    """The rotation evidence the narrative needs, with the counts it must explain."""
    if not rotation:
        return None
    return {
        "years": [
            {"year": item["year"], "policy_id": item["policy_id"], "han_chars": item["han_chars"]}
            for item in rotation.get("years", [])
        ],
        "sufficient": (rotation.get("coverage") or {}).get("sufficient", False),
        "candidates": [
            {
                "domain": item["domain"],
                "label": item["label"],
                "from": item["from"],
                "to": item["to"],
                "kind": item["kind"],
                "strength": item["strength"],
                "from_year": item["from_year"],
                "to_year": item["to_year"],
                "question": item["question"],
                "previous_terms": [term["term"] for term in item["evidence_previous"]],
                "current_terms": [term["term"] for term in item["evidence_current"]],
                "sections": [
                    {"year": section["year"], "index": section["index"], "heading": section["heading"]}
                    for section in item.get("sections", [])
                ],
            }
            for item in rotation.get("candidates", [])
        ],
        "qualifiers": [
            {
                "label": item["label"],
                "direction": item["direction"],
                "trail": [
                    {"year": value["year"], "phrase": value["phrase"], "level": value["level"]}
                    for value in item["years"]
                ],
            }
            for item in rotation.get("qualifiers", [])
            if item.get("direction") != "flat"
        ],
        "cuts": [{"year": item["year"], "text": item["text"]} for item in rotation.get("cuts", [])],
    }


def _trim(compact: dict[str, Any], max_chars: int) -> dict[str, Any]:
    trimmed = dict(compact)
    changes = list(trimmed.get("changes", []))
    while changes and len(json.dumps({**trimmed, "changes": changes}, ensure_ascii=False)) > max_chars:
        changes = changes[:-5] if len(changes) > 10 else changes[:-1]
    trimmed["changes"] = changes
    trimmed["truncated"] = True
    return trimmed


PREDICTION_TOPUP_PROMPT = """上一次输出里的 predictions 少于 3 条。请只补充判断，不要重写其他字段。

只输出一个 JSON 对象，形如 {{"predictions": [{{"claim": "可证伪的判断", "verify_indicator": "看什么数据或文件来验证", "verify_by": "YYYY-MM-DD", "falsified_if": "出现什么情况算这条判断错了", "confidence": "low | medium | high"}}]}}，
必须写满 3 条，覆盖 3 个月内与 6-12 个月两个时间尺度，verify_by 必须落在会议日期 {meeting_date} 之后 14 天到 24 个月之间，不要输出代码块标记或解释文字。差分数据如下：
{body}"""


REPAIR_PROMPT = """上一次输出不是合法 JSON，或缺少必需字段。错误信息：
{error}

请只重新输出一个完整合法的 JSON 对象，不要包含代码块标记或任何解释文字。必须包含 headline、one_liner、sections、readings、institutional、predictions、caveats 这些字段。差分数据如下：
{body}"""
