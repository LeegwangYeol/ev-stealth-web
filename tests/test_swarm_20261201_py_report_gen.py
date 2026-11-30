"""Targeted regression tests for 2026-12-01 py-report-gen audit fixes."""

from __future__ import annotations

from enum import Enum
import json
import os
from pathlib import Path
from types import MappingProxyType
from unittest.mock import MagicMock, patch

import pytest

import run_tracker
from tracker.report_generator import ReportGenerator, _get_field, _safe_int_val
from tracker.subsidy_models import PopularModelEntry


class _CatEnum(Enum):
    PASSENGER = "passenger"


def test_get_field_ignores_primitive_methods_and_supports_mapping_proxy() -> None:
    """_get_field must not expose built-in str/list methods and must read MappingProxyType keys."""
    assert _get_field("malformed_string", "title") is None
    assert _get_field("malformed_string", "count") is None
    assert _get_field(["x"], "count") is None
    assert _get_field(123, "real") is None

    proxy = MappingProxyType({"title": "ICCU 결함", "items": "custom_value"})
    assert _get_field(proxy, "title") == "ICCU 결함"
    assert _get_field(proxy, "items") == "custom_value"


def test_report_generator_malformed_records_and_enum_categories() -> None:
    """ReportGenerator handles malformed string records, MappingProxyType, Enum categories, and blank fallback keys."""
    rg = ReportGenerator()

    # Malformed string item alongside valid critical defect should not emit "<built-in method title>"
    defect_md = rg.generate_defect_briefing(
        {
            "reports": [
                "malformed_str_entry",
                {"severity_index": 8.5, "defect_category": "BATTERY", "defect_topic": "   ", "title": "충전 불가"},
            ],
            "statistics": {"critical_defect_count": ""},
        }
    )
    assert "<built-in method" not in defect_md
    assert "고위험/긴급 결함: 1건" in defect_md
    assert "충전 불가" in defect_md

    # Passing a single dataclass with __iter__ (PopularModelEntry) to generate_statistical_report
    # must treat it as invalid non-sequence input (0 records) rather than iterating field names
    model = PopularModelEntry(
        model_id="ev6",
        name_ko="EV6",
        manufacturer="기아",
        battery_type="NCM",
        battery_capacity_kwh=77.4,
        rated_range_km=475,
        base_price_krw=55_000_000,
        price_subsidy_ratio=1.0,
        national_subsidy_krw=6_500_000,
        regional_subsidy_samples={"KR-11": {"local_subsidy_krw": 1_500_000}},
    )
    stat_md = rg.generate_statistical_report(model)  # type: ignore[arg-type]
    assert "총 0건" in stat_md

    # Enum category in list-based region categories + blank primary numeric fields in model dict
    payload = {
        "regions": [
            {
                "name_ko": "서울특별시",
                "overall_depletion_rate": "",
                "depletion_rate": 96.5,
                "categories": [{"category": _CatEnum.PASSENGER, "remaining_units": 42}],
            }
        ],
        "popular_models_matrix": [
            model,
            MappingProxyType(
                {
                    "manufacturer": "현대",
                    "name_ko": "아이오닉 6",
                    "base_price_krw": "",
                    "price_krw": 52_000_000,
                    "national_subsidy_krw": "",
                    "national_subsidy": 6_900_000,
                    "regional_subsidy_samples": {"KR-11": {"local_subsidy_krw": 1_500_000}},
                }
            ),
        ],
    }
    briefing = rg.generate_subsidy_briefing(payload, include_models=True)
    assert "서울특별시 (96.5%, 잔여: 42대)" in briefing
    assert "5,200만 원" in briefing
    assert "690만 원" in briefing
    assert "840만 원" in briefing


def test_safe_int_val_guards_extreme_decimal_exponent() -> None:
    """_safe_int_val rejects huge Decimal exponents instead of allocating massive integers."""
    from decimal import Decimal

    assert _safe_int_val(Decimal("1e50000"), default=-1) == -1
    assert _safe_int_val(Decimal("42.9"), default=-1) == 42


def test_run_tracker_sync_defect_reports_null_bytes_and_unacquired_lock(tmp_path: Path) -> None:
    """run_tracker.sync_defect_reports safely aborts on null bytes and unacquired FileLock."""
    assert run_tracker.validate_defect_reports_file("bad\x00path.json") is False
    assert run_tracker.sync_defect_reports(web_dir="bad\x00web") == []
    assert run_tracker.sync_defect_reports(root_dir="bad\x00root") == []
    assert run_tracker.auto_heal_mirrored_parity(repo_root="bad\x00repo") == []

    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()
    (root_dir / "daily_reports.json").write_text(json.dumps({"reports": [{"id": "r1"}]}), encoding="utf-8")

    class _UnacquiredLock:
        def __init__(self, *args, **kwargs):
            self.acquired = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return False

    with patch("tracker.atomic_writer.FileLock", _UnacquiredLock):
        assert run_tracker.sync_defect_reports(root_dir=root_dir, web_dir=web_dir, run_crawler=True) == []
        assert run_tracker.auto_heal_mirrored_parity(repo_root=str(tmp_path)) == []

    assert not (web_dir / "daily_reports.json").exists()


def test_run_tracker_cli_whitespace_env_and_null_byte_paths(tmp_path: Path) -> None:
    """Whitespace EV_TRACKER_WEB_DIR falls back to EV_WEB_DIR; null-byte CLI paths exit cleanly with code 2."""
    with patch.dict(os.environ, {"EV_TRACKER_WEB_DIR": "   ", "EV_WEB_DIR": str(tmp_path)}):
        args = run_tracker.parse_arguments([])
        assert args.web_dir == tmp_path

    assert run_tracker.main(["--output", "bad\x00out.json"]) == 2
    assert run_tracker.main(["--web-dir", "bad\x00web"]) == 2


def test_run_tracker_sync_defect_reports_handles_none_crawler_result(tmp_path: Path) -> None:
    """sync_defect_reports handles pipeline.run returning None without warning/crashing."""
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()
    (root_dir / "daily_reports.json").write_text(json.dumps({"reports": [{"id": "r1"}]}), encoding="utf-8")

    mock_pipeline = MagicMock()
    mock_pipeline.__enter__.return_value = mock_pipeline
    mock_pipeline.run.return_value = None

    with patch("run_scraper.ScraperPipeline", return_value=mock_pipeline):
        written = run_tracker.sync_defect_reports(root_dir=root_dir, web_dir=web_dir, run_crawler=True)

    assert str(web_dir / "daily_reports.json") in written
