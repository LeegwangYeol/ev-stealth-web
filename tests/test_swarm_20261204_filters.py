"""Regression tests for 2026-12-04 filters and models swarm audit remediations."""

from __future__ import annotations

import math
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from filters.defect_classifier import DefectClassifier
from filters.spam_filter import SpamFilter
from filters.vehicle_matcher import BRAND_KIA, BRAND_OTHER, BRAND_TESLA, extract_vehicle_info
from models.complaint import DSIBreakdown, DailyReportPayload, validate_report_entry


def test_korean_double_negation_phrases_not_falsely_negated() -> None:
    """Double-negation ('없는 건 아니...', '안 나는 건 아니...') must not negate defect terms."""
    clf = DefectClassifier()

    double_neg_cases = [
        "단차가 없는 건 아니에요",
        "단차가 없는 게 아니에요",
        "단차없는 건 아니에요",
        "단차가 주행 중에 전혀 없는 건 아니에요",
        "잡소리가 안 나는 건 아니다",
        "잡소리가 안 들리는 게 아니다",
        "잡소리가 안나는 건 아니다",
    ]
    for phrase in double_neg_cases:
        s3 = clf.evaluate_stage3_scoping(phrase)
        assert s3["negated_defects"] == [], f"Double negation falsely negated: {phrase} -> {s3}"
        assert s3["polarity"] < 0.0, f"Expected negative polarity: {phrase} -> {s3}"
        rec = clf.classify(f"내 차 출고 후 {phrase}")
        assert rec.is_authentic_defect is True, f"Authentic double-negated defect rejected: {phrase} -> {rec}"

    # Contrastive clause after double-negation still scopes independently
    s3_split = clf.evaluate_stage3_scoping("단차가 없는 건 아니지만 소음은 없어요")
    assert "단차" not in s3_split["negated_defects"]
    assert "소음" in s3_split["negated_defects"]

    # Genuine single negations continue to negate
    for single_neg in ("단차가 전혀 없어요", "잡소리가 안 나요"):
        s3 = clf.evaluate_stage3_scoping(single_neg)
        assert len(s3["negated_defects"]) > 0
        assert s3["polarity"] > 0.0


def test_hearsay_contrastive_dagillae_dadeon_forms_not_negated() -> None:
    """Hearsay '-다길래'/'-다던데' forms must not invert defect polarity."""
    clf = DefectClassifier()

    s3_a = clf.evaluate_stage3_scoping("잡소리 없다길래 출고했는데 잡소리 들림")
    assert s3_a["negated_defects"] == []
    assert s3_a["polarity"] < 0.0
    assert clf.classify("내 차 잡소리 없다길래 출고했는데 잡소리 들림").is_authentic_defect is True

    s3_b = clf.evaluate_stage3_scoping("소음 안 난다던데 주행 중 소음 들림")
    assert s3_b["negated_defects"] == []
    assert s3_b["polarity"] < 0.0

    s3_c = clf.evaluate_stage3_scoping("잡소리 안들린다던데 주행 중 잡소리 들림")
    assert s3_c["negated_defects"] == []
    assert s3_c["polarity"] < 0.0
    assert clf.classify("내 차 잡소리 안들린다던데 주행 중 잡소리 들림").is_authentic_defect is True


def test_sensory_and_compound_affirmatives_prevent_prior_negation_bleed() -> None:
    """Sensory ('들림', '보임', '느껴짐') and compound ('고장남', '고장나서') affirmations override prior-clause negation."""
    clf = DefectClassifier()

    cases = [
        "전에는 잡소리 없었는데 지금은 잡소리 들림",
        "어제는 소음 없었는데 오늘 주행 중 소음 들려요",
        "처음엔 단차 없었는데 문짝 고장나서 단차 보임",
        "예전엔 진동 없었는데 지금은 진동 느껴짐",
    ]
    for phrase in cases:
        s3 = clf.evaluate_stage3_scoping(phrase)
        assert s3["negated_defects"] == [], f"Prior negation bled into affirmed clause: {phrase} -> {s3}"
        assert s3["polarity"] < 0.0, f"Expected negative polarity: {phrase} -> {s3}"

    assert clf.classify("내 차 전에는 잡소리 없었는데 지금은 잡소리 들림").is_authentic_defect is True
    assert clf.classify("내 차 처음엔 단차 없었는데 문짝 고장나서 단차 보임").is_authentic_defect is True


def test_operational_malfunction_verbs_and_nouns_not_negating_defects() -> None:
    """Operational malfunctions ('안 닫혀요', '안 잠겨요', '안 맞아서', '주행이 안 돼요') keep defect polarity negative."""
    clf = DefectClassifier()

    cases = [
        "내 차 도어 단차 때문에 문이 안 닫혀요",
        "내 차 도어 단차 때문에 문이 안 잠겨요",
        "내 차 트렁크 단차가 안 맞아서 물이 샘",
        "내 차 ICCU 불량이라 주행이 안 돼요",
        "내 차 ICCU 불량이라 운행이 안 돼요",
        "내 차 아이오닉5 조향 결함이라 운전이 안 돼요",
    ]
    for text in cases:
        s3 = clf.evaluate_stage3_scoping(text)
        assert s3["negated_defects"] == [], f"Operational failure negated defect: {text} -> {s3}"
        assert s3["polarity"] < 0.0
        assert clf.classify(text).is_authentic_defect is True


def test_severity_consequence_clause_an_gochimyeon_not_flipped() -> None:
    """'심각해서 안 <verb>' must not negate '심각' or preceding defect terms."""
    clf = DefectClassifier()

    text = "내 차 주행 중 소음이 너무 심각해서 안 고치면 못 타겠음"
    s3 = clf.evaluate_stage3_scoping(text)
    assert s3["negated_defects"] == []
    assert s3["polarity"] < 0.0
    assert clf.classify(text).is_authentic_defect is True

    # Genuine local negation of '심각'/'심함' remains intact
    assert clf._is_negative_word_negated_in_clause("심각", ["소음이", "심각하지는", "않아요"]) is True
    assert clf._is_negative_word_negated_in_clause("심각", ["소음이", "심각한", "건", "아니에요"]) is True
    assert clf._is_negative_word_negated_in_clause("심각", ["소음이", "심각해서", "안", "고치면"]) is False


def test_vehicle_matcher_hangul_counter_boundaries_for_ev_and_id4() -> None:
    """EV2-EV9 and ID.4 rules must reject Hangul counters/units while matching genuine models."""
    assert extract_vehicle_info("테슬라 EV 6개월째 주행 후기", "") == (BRAND_TESLA, "테슬라")
    assert extract_vehicle_info("현대 EV 3년 타보니", "") == (BRAND_OTHER, "전기차")
    assert extract_vehicle_info("테슬라 EV 2대 운행 중", "") == (BRAND_TESLA, "테슬라")
    assert extract_vehicle_info("테슬라 EV 5만원 충전", "") == (BRAND_TESLA, "테슬라")
    assert extract_vehicle_info("로그인 ID 4자리 입력 오류", "") == (BRAND_OTHER, "전기차")

    # Genuine model mentions and valid Hangul particles remain intact
    assert extract_vehicle_info("기아 EV6 출고 후기", "") == (BRAND_KIA, "EV6")
    assert extract_vehicle_info("기아 EV6만 결함 있나요", "") == (BRAND_KIA, "EV6")
    assert extract_vehicle_info("EV6 대차 후기", "") == (BRAND_KIA, "EV6")
    assert extract_vehicle_info("폭스바겐 ID 4 출고", "") == (BRAND_OTHER, "Volkswagen ID.4")
    assert extract_vehicle_info("id 4 단차", "") == (BRAND_OTHER, "Volkswagen ID.4")


def test_spam_filter_exempts_owner_service_quotes_on_balkyeotda_and_jeonhaetda() -> None:
    """Owner complaints quoting mechanics/service centers must not be discarded by 밝혔다/전했다."""
    sf = SpamFilter()

    for owner_text in (
        "내 차 아이오닉5 정비사가 ICCU 결함이라고 밝혔다.",
        "내 차 서비스센터에서 이상 없다고 전했다.",
    ):
        is_disc, reason = sf.evaluate_stage1_noise(owner_text)
        assert is_disc is False, f"Authentic owner quote falsely discarded: {owner_text} ({reason})"

    # Genuine news wires with journalistic markers or without owner context remain discarded
    for news_text in (
        "[속보] 현대차 ICCU 결함 공식 밝혔다.",
        "연합뉴스 현대차 내 차 리콜 소식 전했다.",
        "현대차가 오늘 신차 출시 일정을 밝혔다.",
    ):
        is_disc, _ = sf.evaluate_stage1_noise(news_text)
        assert is_disc is True, f"News wire not discarded: {news_text}"


def test_validate_report_entry_numeric_and_strict_schema_checks() -> None:
    """validate_report_entry catches non-numeric/bool types in non-strict mode and strict schema violations."""
    # Strict=False catches bool / non-numeric strings so DailyReportPayload quarantines them
    ok_bool, _ = validate_report_entry({"id": "1", "title": "제목", "severity_index": True}, strict=False)
    assert ok_bool is False
    ok_str, _ = validate_report_entry({"id": "1", "title": "제목", "sentiment_polarity": "bad"}, strict=False)
    assert ok_str is False

    payload = DailyReportPayload.from_dict(
        {
            "generated_at": "2026-12-04T00:00:00Z",
            "reports": [
                {"id": "bad-num", "title": "오류", "sentiment_polarity": "not-a-number"},
                {"id": "bad-bool", "title": "오류", "confidence_score": False},
                {"id": "ok-1", "title": "아이오닉5 ICCU 결함", "sentiment_polarity": -0.7},
            ],
        },
        quarantine_invalid=True,
    )
    assert payload.quarantined_count == 2
    assert len(payload.reports) == 1
    assert payload.reports[0]["id"] == "ok-1"

    # Strict=True rejects NaN, empty defect_category, invalid vehicle_brand, and invalid dsi_breakdown
    assert validate_report_entry({"id": "1", "title": "제목", "severity_index": math.nan}, strict=True)[0] is False
    assert validate_report_entry({"id": "1", "title": "제목", "defect_category": ""}, strict=True)[0] is False
    assert validate_report_entry({"id": "1", "title": "제목", "vehicle_brand": "NotABrand"}, strict=True)[0] is False
    assert validate_report_entry({"id": "1", "title": "제목", "dsi_breakdown": "invalid"}, strict=True)[0] is False
    assert validate_report_entry(
        {"id": "1", "title": "제목", "dsi_breakdown": {"safety": 15.0}},
        strict=True,
    )[0] is False

    # Valid strict entry with Korean brand and valid DSIBreakdown passes
    ok_valid, reason = validate_report_entry(
        {
            "id": "valid-1",
            "title": "아이오닉5 ICCU 고장",
            "vehicle_brand": "현대",
            "defect_category": "BATTERY_CHARGING",
            "dsi_breakdown": DSIBreakdown(safety=8.0, functional=9.0),
        },
        strict=True,
    )
    assert ok_valid is True, reason
