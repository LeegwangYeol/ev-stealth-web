"""Regression tests for 2026-12-08 PIPELINE remediation fixes."""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import MagicMock

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from filters.defect_classifier import DefectClassifier, _is_hearsay_token
import scrapers.cafe_forum_miner as cafe_forum_miner_mod
from scrapers.common_utils import normalize_scraper_url
import scrapers.dcinside_scraper as dcinside_scraper_mod


def test_normalize_scraper_url_collapses_leading_double_slashes() -> None:
    """Leading double/repeated slashes in path must not drop path segments via urljoin."""
    base = "https://www.bobaedream.co.kr/list?code=national"

    assert (
        normalize_scraper_url("https://www.bobaedream.co.kr//view?code=national&no=123", base)
        == "https://www.bobaedream.co.kr/view?code=national&no=123"
    )
    assert (
        normalize_scraper_url("https://www.bobaedream.co.kr///view?code=national&no=456", base)
        == "https://www.bobaedream.co.kr/view?code=national&no=456"
    )
    assert (
        normalize_scraper_url("https://www.bobaedream.co.kr//board/../view?no=789", base)
        == "https://www.bobaedream.co.kr/view?no=789"
    )
    assert (
        normalize_scraper_url("//cdn.bobaedream.co.kr/static/img.png", base)
        == "https://cdn.bobaedream.co.kr/static/img.png"
    )


def test_scraper_entrypoints_default_output_inside_project_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """dcinside_scraper.main and cafe_forum_miner.main default outputs resolve under ev-stealth-web/data/."""
    expected_dc = str(PROJECT_ROOT / "data" / "dcinside_complaints.json")
    expected_forum = str(PROJECT_ROOT / "data" / "forum_complaints.json")

    captured_dc = {}

    class _DummyDCScraper:
        def __init__(self, *args, **kwargs) -> None:
            self.client = MagicMock()
            self.client.is_circuit_open.return_value = False
            self.cache_fallback = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def search_gallery(self, *args, **kwargs):
            return []

    monkeypatch.setattr(dcinside_scraper_mod, "DCInsideScraper", _DummyDCScraper)
    monkeypatch.setattr(
        dcinside_scraper_mod,
        "save_complaints_json",
        lambda records, path: captured_dc.setdefault("output", path),
    )
    monkeypatch.setattr(sys, "argv", ["dcinside_scraper.py", "--galleries", "electriccar", "--keywords", "BYD", "--limit", "0"])
    dcinside_scraper_mod.main()
    assert captured_dc["output"] == expected_dc

    captured_forum = {}

    class _DummyForumMiner:
        def __init__(self, *args, **kwargs) -> None:
            self.client = MagicMock()
            self.client.is_circuit_open.return_value = False
            self.cache_fallback = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def mine_pomppu(self, *args, **kwargs):
            return []

        def load_seed_records(self, *args, **kwargs):
            return []

    monkeypatch.setattr(cafe_forum_miner_mod, "CafeForumMiner", _DummyForumMiner)
    monkeypatch.setattr(
        cafe_forum_miner_mod,
        "save_complaints_json",
        lambda records, path: captured_forum.setdefault("output", path),
    )
    monkeypatch.setattr(sys, "argv", ["cafe_forum_miner.py", "--keywords", "BYD"])
    cafe_forum_miner_mod.main()
    assert captured_forum["output"] == expected_forum


def test_defect_classifier_trailing_occurrence_negation_and_npi_adverbs() -> None:
    """Uninflected occurrence nouns ('발생', '시작', '폭발') followed by 없*/아님/아니* (even after NPI adverbs) negate."""
    clf = DefectClassifier()

    for negated_text, expected_term in (
        ("내 차 1년 탔는데 화재 발생 없음", "화재"),
        ("내 차 결함 발생 전혀 없음", "결함"),
        ("내 차 1년 탔는데 화재 발생 아님", "화재"),
        ("내 차 출고 후 화재 발생 전혀 아니에요", "화재"),
        ("내 차 1년 탔는데 화재발생 전혀 없음", "화재"),
    ):
        s3 = clf.evaluate_stage3_scoping(negated_text)
        rec = clf.classify(negated_text)
        assert expected_term in s3["negated_defects"], f"Expected {expected_term} negated for: {negated_text} -> {s3}"
        assert s3["polarity"] > 0.0, f"Expected positive polarity for: {negated_text} -> {s3}"
        assert rec.is_authentic_defect is False, f"Expected non-defect for: {negated_text} -> {rec}"
        assert rec.severity_index == 0.0

    # Double-negation and hearsay guards must remain active
    for real_defect in (
        "내 차 1년 탔는데 화재 발생 없지 않아요",
        "내 차 1년 탔는데 화재 발생 없다더니 불 났어요",
        "내 차 주행 중 화재 발생 너무 심함",
    ):
        s3 = clf.evaluate_stage3_scoping(real_defect)
        rec = clf.classify(real_defect)
        assert "화재" not in s3["negated_defects"], f"False negation on: {real_defect} -> {s3}"
        assert rec.is_authentic_defect is True, f"Expected authentic defect for: {real_defect} -> {rec}"


def test_defect_classifier_retrospective_endings_not_treated_as_hearsay() -> None:
    """Direct-experience endings ('-던데', '-더니', '-길래') must not suppress first-person negations."""
    clf = DefectClassifier()

    assert _is_hearsay_token("안보이던데요") is False
    assert _is_hearsay_token("안들리더니") is False
    assert _is_hearsay_token("없길래") is False
    assert _is_hearsay_token("안보인다던데요") is True
    assert _is_hearsay_token("없다더니") is True
    assert _is_hearsay_token("없다길래") is True

    for neg_text, expected_term in (
        ("내 차 주행 중 단차 전혀 안보이던데요", "단차"),
        ("내 차 출고 후 잡소리 전혀 안들리더니 조용해요", "잡소리"),
        ("내 차 주행 중 소음 없던데요 만족합니다", "소음"),
    ):
        s3 = clf.evaluate_stage3_scoping(neg_text)
        rec = clf.classify(neg_text)
        assert expected_term in s3["negated_defects"], f"Failed negation for {neg_text}: {s3}"
        assert s3["polarity"] > 0.0
        assert rec.is_authentic_defect is False


def test_defect_classifier_unspaced_attached_eopda_hearsay_and_contrastive_guards() -> None:
    """Unspaced attached hearsay/contrastive '없...' forms must not falsely mark defects negated."""
    clf = DefectClassifier()

    for hearsay_case in (
        "내 차 1년 탔는데 단차없다더니 거짓말이네요",
        "내 차 1년 탔는데 단차없다는데 실제론 심해요",
        "내 차 출고했는데 소음없다고 해서 샀더니 잡소리 심해요",
        "내 차 주행 중 단차없기는커녕 문짝이 안 닫혀요",
    ):
        s3 = clf.evaluate_stage3_scoping(hearsay_case)
        rec = clf.classify(hearsay_case)
        assert s3["negated_defects"] == [], f"False negation on unspaced hearsay: {hearsay_case} -> {s3}"
        assert s3["polarity"] < 0.0
        assert rec.is_authentic_defect is True

    # Real unspaced attached negations still negate
    real_neg = clf.evaluate_stage3_scoping("내 차 1년 탔는데 단차없습니다 만족해요")
    assert "단차" in real_neg["negated_defects"]
    assert real_neg["polarity"] > 0.0


def test_defect_classifier_unspaced_causal_marker_on_window_zero() -> None:
    """Causal markers attached to window[0] ('단차때문에', '잡소리탓에') must prevent false negation."""
    clf = DefectClassifier()

    for causal_complaint in (
        "내 차 주행 중 단차때문에 안 샀어요",
        "내 차 주행 중 잡소리탓에 운전 안 됨",
        "내 차 출고 후 단차때문에 잠 못 잤어요",
    ):
        s3 = clf.evaluate_stage3_scoping(causal_complaint)
        rec = clf.classify(causal_complaint)
        assert s3["negated_defects"] == [], f"False negation on causal window[0]: {causal_complaint} -> {s3}"
        assert s3["polarity"] < 0.0
        assert rec.is_authentic_defect is True

    # Spaced/attached subject on defect without causal marker still allows negation
    neg_subject = clf.evaluate_stage3_scoping("내 차 출고 후 단차가 안 생겼어요")
    assert "단차" in neg_subject["negated_defects"]
    assert neg_subject["polarity"] > 0.0


def test_defect_classifier_copula_affirmative_suffixes_prevent_cross_clause_leak() -> None:
    """Copula affirmative endings ('이에요', '예요', '입니다', '이다', '임') affirm defects across clauses."""
    clf = DefectClassifier()

    for mixed_complaint in (
        "내 차 브레이크 먹통은 없고, 내비 먹통이에요",
        "내 차 브레이크 먹통은 없고, 내비 먹통입니다",
        "내 차 브레이크 먹통은 없고, 내비 먹통임",
        "내 차 브레이크 먹통은 없고, 내비 먹통이다",
        "내 차 도어 단차는 없고, 트렁크 단차예요",
    ):
        s3 = clf.evaluate_stage3_scoping(mixed_complaint)
        rec = clf.classify(mixed_complaint)
        assert s3["negated_defects"] == [], f"Cross-clause negation leaked: {mixed_complaint} -> {s3}"
        assert s3["polarity"] < 0.0
        assert rec.is_authentic_defect is True

    # Negated copula must still negate
    neg_copula = clf.evaluate_stage3_scoping("내 차 출고했는데 단차 전혀 아니에요")
    assert "단차" in neg_copula["negated_defects"]
    assert neg_copula["polarity"] > 0.0
    assert clf.classify("내 차 출고했는데 단차 전혀 아니에요").is_authentic_defect is False
