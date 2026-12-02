"""Regression tests for 2026-12-03 filters/models/utils swarm audit remediations."""

from __future__ import annotations

import math
from pathlib import Path
import sys
import time
import urllib.error

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from filters.defect_classifier import DefectClassifier
from filters.vehicle_matcher import BRAND_OTHER, extract_vehicle_info
from utils.http_client import CircuitBreaker, CircuitBreakerState, SafeHttpClient


def test_id4_and_idbuzz_redos_mitigated() -> None:
    """ID.4 / ID.Buzz regexes must execute in linear time on long whitespace runs."""
    clf = DefectClassifier()

    t0 = time.perf_counter()
    brand1, model1 = extract_vehicle_info("", "id" + " " * 29997 + "x")
    elapsed1 = time.perf_counter() - t0
    assert elapsed1 < 0.5
    assert (brand1, model1) == (BRAND_OTHER, "전기차")

    t1 = time.perf_counter()
    brand2, model2 = extract_vehicle_info("", "vw id" + " " * 29997 + "x")
    elapsed2 = time.perf_counter() - t1
    assert elapsed2 < 0.5
    assert (brand2, model2) == (BRAND_OTHER, "기타 전기차")

    t2 = time.perf_counter()
    rec = clf.process_post({"title": "내 차 단차", "content": "id" + " " * 9995 + "x"})
    elapsed3 = time.perf_counter() - t2
    assert elapsed3 < 0.5
    assert rec is not None

    # Legitimate ID.4 / ID.Buzz matches remain intact
    assert extract_vehicle_info("폭스바겐 ID.4 출고", "") == (BRAND_OTHER, "Volkswagen ID.4")
    assert extract_vehicle_info("id 4 단차", "") == (BRAND_OTHER, "Volkswagen ID.4")
    assert extract_vehicle_info("VW ID.Buzz 시승", "") == (BRAND_OTHER, "Volkswagen ID.Buzz")
    assert extract_vehicle_info("폭스바겐 id 버즈 주행", "") == (BRAND_OTHER, "Volkswagen ID.Buzz")


def test_attached_leak_negation_not_skipped_by_su_eop_exclusion() -> None:
    """Attached '누수없-' forms must negate '누수', while idioms like '수없이'/'할수없이' remain excluded."""
    clf = DefectClassifier()

    for phrase in ("누수없어요", "누수없음", "누수없다", "누수없는", "누수없이"):
        text = f"내 차 비 오는데 {phrase} 완벽합니다"
        s3 = clf.evaluate_stage3_scoping(text)
        assert "누수" in s3["negated_defects"], f"Failed to negate on {phrase}: {s3}"
        assert s3["polarity"] > 0.0
        rec = clf.classify(text)
        assert rec.is_authentic_defect is False

    # Idiomatic '수없이' / '할수없이' must NOT negate defects
    s3_countless = clf.evaluate_stage3_scoping("내 차 주행 중 경고등이 수없이 뜨네요.")
    assert "경고등" not in s3_countless["negated_defects"]
    assert s3_countless["polarity"] < 0.0

    s3_helpless = clf.evaluate_stage3_scoping("내 차 주행 중 잡소리가 심해서 할수없이 센터 갑니다.")
    assert "잡소리" not in s3_helpless["negated_defects"]
    assert s3_helpless["polarity"] < 0.0


def test_npi_adverbs_do_not_bypass_malfunction_or_double_negation_guards() -> None:
    """NPI adverbs ('전혀', '결코', '1도', '하나도') must not bypass persistent-defect guards."""
    clf = DefectClassifier()

    persistent_cases = [
        "내 차 주행 중 잡소리가 전혀 없어지지 않아요",
        "내 차 출고 후 주행 중 소음이 하나도 안 고쳐졌어요",
        "내 차 주행 중 잡소리가 1도 안 줄어들어요",
        "내 차 주행 중 결코 잡소리가 안 고쳐져요",
    ]
    for text in persistent_cases:
        s3 = clf.evaluate_stage3_scoping(text)
        assert s3["negated_defects"] == [], f"Persistent defect falsely negated: {text} -> {s3}"
        assert s3["polarity"] < 0.0, f"Expected negative polarity for: {text}"
        rec = clf.classify(text)
        assert rec.is_authentic_defect is True, f"Persistent defect rejected: {text} -> {rec}"

    # Even short form must stay negative in Stage 3
    s3_short = clf.evaluate_stage3_scoping("내 차 주행 중 소음이 하나도 안 고쳐졌어요")
    assert s3_short["negated_defects"] == []
    assert s3_short["polarity"] < 0.0

    # Genuine NPI + negator combinations still negate
    for text in (
        "내 차 출고했는데 단차 전혀 없고 잡소리도 1도 안 납니다",
        "내 차 주행 중 소음 하나도 없음",
    ):
        rec = clf.classify(text)
        assert rec.is_authentic_defect is False
        assert rec.sentiment_polarity > 0.0


def test_attached_past_tense_eopda_and_double_negated_eopji() -> None:
    """Past-tense attached '없었다/없었고...' negates, while '없지는 않아요' stays unnegated."""
    clf = DefectClassifier()

    for ending in ("없었다", "없었고", "없었네", "없었지", "없었죠", "없었나", "없었군"):
        text = f"내 차 출고했는데 단차{ending}"
        s3 = clf.evaluate_stage3_scoping(text)
        assert "단차" in s3["negated_defects"], f"Failed attached past negation for {text}: {s3}"
        assert s3["polarity"] > 0.0
        assert clf.classify(text).is_authentic_defect is False

    for double_neg in (
        "내 차 출고했는데 단차가 없지는 않아요",
        "내 차 출고했는데 단차가 없지 않아요",
        "내 차 출고했는데 단차가 없진 않네요",
        "내 차 출고했는데 단차가 없지도 않다",
        "내 차 출고했는데 단차없지않아요",
    ):
        s3 = clf.evaluate_stage3_scoping(double_neg)
        assert "단차" not in s3["negated_defects"], f"Double negation falsely negated: {double_neg} -> {s3}"
        assert s3["polarity"] < 0.0
        assert clf.classify(double_neg).is_authentic_defect is True


def test_affirmative_polite_past_forms_and_compound_term_isolation() -> None:
    """Negating 'OTA 벽돌' must not invert '벽돌 페달 됐어요' via substring matching."""
    clf = DefectClassifier()

    text = "내 차 주행 중 OTA 벽돌은 아니고 브레이크가 벽돌 페달 됐어요"
    rec = clf.classify(text)
    assert rec.is_authentic_defect is True
    assert rec.sentiment_polarity < -0.30
    assert rec.defect_category == "DRIVING_POWERTRAIN"

    text2 = "내 차 마감 불량은 없는데 하지만 도장 불량 심해요"
    rec2 = clf.classify(text2)
    assert rec2.is_authentic_defect is True
    assert rec2.sentiment_polarity < -0.30

    text2_comma = "내 차 마감 불량은 없는데, 도장 불량 심해요"
    s3_comma = clf.evaluate_stage3_scoping(text2_comma)
    assert "마감 불량" in s3_comma["negated_defects"]
    assert "도장 불량" not in s3_comma["negated_defects"]
    assert s3_comma["polarity"] < 0.0

    # Polite/past affirmative forms prevent global negation
    text3 = "내 차 주행 중 경고등은 안 떴는데 12V 방전 됐어요"
    s3 = clf.evaluate_stage3_scoping(text3)
    assert "12V 방전" not in s3["negated_defects"]
    assert "방전" not in s3["negated_defects"]


def test_clause_window_truncation_spaced_adverbs_and_positive_scoping() -> None:
    """Prevent forward window bleeding across linking predicates and spaced adverbial idioms."""
    clf = DefectClassifier()

    # Clause-linking predicate stops forward negation window from reaching '고장은 없어요'
    s3_split = clf.evaluate_stage3_scoping("내 차 주행 중 소음이 계속 나는데 고장은 없어요")
    assert "고장" in s3_split["negated_defects"]
    assert "소음" not in s3_split["negated_defects"]

    # Spaced adverbial idioms must not negate defect terms
    for idiom in ("끊임 없이", "정신 없이", "쉴 새 없이", "예고 없이", "이유 없이", "수 없이"):
        text = f"내 차 주행 중 잡소리가 {idiom} 나요"
        s3 = clf.evaluate_stage3_scoping(text)
        assert "잡소리" not in s3["negated_defects"], f"Spaced idiom {idiom} falsely negated: {s3}"
        assert s3["polarity"] < 0.0

    # Positive predicates ending in '~은데'/'~는데' must not absorb '안' from next subject
    assert clf._is_positive_negated_in_clause("좋은", ["승차감은", "좋은데", "충전이", "안", "돼요"]) is False
    assert clf._is_positive_negated_in_clause("만족", ["만족하는데", "시동이", "안", "걸려요"]) is False
    assert clf._is_positive_negated_in_clause("좋고", ["승차감은", "좋고", "충전이", "안", "돼요"]) is False
    # Genuine local positive negation still works
    assert clf._is_positive_negated_in_clause("만족", ["만족하지", "않아요"]) is True
    assert clf._is_positive_negated_in_clause("만족", ["만족", "하지는", "않아요"]) is True
    assert clf._is_positive_negated_in_clause("추천", ["추천", "안", "함"]) is True


def test_stage2_single_word_defect_nouns_negation_resolved() -> None:
    """Stage 2 single-word defect nouns ('경고등', '오작동', etc.) must resolve negation in Stage 3."""
    clf = DefectClassifier()

    negated_cases = [
        "내 차 주행 중 오작동이나 경고등 전혀 없었어요",
        "내 차 출고해서 타는데 아직 경고등 안 뜨네요",
        "내 차 주행 중 방전이나 버그, 진동, 블랙아웃, 멈춤, 불통, 튕김, 꺼짐 전혀 없어요",
    ]
    for text in negated_cases:
        s3 = clf.evaluate_stage3_scoping(text)
        assert len(s3["negated_defects"]) > 0, f"Expected negated defects for: {text}"
        assert s3["polarity"] > 0.0, f"Expected positive polarity for: {text}"
        rec = clf.classify(text)
        assert rec.is_authentic_defect is False, f"Negated post passed: {text} -> {rec}"

    # Persistent warning light must remain an authentic defect
    rec_real = clf.classify("내 차 출고 후 주행 중 계기판 경고등이 안 꺼져요")
    assert rec_real.is_authentic_defect is True
    assert rec_real.sentiment_polarity < 0.0


def test_button_blinker_and_neutral_compound_nouns_classification() -> None:
    """'버튼식 깜빡이' -> BUILD_QUALITY, and neutral nouns must not override SERVICE_REPAIR_COST."""
    clf = DefectClassifier()

    rec_blinker = clf.classify("하이랜드 버튼식 깜빡이 회전교차로에서 누르다 핸들 꼬임")
    assert rec_blinker.is_authentic_defect is True
    assert rec_blinker.defect_category == "BUILD_QUALITY"

    rec_repair = clf.classify("내 차 도어 손잡이는 멀쩡한데 수리비 폭탄 맞고 전손 처리 통교체 감가상각")
    assert rec_repair.is_authentic_defect is True
    assert rec_repair.defect_category == "SERVICE_REPAIR_COST"

    rec_repair2 = clf.classify("내 차 ccNC는 멀쩡한데 수리비 폭탄 맞고 전손 처리 통교체")
    assert rec_repair2.defect_category == "SERVICE_REPAIR_COST"


def test_http_client_retry_after_upper_bound_prevents_permanent_lockout() -> None:
    """Large or extreme Retry-After values must be capped in both _parse_retry_after and CircuitBreaker."""
    cb = CircuitBreaker(failure_threshold=1, cooldown_seconds=30.0)
    host = "api.example.com"

    now_before = time.time()
    tripped = cb.record_failure(host, status_code=429, retry_after=999999999.0)
    assert tripped is True
    assert cb.get_state(host) == CircuitBreakerState.OPEN
    tripped_until = cb._hosts[host]["tripped_until"]
    assert math.isfinite(tripped_until)
    assert tripped_until - now_before <= 305.0

    cb2 = CircuitBreaker(failure_threshold=1, cooldown_seconds=30.0)
    cb2.record_failure(host, status_code=503, retry_after=1e308)
    tripped_until2 = cb2._hosts[host]["tripped_until"]
    assert math.isfinite(tripped_until2)
    assert tripped_until2 - time.time() <= 305.0

    client = SafeHttpClient(enable_jitter=False)

    class DummyHeader:
        def __init__(self, val: str) -> None:
            self.headers = {"Retry-After": val}

    assert client._parse_retry_after(DummyHeader("999999999")) == 300.0  # type: ignore[arg-type]
    assert client._parse_retry_after(DummyHeader("1e308")) == 300.0  # type: ignore[arg-type]
    assert client._parse_retry_after(DummyHeader("Wed, 21 Oct 2099 07:28:00 GMT")) == 300.0  # type: ignore[arg-type]
    assert client._parse_retry_after(DummyHeader("12.5")) == 12.5  # type: ignore[arg-type]
