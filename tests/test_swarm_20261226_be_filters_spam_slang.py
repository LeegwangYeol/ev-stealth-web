"""Regression tests for spam_filter financial term span subsumption fix."""

from __future__ import annotations

from filters.spam_filter import (
    FINANCIAL_SPECULATION_TERMS,
    SpamFilter,
    _BOUNDED_FINANCIAL_REGEXES,
    _filter_non_subsumed_terms,
)


def test_juga_compound_subsumption_without_whitespace() -> None:
    """'주가' match spans must not include preceding Hangul chars that break subsumption."""
    for text in ("현대차주가전망 보고 있음", "테슬라주가전망 얘기함", "오늘주가전망 정리"):
        matched = _filter_non_subsumed_terms(
            FINANCIAL_SPECULATION_TERMS,
            text,
            bounded_regexes=_BOUNDED_FINANCIAL_REGEXES,
        )
        assert matched == ["주가전망"], f"Unexpected double-match for {text!r}: {matched}"

    matched_target = _filter_non_subsumed_terms(
        FINANCIAL_SPECULATION_TERMS,
        "테슬라목표주가 하향",
        bounded_regexes=_BOUNDED_FINANCIAL_REGEXES,
    )
    assert matched_target == ["목표주가"]


def test_juga_homograph_and_prefix_guards_preserved() -> None:
    """Non-financial '차주가/전기차주가/입주가/거주가/자주가' remain excluded while valid stock terms match."""
    juga_re = _BOUNDED_FINANCIAL_REGEXES["주가"]

    for non_stock in (
        "차주가 직접 신고함",
        "내 차주가 수리함",
        "전기차주가 보조금 받음",
        "하이브리드차주가 문의함",
        "내연기관차주가 기변함",
        "신축 아파트 입주가 시작됨",
        "거주가 불안정함",
        "자주가 아님",
    ):
        assert juga_re.search(non_stock) is None, f"False positive on {non_stock!r}"

    for stock_text in ("주가 하락", "테슬라 주가", "현대차주가 폭락", "기아차주가 상승"):
        m = juga_re.search(stock_text)
        assert m is not None, f"Expected match on {stock_text!r}"
        assert m.group(0) == "주가"


def test_spam_filter_single_compound_juga_not_false_positive() -> None:
    """A single unspaced '주가전망' mention must not trigger the >=2 stock terms discard rule."""
    sf = SpamFilter()

    discarded, _ = sf.evaluate_stage1_noise("현대차주가전망 때문에 기분 별로지만 아이오닉5 단차 점검 다녀옴")
    assert discarded is False

    discarded_spam, reason = sf.evaluate_stage1_noise("현대차주가전망 보고 풀매수 들어갑니다")
    assert discarded_spam is True
    assert "Financial / stock discussion" in reason
