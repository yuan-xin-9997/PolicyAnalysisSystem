from __future__ import annotations

from policy_analysis.analysis.sentiment import (
    SENTIMENT_BALANCED,
    SENTIMENT_DEVELOPMENT,
    SENTIMENT_SECURITY,
    analyze_sentiment,
)

SECURITY_TEXT = (
    "会议研究部署防汛抗旱工作，要求树牢底线思维，确保防洪安全，"
    "高度重视旱涝急转风险，强化隐患排查，做好抢险救援和灾害防护。"
    "要维护人民群众生命财产安全和社会大局稳定。"
)
DEVELOPMENT_TEXT = (
    "会议分析研究当前经济形势和经济工作，强调发展新质生产力，"
    "推动资本市场、科技创新和产业升级，扩大投资和消费需求，"
    "深化改革开放，促进民营经济和金融高质量发展。"
)


def test_security_language_scores_security() -> None:
    result = analyze_sentiment("研究部署防汛抗旱工作", SECURITY_TEXT)

    assert result.label == SENTIMENT_SECURITY
    assert result.score < 0
    assert result.development_count == 0
    assert result.security_count > 0
    assert result.development_terms == ()
    assert result.security_terms[0].term in {"防汛", "安全", "风险", "排查"}


def test_development_language_scores_development() -> None:
    result = analyze_sentiment("分析研究当前经济形势和经济工作", DEVELOPMENT_TEXT)

    assert result.label == SENTIMENT_DEVELOPMENT
    assert result.score > 0
    assert result.development_count > result.security_count
    assert result.development_terms[0].count >= 1


def test_balanced_or_empty_language_is_neutral() -> None:
    balanced = analyze_sentiment("发展", "安全")
    empty = analyze_sentiment("会议还研究了其他事项", "会议还研究了其他事项。")

    assert balanced.label == SENTIMENT_BALANCED
    assert balanced.score == 0
    assert empty.label == SENTIMENT_BALANCED
    assert empty.score == 0
    assert empty.development_terms == ()
    assert empty.security_terms == ()


def test_custom_keywords_override_defaults_for_one_category() -> None:
    result = analyze_sentiment(
        "人工智能产业规划",
        "人工智能是核心，产业是基础。",
        development_keywords=("人工智能",),
        security_keywords=(),
    )

    assert result.label == SENTIMENT_DEVELOPMENT
    assert result.score == 100
    assert result.development_count == 2
    assert result.security_count == 0
    assert result.development_terms[0].term == "人工智能"


def test_default_lexicon_keeps_the_area_economy_phrase() -> None:
    result = analyze_sentiment("", "经济大省挑大梁，勇挑大梁。")

    assert result.label == SENTIMENT_DEVELOPMENT
    assert {term.term for term in result.development_terms} >= {"挑大梁", "经济"}
    assert result.development_terms[0].term == "挑大梁"
    assert result.development_terms[0].count == 2


def test_default_lexicon_distinguishes_growth_from_risk_language() -> None:
    growth = analyze_sentiment("", "稳定预期，扩大内需。")
    risk = analyze_sentiment("", "守住不发生系统性风险底线，严防风险外溢。")

    assert growth.security_count == 0
    assert growth.development_count == 2
    assert risk.security_count == 3
    assert {term.term for term in growth.development_terms} >= {"稳定预期", "扩大内需"}
    assert {term.term for term in risk.security_terms} >= {"系统性风险", "风险外溢"}
