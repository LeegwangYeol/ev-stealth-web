"""Regression tests for 2026-12-26 DefectClassifier & DefectFilter fixes."""

from __future__ import annotations

from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from filters.defect_classifier import (
    DefectClassifier,
    RE_CLAUSE_SPLIT,
    _matches_negated_defect_term,
)
from filters.defect_filter import ContextualDefectFilter, DefectFilter


def test_unspaced_perception_and_emission_negation_respects_guards() -> None:
    """Unspaced '안나와요'/'안보여요'/'안들려요' must respect causal, subject, and expected-output guards."""
    clf = DefectClassifier()

    # Non-emission defects or different subjects/expected outputs must NOT be negated
    real_defects = [
        "내 차 내비 먹통이라 화면이 안나와요",
        "내 차 에어컨 고장으로 바람이 안나와요",
        "내 차 결함으로 소리가 안나와요",
        "내 차 계기판 먹통이라 화면이 안보여요",
        "내 차 계기판 블랙아웃 때문에 아무것도 안보여요",
        "내 차 모터 소음 때문에 라디오가 안들려요",
    ]
    for text in real_defects:
        s3 = clf.evaluate_stage3_scoping(text)
        assert s3["negated_defects"] == [], f"Falsely negated defect in: {text} -> {s3}"
        assert s3["polarity"] < 0.0, f"Expected negative polarity for: {text} -> {s3}"

    for full_text in (
        "내 차 출고 후 주행 중 내비 먹통이라 화면이 안나와요",
        "내 차 주행 중 계기판 먹통이라 화면이 안보여요",
        "내 차 주행 중 계기판 블랙아웃 때문에 아무것도 안보여요",
        "내 차 출고 후 주행 중 모터 소음 때문에 라디오가 안들려요",
    ):
        rec = clf.classify(full_text)
        assert rec.is_authentic_defect is True, f"Authentic complaint rejected: {full_text} -> {rec}"

    # Genuine unspaced negation of defect symptoms still negates cleanly
    negated_cases = [
        ("내 차 출고했는데 풍절음 소리가 전혀 안들려요", "풍절음"),
        ("내 차 출고했는데 잡소리가 전혀 안나와요", "잡소리"),
        ("내 차 주행 중 소음 안나요", "소음"),
        ("내 차 출고했는데 단차 전혀 안보여요", "단차"),
    ]
    for text, expected_neg in negated_cases:
        s3 = clf.evaluate_stage3_scoping(text)
        assert expected_neg in s3["negated_defects"], f"Expected {expected_neg} negated in: {text} -> {s3}"
        assert s3["polarity"] > 0.0
        assert clf.classify(text).is_authentic_defect is False


def test_spaced_an_double_negation_in_negative_lexicon() -> None:
    """Spaced '안 나지 않아요'/'안 나는 건 아니에요' must not invert negative lexicon polarity."""
    clf = DefectClassifier()

    double_neg_cases = [
        "내 차 소음이 안 나지 않아요",
        "내 차 소음이 안 나지는 않아요",
        "내 차 소음이 안 나는 건 아니에요",
        "내 차 문제가 안 생기지 않아요",
        "내 차 고장이 안 나지 않아요",
    ]
    for text in double_neg_cases:
        s3 = clf.evaluate_stage3_scoping(text)
        assert s3["negated_defects"] == [], f"Double negation negated in: {text} -> {s3}"
        assert s3["polarity"] < 0.0, f"Expected negative polarity for: {text} -> {s3}"

    for full_text in (
        "내 차 출고 후 주행 중 소음이 안 나지 않아요",
        "내 차 출고 후 주행 중 소음이 안 나는 건 아니에요",
        "내 차 출고 후 주행 중 ICCU 고장이 안 나지 않아요",
    ):
        rec = clf.classify(full_text)
        assert rec.is_authentic_defect is True, f"Double-negated defect rejected: {full_text} -> {rec}"

    # Genuine single spaced '안' negation still flips polarity to positive
    s3_single = clf.evaluate_stage3_scoping("내 차 소음이 안 나요")
    assert "소음" in s3_single["negated_defects"]
    assert s3_single["polarity"] > 0.0
    assert clf.classify("내 차 소음이 안 나요").is_authentic_defect is False


def test_locative_an_inside_car_does_not_negate_defect_nouns() -> None:
    """Locative '차 안 <noun>' ('inside the car') must not negate defect nouns while '안 <predicate>' still works."""
    clf = DefectClassifier()

    inside_car_cases = [
        "내 차 출고했는데 차 안 소음이 너무 심해요",
        "내 차 주행 중 차 안 문제 생겼어요",
        "내 차 비 오는데 실내 안 소음 심함",
        "내 차 주행 중 차 안 떨림이 심해요",
    ]
    for text in inside_car_cases:
        s3 = clf.evaluate_stage3_scoping(text)
        assert s3["negated_defects"] == [], f"Locative '안' negated defect in: {text} -> {s3}"
        assert s3["polarity"] < 0.0, f"Expected negative polarity for: {text} -> {s3}"

    for full_text in (
        "내 차 출고했는데 차 안 소음이 너무 심해요",
        "내 차 비 오는데 실내 안 소음 심해서 센터 갑니다",
        "내 차 주행 중 차 안 떨림이 심해서 센터 입고함",
    ):
        rec = clf.classify(full_text)
        assert rec.is_authentic_defect is True, f"Inside-car complaint rejected: {full_text} -> {rec}"

    # Predicate negation with preceding '안' remains intact
    assert clf._is_negative_word_negated_in_clause("불안", ["내", "차", "안", "불안해요"]) is True
    assert clf._is_negative_word_negated_in_clause("심함", ["단차가", "안", "심함"]) is True
    assert clf._is_negative_word_negated_in_clause("고장", ["내", "차", "안", "고장나요"]) is True
    assert clf._is_negative_word_negated_in_clause("소음", ["소음없지", "전혀", "않아요"]) is False


def test_exclamation_sentence_boundary_prevents_cross_sentence_negation_bleed() -> None:
    """Exclamation marks ('!' / '！') must separate clauses so trailing negations do not bleed backward."""
    clf = DefectClassifier()

    assert len(RE_CLAUSE_SPLIT.split("ICCU 고장! 단차는 없어요")) == 2
    assert len(RE_CLAUSE_SPLIT.split("ICCU 고장！ 단차는 없어요")) == 2

    cases = [
        ("내 차 ICCU 고장! 단차는 없어요", {"ICCU", "고장"}, "단차"),
        ("내 차 급발진! 단차는 없어요", {"급발진"}, "단차"),
        ("내 차 주행 중 냉각수 누수！ 풍절음은 없어요", {"누수"}, "풍절음"),
    ]
    for text, must_stay_affirmed, expected_negated in cases:
        s3 = clf.evaluate_stage3_scoping(text)
        for term in must_stay_affirmed:
            assert term not in s3["negated_defects"], f"{term} bled across '!': {text} -> {s3}"
        assert expected_negated in s3["negated_defects"]
        assert s3["polarity"] < 0.0

    rec_iccu = clf.classify("내 차 ICCU 고장! 단차는 없어요")
    assert rec_iccu.is_authentic_defect is True
    assert rec_iccu.defect_category == "BATTERY_CHARGING"

    rec_sudden = DefectFilter().classify("내 차 급발진! 단차는 없어요")
    assert rec_sudden.is_authentic_defect is True
    assert rec_sudden.defect_category == "DRIVING_POWERTRAIN"


def test_matches_negated_defect_term_case_insensitive_and_alias_exports() -> None:
    """Negated defect term matching must be case-insensitive for acronyms without substring bleeding."""
    assert _matches_negated_defect_term("iccu", "ICCU") is True
    assert _matches_negated_defect_term("bms 에러", "BMS 에러") is True
    assert _matches_negated_defect_term("12v 방전", "12V 방전") is True
    assert _matches_negated_defect_term("벽돌", "OTA 벽돌") is False

    # Smoke check DefectFilter / ContextualDefectFilter re-exports
    assert DefectFilter is ContextualDefectFilter
    f = DefectFilter()
    rec = f.classify("내 차 출고했는데 단차는 없는데 ICCU 고장났어요")
    assert rec.is_authentic_defect is True
    assert rec.defect_category == "BATTERY_CHARGING"
