"""Swarm audit regression tests for filters/*.py and models/*.py (2026-11-29)."""

from __future__ import annotations

import time
import unittest

from filters.defect_classifier import DefectClassifier
from filters.vehicle_matcher import BRAND_OTHER, MODEL_RULES, extract_vehicle_info


class TestSwarmPyFiltersModels20261129(unittest.TestCase):
    def setUp(self) -> None:
        self.clf = DefectClassifier()

    def test_mercedes_eq_rules_avoid_redos_quadratic_backtracking(self) -> None:
        """Mercedes EQE/EQS/EQ Series patterns run in linear time on long space runs without 'benz'."""
        eq_patterns = [
            (pat, name)
            for pat, name, _ in MODEL_RULES
            if name in ("EQE", "EQS", "EQ Series")
        ]
        self.assertEqual(len(eq_patterns), 3)

        for pat, name in eq_patterns:
            suffix = "eqe" if name == "EQE" else ("eqs" if name == "EQS" else "eqa")
            payload = "mercedes" + (" " * 29_000) + f" {suffix}"
            t0 = time.perf_counter()
            m = pat.search(payload)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.assertIsNotNone(m, f"{name} pattern failed to match valid payload")
            self.assertLess(
                elapsed_ms,
                50.0,
                f"{name} regex backtracking regression: {elapsed_ms:.2f}ms",
            )

        # End-to-end extraction also completes rapidly and preserves hyphen/space variants
        t0 = time.perf_counter()
        self.assertEqual(
            extract_vehicle_info("", "mercedes" + (" " * 29_000) + " eqe"),
            (BRAND_OTHER, "EQE"),
        )
        self.assertLess((time.perf_counter() - t0) * 1000.0, 100.0)
        self.assertEqual(extract_vehicle_info("mercedes-benz eqe 350+ 출고"), (BRAND_OTHER, "EQE"))
        self.assertEqual(extract_vehicle_info("mercedes benz eqs 450+ 후기"), (BRAND_OTHER, "EQS"))
        self.assertEqual(extract_vehicle_info("벤츠 eqa 단차"), (BRAND_OTHER, "EQ Series"))

    def test_cross_clause_negation_does_not_bleed_into_affirmed_defect(self) -> None:
        """Negation in a later clause ('누수 전혀 없음') must not negate an earlier affirmed defect ('단차 있음')."""
        text = "내 차 아이오닉5 단차 있음. 누수 전혀 없음."
        s3 = self.clf.evaluate_stage3_scoping(text)
        self.assertNotIn("단차", s3["negated_defects"])
        self.assertIn("누수", s3["negated_defects"])

        rec = self.clf.classify(text)
        self.assertTrue(rec.is_authentic_defect, f"Expected authentic defect, got: {rec.filter_reason}")
        self.assertLess(rec.sentiment_polarity, 0.30)
        self.assertGreaterEqual(rec.confidence_score, 0.35)

    def test_earlier_negated_occurrence_does_not_suppress_later_affirmed_defect(self) -> None:
        """Past/earlier negation ('어제는 소음 없었는데') must not globally mark a later affirmed defect negated."""
        noise_text = "내 차 아이오닉5 어제는 소음 없었는데 오늘 보니까 소음 심하게 생겼어요"
        s3_noise = self.clf.evaluate_stage3_scoping(noise_text)
        self.assertNotIn("소음", s3_noise["negated_defects"])
        rec_noise = self.clf.classify(noise_text)
        self.assertGreaterEqual(rec_noise.confidence_score, 0.35)

        rattle_text = "내 차 아이오닉5 어제는 잡소리 없었는데 오늘 보니까 잡소리 심하게 생겼어요"
        s3_rattle = self.clf.evaluate_stage3_scoping(rattle_text)
        self.assertNotIn("잡소리", s3_rattle["negated_defects"])
        rec_rattle = self.clf.classify(rattle_text)
        self.assertTrue(rec_rattle.is_authentic_defect, f"Expected authentic defect, got: {rec_rattle.filter_reason}")
        self.assertLess(rec_rattle.sentiment_polarity, 0.0)

        # Comma-separated clauses still negate clause 1 without poisoning clause 2
        comma_text = "내 차 아이오닉5 어제는 잡소리 없었는데, 오늘 보니까 잡소리 심하게 생겼어요"
        s3_comma = self.clf.evaluate_stage3_scoping(comma_text)
        self.assertNotIn("잡소리", s3_comma["negated_defects"])
        self.assertGreater(self.clf.classify(comma_text).confidence_score, 0.35)

    def test_brake_malfunction_an_deuleoyo_not_treated_as_hearing_negator(self) -> None:
        """Both unspaced ('안들어요') and spaced ('안 들어요') brake failures must not negate '고장'."""
        for text in (
            "내 차 아이오닉5 브레이크 고장 나서 브레이크 안들어요",
            "내 차 아이오닉5 브레이크 고장 나서 브레이크 안 들어요",
        ):
            s3 = self.clf.evaluate_stage3_scoping(text)
            self.assertNotIn("고장", s3["negated_defects"], f"Falsely negated '고장' in: {text}")
            self.assertLess(s3["polarity"], -0.30, f"Polarity should stay strongly negative for: {text}")

            rec = self.clf.classify(text)
            self.assertTrue(rec.is_authentic_defect, f"Critical brake defect rejected for '{text}': {rec.filter_reason}")
            self.assertEqual(rec.defect_category, "DRIVING_POWERTRAIN")

        # Genuine hearing-passive negations ('안들려요', '안들림', '안 들려요') must still negate perception defects
        for resolved_text in (
            "내 차 아이오닉5 주행 중 잡소리 안들려요",
            "내 차 아이오닉5 주행 중 잡소리 안 들려요",
            "내 차 아이오닉5 주행 중 잡소리 안들림",
        ):
            s3_res = self.clf.evaluate_stage3_scoping(resolved_text)
            self.assertIn("잡소리", s3_res["negated_defects"], f"Expected '잡소리' negated in: {resolved_text}")
            rec_res = self.clf.classify(resolved_text)
            self.assertFalse(rec_res.is_authentic_defect)


if __name__ == "__main__":
    unittest.main()
