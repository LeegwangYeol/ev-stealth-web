"""Targeted regression tests for 2026-12-01 py-scripts audit fixes."""

from __future__ import annotations

import contextlib
import io
import json
import math
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

WEB_ROOT = Path(__file__).resolve().parent.parent
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from scripts import cross_aggregator
from scripts import generate_report
from scripts import sentiment_engine
from scripts import statistical_ranker
from scripts import sync_defect_reports as sdr
from scripts import validate_data


def test_validate_data_handles_unhashable_status_and_null_byte_paths(tmp_path: Path) -> None:
    """validate_subsidy_data handles list/dict status cleanly and validators handle null-byte paths."""
    sub_file = tmp_path / "ev_subsidy_data.json"
    payload = {
        "metadata": {"version": "1.0", "generated_at": "2026-12-01", "policy_year": 2026, "currency": "KRW"},
        "alert_thresholds": {
            t: {"min_percent": 0.0, "max_percent": 100.0, "severity": t}
            for t in ("HEALTHY", "CAUTION", "WARNING", "CRITICAL", "DEPLETED")
        },
        "nationwide_summary": {
            "total_announced_units": 100,
            "total_applied_units": 50,
            "total_remaining_units": 50,
            "nationwide_depletion_rate": 50.0,
        },
        "regions": [
            {
                "iso_code": "KR-11",
                "name_ko": "서울",
                "categories": {
                    "passenger": {
                        "announced_units": 10,
                        "applied_units": 5,
                        "remaining_units": 5,
                        "depletion_rate": 50.0,
                        "status": ["HEALTHY"],
                    },
                    "commercial": {
                        "announced_units": 10,
                        "applied_units": 5,
                        "remaining_units": 5,
                        "depletion_rate": 50.0,
                        "status": "HEALTHY",
                    },
                    "bus": {
                        "announced_units": 10,
                        "applied_units": 5,
                        "remaining_units": 5,
                        "depletion_rate": 50.0,
                        "status": "HEALTHY",
                    },
                },
                "municipalities": [
                    {
                        "name_ko": "강남구",
                        "announced_units": 5,
                        "applied_units": 2,
                        "remaining_units": 3,
                        "depletion_rate": 40.0,
                        "status": {"tier": "HEALTHY"},
                    }
                ],
            }
        ],
    }
    sub_file.write_text(json.dumps(payload), encoding="utf-8")

    ok, errs, _ = validate_data.validate_subsidy_data(sub_file)
    assert not ok
    assert any("unknown status" in e for e in errs)
    assert any("invalid status" in e for e in errs)

    bad_path = str(tmp_path / "bad\x00file.json")
    for fn in (
        lambda: validate_data.validate_database(bad_path, bad_path),
        lambda: validate_data.validate_subsidy_data(bad_path),
        lambda: validate_data.validate_models_matrix(bad_path),
        lambda: validate_data.validate_daily_reports(bad_path),
        lambda: validate_data.validate_data_parity(bad_path, bad_path),
    ):
        v_ok, v_errs, _ = fn()
        assert not v_ok
        assert len(v_errs) > 0


def test_sync_defect_reports_preserves_id_and_core_fields_on_url_merge() -> None:
    """deduplicate_reports/merge_report_records retains valid id and missing core fields on URL match."""
    records = [
        {
            "id": None,
            "url": "https://www.bobaedream.co.kr/view?code=electric&No=999",
            "source": "",
            "title": "   ",
            "vehicle_model": "",
            "defect_category": "",
        },
        {
            "id": "rep-999",
            "url": "http://bobaedream.co.kr/view?code=electric&No=999/",
            "source": "bobaedream",
            "title": "ICCU 셧다운 발생",
            "vehicle_model": "Ioniq 5",
            "defect_category": "BATTERY_CHARGING",
        },
    ]
    deduped, removed = sdr.deduplicate_reports(records)
    assert removed == 1
    assert len(deduped) == 1
    merged = deduped[0]
    assert merged["id"] == "rep-999"
    assert merged["source"] == "bobaedream"
    assert merged["title"] == "ICCU 셧다운 발생"
    assert merged["vehicle_model"] == "Ioniq 5"
    assert merged["defect_category"] == "BATTERY_CHARGING"

    norm = sdr.normalize_report_item(merged)
    assert norm["id"] == "rep-999"


def test_cross_aggregator_lowercases_category_consistently() -> None:
    """aggregate_by_brand, vehicle_model, and temporal normalize category casing like contingency tables."""
    agg = cross_aggregator.CrossAggregator()
    records = [
        {
            "platform": "bobaedream",
            "target_vehicle": "Tesla Model Y",
            "category": "  PARKING  ",
            "sentiment_tier": "NEGATIVE",
            "dsi_score": 7.5,
            "polarity_score": -0.6,
            "collected_at": "2025-05-01T00:00:00Z",
            "raw_quote": "주차 문제 발생",
        }
    ]

    brands = agg.aggregate_by_brand(records)
    assert brands["Tesla"]["category_breakdown"]["parking"] == 1
    assert "PARKING" not in brands["Tesla"]["category_breakdown"]

    vehicles = agg.aggregate_by_vehicle_model(records)
    assert vehicles["Tesla Model Y"]["category_breakdown"]["parking"] == 1
    assert "PARKING" not in vehicles["Tesla Model Y"]["category_breakdown"]

    temporal = agg.aggregate_by_temporal_trend(records)
    assert temporal["2025"]["category_distribution"].get("parking") == 1


def test_statistical_ranker_sanitizes_non_finite_dsi_from_custom_engine() -> None:
    """StatisticalRanker clamps non-finite/bool/None dsi_score values to 0.0."""

    class BadDsiSentiment:
        def classify(self, text: str, tokens=None):
            return type(
                "Res",
                (),
                {
                    "polarity_score": -0.5,
                    "tier_label": "NEGATIVE",
                    "dsi_score": float("nan"),
                    "dsi_breakdown": {},
                    "detected_complaints": [],
                },
            )()

    records = [
        {
            "target_vehicle": "Tesla Model Y",
            "post_title": "정신병 와이퍼",
            "defect_topic": "정신병 와이퍼",
            "raw_quote": "테슬라 정신병 와이퍼 오작동",
        }
    ]
    ranker = statistical_ranker.StatisticalRanker(records, sentiment_engine=BadDsiSentiment())
    assert all(math.isfinite(x) for x in ranker.doc_dsi_scores)

    top = ranker.compute_top_keywords(top_n=3)
    brand_top = ranker.compute_brand_top_keywords(brand="tesla", top_n=3)
    serialized = json.dumps({"top": top, "brand": brand_top}, allow_nan=False)
    assert "top" in serialized


def test_sentiment_engine_preserves_multi_dimension_dsi_rules() -> None:
    """SentimentEngine detects safety, functional, economic, social, and convenience dimensions."""
    eng = sentiment_engine.SentimentEngine()
    res = eng.classify("화재 불쇼 ICCU 벽돌페달 3.5kW 전손 입차거부 뱀파이어드레인")
    assert res.dsi_breakdown["safety"] >= 9.0
    assert res.dsi_breakdown["functional"] >= 8.0
    assert res.dsi_breakdown["economic"] >= 9.0
    assert res.dsi_breakdown["social"] >= 9.0
    assert res.dsi_breakdown["convenience"] >= 8.0
    assert 0.0 <= res.dsi_score <= 10.0
    assert len(res.detected_complaints) >= 5


def test_generate_report_main_exits_cleanly_on_unwritable_output(tmp_path: Path) -> None:
    """generate_report.main prints error and exits with status 1 if --output points to a directory."""
    inp = tmp_path / "complaints.json"
    inp.write_text(
        json.dumps([{"platform": "bobaedream", "raw_quote": "ICCU 셧다운", "target_vehicle": "Ioniq 5"}]),
        encoding="utf-8",
    )
    slang = tmp_path / "slang.json"
    slang.write_text(json.dumps({"ICCU": {"category": "charging"}}), encoding="utf-8")
    out_dir = tmp_path / "existing_dir"
    out_dir.mkdir()
    casebook = tmp_path / "CASEBOOK.md"

    buf = io.StringIO()
    with patch.object(
        sys,
        "argv",
        [
            "generate_report.py",
            "--input",
            str(inp),
            "--slang",
            str(slang),
            "--output",
            str(out_dir),
            "--casebook",
            str(casebook),
        ],
    ):
        with contextlib.redirect_stdout(buf):
            with pytest.raises(SystemExit) as cm:
                generate_report.main()
    assert cm.value.code == 1
    assert "Failed to write statistical report" in buf.getvalue()
