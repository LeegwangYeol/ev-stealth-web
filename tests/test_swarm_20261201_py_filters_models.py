"""Swarm audit regression tests for filters/*.py and models/*.py (2026-12-01)."""

from __future__ import annotations

import time
import unittest

from filters.defect_classifier import DefectClassifier
from filters.spam_filter import SpamFilter
from models.complaint import (
    DailyReportPayload,
    DailyReportStatistics,
    validate_report_entry,
)


class TestSwarmPyFiltersModels20261201(unittest.TestCase):
    def setUp(self) -> None:
        self.clf = DefectClassifier()
        self.sf = SpamFilter()

    def test_stage2_blinker_operational_malfunction_and_past_tense_power_off(self) -> None:
        """Stage 2 recognizes operational malfunctions alongside '깜빡이', past-tense '꺼졌', and '작동하지 않'."""
        blinker_brake = "내 차 깜빡이 쓰다가 브레이크가 안 들어요"
        ok_b, reason_b = self.clf.evaluate_stage2_ownership(blinker_brake)
        self.assertTrue(ok_b, reason_b)
        rec_b = self.clf.classify(blinker_brake)
        self.assertTrue(rec_b.is_authentic_defect, rec_b.filter_reason)
        self.assertEqual(rec_b.defect_category, "DRIVING_POWERTRAIN")

        turned_off = "내 차 고속도로에서 시동 꺼졌는데 견인차 불렀어요"
        ok_off, reason_off = self.clf.evaluate_stage2_ownership(turned_off)
        self.assertTrue(ok_off, reason_off)

        op_not_working = "내 차 브레이크가 작동하지 않아요"
        ok_op, reason_op = self.clf.evaluate_stage2_ownership(op_not_working)
        self.assertTrue(ok_op, reason_op)

        # Lowercase 'dsm 블랙아웃' matches SYMPTOM_PREDICATES for full confidence
        conf_upper = self.clf.calculate_confidence("내 차 DSM 블랙아웃 발생했어요", "SOFTWARE_ELECTRONICS")
        conf_lower = self.clf.calculate_confidence("내 차 dsm 블랙아웃 발생했어요", "SOFTWARE_ELECTRONICS")
        self.assertEqual(conf_lower, conf_upper)

    def test_stage3_korean_ji_anta_negation_and_attached_affirmation_guards(self) -> None:
        """'-지 않다' defect negations negate defects without inverting operational failures or attached affirmations."""
        negated_cases = [
            ("내 차 단차 심하지 않아요", "단차"),
            ("내 차 단차가 심각하지 않아요", "단차"),
            ("내 차 결함이 발생하지 않았어요", "결함"),
            ("내 차 잡소리가 들리지 않아요", "잡소리"),
            ("내 차 잡소리가 나지 않아요", "잡소리"),
            ("내 차 단차심하지않아요", "단차"),
        ]
        for text, expected_neg in negated_cases:
            s3 = self.clf.evaluate_stage3_scoping(text)
            self.assertIn(expected_neg, s3["negated_defects"], f"Expected '{expected_neg}' negated in: {text}")
            self.assertGreater(s3["polarity"], 0.0, f"Expected positive polarity for: {text}")
            rec = self.clf.classify(text)
            self.assertFalse(rec.is_authentic_defect, f"Negated defect passed gate for '{text}': {rec.filter_reason}")

        # Operational '-지 않' and attached affirmative + trailing unrelated '없어요' must stay negative
        authentic_cases = [
            "내 차 단차있음 서비스센터가 없어요",
            "내 차 단차심함 탈 수가 없어요",
            "내 차 단차가 심각해서 못 타겠어요",
            "내 차 잡소리가 없어지지 않아요",
        ]
        for text in authentic_cases:
            s3 = self.clf.evaluate_stage3_scoping(text)
            self.assertEqual(s3["negated_defects"], [], f"Falsely negated defect in: {text}")
            self.assertLess(s3["polarity"], -0.30, f"Expected strongly negative polarity for: {text}")
            rec = self.clf.classify(text)
            self.assertTrue(rec.is_authentic_defect, f"Authentic defect rejected for '{text}': {rec.filter_reason}")

    def test_spam_filter_weatherstrip_cues_consistent_with_classifier(self) -> None:
        """Stage 1 protects weatherstrip physical failures ('빠졌', '덜렁', '들떠') even in inquiry phrasing."""
        for text in (
            "웨더스트립 빠져서 궁금합니다",
            "웨더스트립 덜렁거리는데 궁금해요",
            "웨더스트립 들떠서 살까요 고민되네요",
        ):
            is_disc, reason = self.sf.evaluate_stage1_noise(text)
            self.assertFalse(is_disc, f"Weatherstrip defect inquiry falsely filtered: {text} ({reason})")

    def test_daily_report_payload_get_is_o1_and_validate_category_checks_blank_defect_category(self) -> None:
        """DailyReportPayload.get uses lightweight indexing and validate_report_entry catches blank defect_category fallback."""
        reports = [{"id": f"r-{i}", "title": "ICCU 결함"} for i in range(500)]
        payload = DailyReportPayload(
            generated_at="2026-12-01T00:00:00Z",
            statistics=DailyReportStatistics(total_scraped=500),
            reports=reports,
            total_complaints_today=500,
        )
        t0 = time.perf_counter()
        for _ in range(200):
            self.assertEqual(payload.get("total_complaints_today"), 500)
            self.assertIs(payload.get("statistics"), payload["statistics"])
            self.assertEqual(payload.get("quarantined_reports"), [])
            self.assertEqual(payload.get("missing", "fallback"), "fallback")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(elapsed_ms, 50.0, f"DailyReportPayload.get too slow ({elapsed_ms:.2f}ms)")

        # Blank defect_category must not hide an invalid or bool fallback 'category' under strict=True
        ok_invalid, _ = validate_report_entry(
            {"id": "1", "title": "제목", "defect_category": "   ", "category": "INVALID_CAT"},
            strict=True,
        )
        self.assertFalse(ok_invalid)
        ok_bool, _ = validate_report_entry(
            {"id": "2", "title": "제목", "defect_category": "   ", "category": True},
            strict=True,
        )
        self.assertFalse(ok_bool)


if __name__ == "__main__":
    unittest.main()
