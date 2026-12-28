"""Regression tests for 2026-12-29 filters/ fixes (spam_filter subsumption & M3 Pro boundary)."""

from __future__ import annotations

import time

from filters.spam_filter import (
    SpamFilter,
    _BOUNDED_FINANCIAL_REGEXES,
    _filter_non_subsumed_terms,
    _find_term_match_spans,
)
from filters.vehicle_matcher import BRAND_TESLA, extract_vehicle_info


def _reference_filter_non_subsumed_terms(terms, text_str, bounded_regexes=None):
    term_spans = []
    for term in terms:
        if not term:
            continue
        spans = _find_term_match_spans(term, text_str, bounded_regexes=bounded_regexes)
        if spans:
            term_spans.append((term, spans))
    if len(term_spans) <= 1:
        return [term for term, _ in term_spans]
    covered = []
    kept = set()
    for term, spans in sorted(term_spans, key=lambda item: len(item[0]), reverse=True):
        fresh = [(s, e) for s, e in spans if not any(cs <= s and e <= ce for cs, ce in covered)]
        if fresh:
            kept.add(term)
            covered.extend(fresh)
    return [term for term, _ in term_spans if term in kept]


def test_filter_non_subsumed_terms_exact_equivalence_and_tied_starts() -> None:
    """Sorted prefix-max subsumption must match reference O(N^2) semantics across overlapping/tied spans."""
    terms = ("주가", "주가전망", "주가전망치", "목표주가", "전망", "매수", "풀매수", "실적")
    samples = [
        "주가전망치 및 목표주가 그리고 주가와 전망 확인",
        "풀매수 후 매수 추가, 현대차주가전망과 실적 발표",
        "목표주가 상향, 주가전망은 보합",
    ]
    for sample in samples:
        assert _filter_non_subsumed_terms(
            terms, sample, bounded_regexes=_BOUNDED_FINANCIAL_REGEXES
        ) == _reference_filter_non_subsumed_terms(
            terms, sample, bounded_regexes=_BOUNDED_FINANCIAL_REGEXES
        )

    # Synthetic tied-start and partial-overlap cases
    assert _filter_non_subsumed_terms(("ab", "abcd", "bc", "cde"), "abcd cde") == ["abcd", "cde"]
    assert _filter_non_subsumed_terms(("a", "ab", "abc"), "abc") == ["abc"]
    assert _filter_non_subsumed_terms(("a", "ab", "abc"), "abc ab") == ["ab", "abc"]


def test_filter_non_subsumed_terms_long_repetitive_input_performance() -> None:
    """Long repetitive 45k-char payloads must complete quickly without O(N^2) blowup."""
    sf = SpamFilter()
    fin_payload = ("주가 배당 공매도 실적 매수 매도 금리 환율 " * 1800)[:45_000]
    pol_payload = ("대통령 국회 여당 야당 총선 대선 정권 탄핵 " * 1800)[:45_000]

    t0 = time.perf_counter()
    fin_matched = _filter_non_subsumed_terms(
        sf.financial_terms, fin_payload, bounded_regexes=_BOUNDED_FINANCIAL_REGEXES
    )
    pol_matched = _filter_non_subsumed_terms(sf.political_terms, pol_payload)
    discarded, _ = sf.evaluate_stage1_noise(fin_payload)
    elapsed = time.perf_counter() - t0

    assert len(fin_matched) >= 5
    assert len(pol_matched) >= 5
    assert discarded is True
    assert elapsed < 0.5, f"_filter_non_subsumed_terms regression: {elapsed:.3f}s"


def test_vehicle_matcher_m3_pro_exclusion_and_trim_boundaries() -> None:
    """'M3 Pro' must not bypass Apple M3 exclusion via 'p' trim while valid Model 3 trims still match."""
    apple_m3_cases = (
        "M3 Pro 성능 좋네요",
        "M3 pro 맥북 구매 고민",
        "M3 ProMax 벤치마크",
        "M3 Max 노트북 발열",
        "M3 Ultra 칩셋",
    )
    for text in apple_m3_cases:
        brand, model = extract_vehicle_info(text)
        assert (brand, model) != (BRAND_TESLA, "Model 3"), f"False Model 3 match on {text!r}"

    valid_model3_cases = (
        "M3 p 출고 후기",
        "M3p 출고 인증",
        "M3p가 승차감은 단단함",
        "M3 lr 출고했습니다",
        "M3lr 전비 테스트",
        "M3 롱레인지가 가성비 좋나요",
        "M3 퍼포먼스 단차 점검",
        "M3 차주인데 충전 오류 남",
    )
    for text in valid_model3_cases:
        assert extract_vehicle_info(text) == (BRAND_TESLA, "Model 3"), f"Missed Model 3 on {text!r}"
