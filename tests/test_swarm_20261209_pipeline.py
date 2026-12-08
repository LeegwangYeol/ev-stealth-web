"""Regression tests for 2026-12-09 Backend Pipeline & Filters swarm remediation."""

from __future__ import annotations

from pathlib import Path
import sys
import time

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from filters.defect_classifier import DefectClassifier
from filters.vehicle_matcher import BRAND_TESLA, extract_vehicle_info
from scrapers.common_utils import (
    _find_tag_end as scraper_find_tag_end,
    clean_html_text as scraper_clean_html_text,
)
from utils.http_client import (
    _find_tag_end_linear,
    clean_html_text as http_clean_html_text,
)


def test_http_clean_html_text_script_style_comment_precedence() -> None:
    """'<!--' inside <script>/<style> must not swallow subsequent HTML document text."""
    assert (
        http_clean_html_text('<script>var x = "<!--";</script><p>Real post body</p>')
        == "Real post body"
    )
    assert (
        http_clean_html_text('<script>var x = "<!--";</script><p>Keep me</p><!-- tail -->')
        == "Keep me"
    )
    assert (
        http_clean_html_text('<style>/* <!-- */</style><div>Styled body</div>')
        == "Styled body"
    )
    assert (
        http_clean_html_text(
            '<script>var a = "<!--";</script><p>Middle body</p><script>var b = "-->";</script><p>End</p>'
        )
        == "Middle body\nEnd"
    )
    # Comments outside <script>/<style> still take precedence over script tags inside comments
    assert (
        http_clean_html_text('<!-- <script>alert(1)</script> --><p>Visible</p>')
        == "Visible"
    )
    # HTML5 short comments and unclosed trailing comments still behave cleanly
    assert (
        http_clean_html_text("<!--><p>첫번째</p><!---><span>두번째</span><!-- ignored -->")
        == "첫번째\n두번째"
    )
    assert http_clean_html_text("<p>정상 본문</p><!-- unclosed comment") == "정상 본문"


def test_find_tag_end_and_clean_html_text_unclosed_attribute_quotes() -> None:
    """Unclosed quotes inside <script>/<style> tags must not scan past '<' into following tags."""
    payload_script = '<script title="unclosed>alert(1)</script><p>hello "world"</p>'
    payload_style = '<style media="unclosed>body{color:red}</style><p>keep "text"</p>'

    assert http_clean_html_text(payload_script) == 'hello "world"'
    assert http_clean_html_text(payload_style) == 'keep "text"'
    assert scraper_clean_html_text(payload_script) == 'hello "world"'
    assert scraper_clean_html_text(payload_style) == 'keep "text"'

    # Valid '>' and '<' inside properly closed attribute quotes remain supported
    valid_tag = '<div data-expr="a > b" data-lt="1 < 2" class="bodyCont">'
    assert _find_tag_end_linear(valid_tag, 4) == len(valid_tag) - 1
    assert scraper_find_tag_end(valid_tag, 4) == len(valid_tag) - 1

    # Linear O(N) runtime on adversarial interleaved unclosed quotes
    adversarial = '<script a="x> b="' * 5000 + "<p>ok</p>"
    t0 = time.perf_counter()
    res = http_clean_html_text(adversarial)
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.5
    assert res == ""


def test_defect_classifier_simhan_nominalized_negation() -> None:
    """Adnominal '심한' followed by nominalized copula negation ('심한 건 아님') must negate the defect."""
    clf = DefectClassifier()

    negated_cases = [
        "단차가 심한 건 아님",
        "단차가 심한건 아님",
        "단차가 심한 게 아니에요",
        "단차가 심한게 아니다",
        "단차가 심한 편은 아님",
        "단차가 심한 건 전혀 아님",
        "단차가 심한건 전혀 아님",
        "단차가 심한건아님",
        "단차심한 건 아님",
        "소음이 심한 건 아닙니다",
    ]
    for phrase in negated_cases:
        s3 = clf.evaluate_stage3_scoping(phrase)
        assert s3["negated_defects"], f"Expected negated defect for: {phrase} -> {s3}"
        assert s3["polarity"] > 0.0, f"Expected positive polarity for: {phrase} -> {s3}"

        rec = clf.classify(f"내 차 출고 후 주행해보니 {phrase}")
        assert rec.is_authentic_defect is False, f"Negated defect accepted: {phrase} -> {rec}"

    # Multi-clause: negated '단차' in clause 1 must not suppress affirmed '누수' in clause 2
    s3_multi = clf.evaluate_stage3_scoping("단차가 심한 건 아님 근데 누수가 심함")
    assert "단차" in s3_multi["negated_defects"]
    assert "누수" not in s3_multi["negated_defects"]
    assert s3_multi["polarity"] < 0.0

    # Affirmed '심한' without negation remains negative
    for affirmed_phrase in (
        "단차가 심한 편임",
        "단차가 심한 건 맞음",
        "단차가 심한 건 아니라고 하던데 실제로는 단차 심함",
    ):
        s3_aff = clf.evaluate_stage3_scoping(affirmed_phrase)
        assert s3_aff["negated_defects"] == []
        assert s3_aff["polarity"] < 0.0


def test_defect_classifier_double_negation_for_negative_lexicon_words() -> None:
    """Double negation ('결함이 없는 건 아님') must keep negative polarity and not flip to +0.70."""
    clf = DefectClassifier()

    double_neg_cases = [
        "결함이 없는 건 아님",
        "결함이 없는건 아님",
        "결함이 없는 게 아니다",
        "결함이 없는게 아니에요",
        "결함이 없는 건 전혀 아님",
        "결함이 전혀 없는 건 아님",
        "결함이 없는건아님",
        "결함없는 건 아님",
        "결함없는건 아님",
        "결함없는건아님",
        "문제가 없는 건 아님",
        "고장이 없는 게 아니에요",
        "결함이 없는 건 아닙니다",
    ]
    for phrase in double_neg_cases:
        s3 = clf.evaluate_stage3_scoping(phrase)
        assert s3["negated_defects"] == [], f"Double negation falsely negated: {phrase} -> {s3}"
        assert s3["polarity"] < 0.0, f"Expected negative polarity for: {phrase} -> {s3}"

        if "결함" in phrase or "고장" in phrase:
            rec = clf.classify(f"내 차 출고 후 주행 중에 도어 {phrase}")
            assert rec.is_authentic_defect is True, f"Double-negated defect rejected: {phrase} -> {rec}"
            assert rec.sentiment_polarity < 0.0

    # Genuine single negations (including '결함이 없는 게 장점') must still negate cleanly
    for single_neg in (
        "결함이 없는 게 장점",
        "결함없는 게 장점",
        "결함이 전혀 없음",
        "문제가 하나도 없어요",
    ):
        s3 = clf.evaluate_stage3_scoping(single_neg)
        assert len(s3["negated_defects"]) > 0, f"Single negation failed: {single_neg} -> {s3}"
        assert s3["polarity"] > 0.0, f"Expected positive polarity: {single_neg} -> {s3}"


def test_vehicle_matcher_brand_prefixed_highland_and_juniper() -> None:
    """Brand-prefixed '테슬라 M3 하이랜드' and '테슬라 MY 주니퍼' must resolve to the trim model."""
    highland_inputs = [
        "테슬라 M3 하이랜드 후기",
        "테슬라M3 하이랜드",
        "Tesla M3 Highland review",
        "M3 하이랜드 출고",
    ]
    for text in highland_inputs:
        assert extract_vehicle_info(text) == (BRAND_TESLA, "Model 3 Highland"), text

    juniper_inputs = [
        "테슬라 MY 주니퍼",
        "테슬라MY 주니퍼",
        "Tesla MY Juniper review",
        "MY 주니퍼 시승",
    ]
    for text in juniper_inputs:
        assert extract_vehicle_info(text) == (BRAND_TESLA, "Model Y Juniper"), text

    # Base models without trim keywords still resolve to base Model 3 / Model Y
    assert extract_vehicle_info("테슬라 M3 후기") == (BRAND_TESLA, "Model 3")
    assert extract_vehicle_info("테슬라 MY 후기") == (BRAND_TESLA, "Model Y")
