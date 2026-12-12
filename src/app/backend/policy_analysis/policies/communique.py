"""What counts as a meeting communiqué rather than coverage around it.

A collection rule for a meeting category matches on the meeting name, so the
same rule also matches the pieces published alongside the communiqué: side
stories ("与会同志谈…"), commentary, photo galleries and one-paragraph photo
captions. Those pages are long enough to survive a byte-count gate and they
carry the meeting name in the title, but they are reporting *about* the meeting,
not the meeting record. Storing them puts noise in the policy list and, worse,
lets a side story become the baseline for a later comparison.

The interpretation layer already refuses them (see
``interpretation/profiles.py``); this module is the single definition both the
collector and that layer use.
"""

from __future__ import annotations

import re

CEWC_CATEGORY_CODE = "central_economic_work_conference"
CEWC_CATEGORY_NAME = "中央经济工作会议"
POLITBURO_CATEGORY_CODE = "politburo_meeting"
POLITBURO_CATEGORY_NAME = "中央政治局会议"

# A CEWC category can also collect photo captions and short briefs published the
# same day; they are not communiqués and must not become baselines.
MIN_CEWC_COMMUNIQUE_HAN = 600

# Coverage pieces filed under a meeting category. Kept narrow on purpose: a real
# communiqué title never contains these, while every side story does.
SECONDARY_TITLE_MARKERS = (
    "与会同志",
    "侧记",
    "述评",
    "专访",
    "反响",
    "热议",
    "图集",
    "组图",
    "图解",
    "速览",
    "现场丨",
)
# CEWC coverage additionally runs as commentary, recaps and "学习贯彻" pieces
# filed under the same category; those words do appear in genuinely different
# meetings elsewhere ("研究部署学习宣传贯彻…"), so they stay scoped to CEWC.
CEWC_SECONDARY_TITLE_MARKERS = (
    *SECONDARY_TITLE_MARKERS,
    "评论",
    "观察",
    "综述",
    "解读",
    "学习贯彻",
    "图片",
    "视频",
)

_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")


def han_chars(text: str) -> int:
    return len(_HAN.findall(text))


def is_meeting_category(code: str | None, name: str | None) -> bool:
    """Meeting categories are named ``…会议`` and use ``*_meeting`` codes."""

    return bool((name and "会议" in name) or (code and "meeting" in code))


def is_cewc_category(code: str | None, name: str | None) -> bool:
    return code == CEWC_CATEGORY_CODE or name == CEWC_CATEGORY_NAME


def secondary_coverage_reason(
    code: str | None,
    name: str | None,
    title: str,
    content: str,
) -> str | None:
    """Return why this page is not the meeting communiqué, or ``None``.

    The message is shown to operators in the task log, so it names the rule that
    fired instead of only a code.
    """

    if not is_meeting_category(code, name):
        return None
    cewc = is_cewc_category(code, name)
    markers = CEWC_SECONDARY_TITLE_MARKERS if cewc else SECONDARY_TITLE_MARKERS
    for marker in markers:
        if marker in title:
            return f"该篇是会议报道的附带稿件（标题含「{marker}」），不是会议通稿"
    if cewc and han_chars(content) < MIN_CEWC_COMMUNIQUE_HAN:
        counted = han_chars(content)
        return f"该篇正文仅 {counted} 汉字，不足中央经济工作会议通稿的 {MIN_CEWC_COMMUNIQUE_HAN} 字门槛"
    return None
