"""Regression tests for py-tracker 2026-11-29 audit fixes."""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
import errno
import importlib
import json
import math
import os
from pathlib import Path
import sys
import time
import unicodedata
from unittest import mock

import pytest

_LOCAL_ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def _local_tracker_modules():
    """Ensure tracker.* imports resolve to ev-stealth-web/tracker."""
    import tracker.defect_tracker as current_dt

    local_tracker_dir = (_LOCAL_ROOT / "tracker").resolve()
    current_file = Path(current_dt.__file__).resolve()
    if current_file.parent == local_tracker_dir:
        yield (
            importlib.import_module("tracker.atomic_writer"),
            importlib.import_module("tracker.defect_tracker"),
            importlib.import_module("tracker.report_generator"),
            importlib.import_module("tracker.subsidy_models"),
            importlib.import_module("tracker.subsidy_tracker"),
        )
        return

    saved_modules = {k: v for k, v in sys.modules.items() if k == "tracker" or k.startswith("tracker.")}
    saved_path = list(sys.path)
    try:
        for k in list(saved_modules):
            sys.modules.pop(k, None)
        sys.path.insert(0, str(_LOCAL_ROOT))
        aw = importlib.import_module("tracker.atomic_writer")
        dt = importlib.import_module("tracker.defect_tracker")
        rg = importlib.import_module("tracker.report_generator")
        sm = importlib.import_module("tracker.subsidy_models")
        st = importlib.import_module("tracker.subsidy_tracker")
        yield aw, dt, rg, sm, st
    finally:
        for k in list(sys.modules):
            if k == "tracker" or k.startswith("tracker."):
                sys.modules.pop(k, None)
        sys.modules.update(saved_modules)
        sys.path[:] = saved_path


@pytest.fixture
def local_tracker():
    with _local_tracker_modules() as mods:
        yield mods


def test_get_statistics_does_not_poison_strict_json_cache(tmp_path: Path, local_tracker) -> None:
    _aw, dt_mod, _rg, _sm, _st = local_tracker
    report_file = tmp_path / "daily_reports.json"
    report_file.write_text(
        '{"reports": [{"id": "bad-1", "defect_category": "BATTERY", "negativity_score": NaN, "severity_index": Infinity}]}',
        encoding="utf-8",
    )

    dt = dt_mod.DefectTracker(root_data_dir=tmp_path, web_data_dir=tmp_path, reports_file=report_file)
    stats = dt.get_statistics(file_path=report_file)
    assert stats["total_filtered_defects"] == 1
    assert stats["avg_negativity_score"] == 0.0

    # Strict callers must NOT hit the non-strict cache entry; they must reject and quarantine.
    assert dt.load_reports(file_path=report_file) == []
    assert not report_file.exists()
    assert len(list(tmp_path.glob("daily_reports.corrupt_*.json"))) == 1


def test_get_statistics_does_not_poison_primary_or_query_cache(tmp_path: Path, local_tracker) -> None:
    _aw, dt_mod, _rg, _sm, _st = local_tracker
    report_file = tmp_path / "daily_reports.json"
    report_file.write_text(
        '{"reports": [{"id": "bad-2", "defect_category": "ICCU", "negativity_score": NaN}]}',
        encoding="utf-8",
    )

    dt = dt_mod.DefectTracker(root_data_dir=tmp_path, web_data_dir=tmp_path, reports_file=report_file)
    dt.get_statistics(file_path=report_file)

    assert dt.query_defects(category="ICCU", file_path=report_file) == []
    assert not report_file.exists()

    # Also test primary load_reports() when file_path was passed to get_statistics first
    report_file.write_text(
        '{"reports": [{"id": "bad-3", "defect_category": "ICCU", "negativity_score": Infinity}]}',
        encoding="utf-8",
    )
    dt2 = dt_mod.DefectTracker(root_data_dir=tmp_path, web_data_dir=tmp_path, reports_file=report_file)
    dt2.get_statistics(file_path=report_file)
    assert dt2.load_reports() == []


def test_sync_defect_reports_aborts_when_file_lock_not_acquired(tmp_path: Path, local_tracker) -> None:
    _aw, dt_mod, _rg, _sm, _st = local_tracker
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()

    src = root_dir / "daily_reports.json"
    src.write_text(json.dumps({"reports": [{"id": "r1", "defect_category": "BATTERY"}]}), encoding="utf-8")

    mock_pipeline = mock.MagicMock()
    dt = dt_mod.DefectTracker(root_data_dir=root_dir, web_data_dir=web_dir, pipeline=mock_pipeline)

    class _UnacquiredLock:
        def __init__(self, *args, **kwargs):
            self.acquired = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return None

    with mock.patch("tracker.atomic_writer.FileLock", _UnacquiredLock):
        written = dt.sync_defect_reports(web_dir=web_dir, run_crawler=True, lock_timeout=0.05)

    assert written == []
    mock_pipeline.run.assert_not_called()
    assert not (web_dir / "daily_reports.json").exists()


def test_file_lock_stale_break_skips_unlink_when_inode_changed_concurrently(tmp_path: Path, local_tracker) -> None:
    aw, _dt, _rg, _sm, _st = local_tracker
    lock_path = tmp_path / "race.lock"
    old_time = time.time() - 500.0
    lock_path.write_text(f"pid=9999999\ntime={old_time}\n", encoding="utf-8")
    os.utime(lock_path, (old_time, old_time))

    import fcntl

    real_flock = fcntl.flock
    unlink_calls = []
    real_unlink = os.unlink

    def spy_unlink(p):
        unlink_calls.append(str(p))
        return real_unlink(p)

    # Simulate another process replacing lock_path with a fresh inode right after initial EAGAIN
    call_idx = 0

    def racing_flock(fd, op):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            # Replace lock_path with a new inode & fresh metadata while caller saw stale inode #1
            real_unlink(lock_path)
            lock_path.write_text(f"pid={os.getpid()}\ntime={time.time()}\n", encoding="utf-8")
            raise OSError(errno.EAGAIN, "Resource temporarily unavailable")
        return real_flock(fd, op)

    with mock.patch("tracker.atomic_writer.fcntl.flock", side_effect=racing_flock), mock.patch(
        "tracker.atomic_writer.os.unlink", side_effect=spy_unlink
    ):
        lock = aw.FileLock(lock_path, timeout=0.5, poll_interval=0.01, stale_timeout=100.0)
        with lock:
            assert lock.acquired

    # FileLock must NOT unlink the newly replaced inode!
    assert unlink_calls == []


def test_atomic_writer_normalizes_negative_zero(local_tracker) -> None:
    aw, _dt, _rg, _sm, _st = local_tracker

    val_float = aw.sanitize_nan_inf(-0.0)
    assert val_float == 0.0
    assert math.copysign(1.0, val_float) == 1.0

    val_dec = aw._decimal_to_finite_float(Decimal("-0.0"))
    assert val_dec == 0.0
    assert math.copysign(1.0, val_dec) == 1.0

    val_complex = aw.sanitize_nan_inf(complex(-0.0, -0.0))
    assert math.copysign(1.0, val_complex["real"]) == 1.0
    assert math.copysign(1.0, val_complex["imag"]) == 1.0

    default_complex = aw._json_default(complex(-0.0, -0.0))
    assert math.copysign(1.0, default_complex["real"]) == 1.0
    assert math.copysign(1.0, default_complex["imag"]) == 1.0

    dumped = json.dumps(aw.sanitize_nan_inf({"x": -0.0, -0.0: 2, Decimal("-0.0"): 1, "c": complex(-0.0, -0.0)}))
    assert "-0.0" not in dumped


def test_report_generator_normalizes_negative_zero_dsi_and_nfc_and_whitespace_fallbacks(tmp_path: Path, local_tracker) -> None:
    _aw, dt_mod, rg_mod, _sm, _st = local_tracker
    rg = rg_mod.ReportGenerator()

    stat_md = rg.generate_statistical_report([{"severity_index": -0.001}])
    assert "-0.00 / 10.00" not in stat_md
    assert "0.00 / 10.00" in stat_md

    nfd_cat = unicodedata.normalize("NFD", "배터리")
    nfc_cat = unicodedata.normalize("NFC", "배터리")
    nfd_brand = unicodedata.normalize("NFD", "현대")
    nfc_brand = unicodedata.normalize("NFC", "현대")

    briefing = rg.generate_defect_briefing(
        [
            {"defect_category": nfd_cat, "vehicle_brand": nfd_brand, "severity_index": 8.0, "defect_topic": "   ", "title": "열화"},
            {"defect_category": nfc_cat, "vehicle_brand": nfc_brand, "severity_index": 5.0},
            {"defect_category": "   ", "category": "ICCU"},
        ]
    )
    assert f"**{nfc_cat}**: 2건 (66.7%)" in briefing
    assert "**ICCU**: 1건 (33.3%)" in briefing
    assert "**[현대]** 열화" in briefing

    stat_nfc = rg.generate_statistical_report(
        [
            {"defect_category": nfd_cat, "source": "   ", "platform": "클리앙", "vehicle_brand": nfd_brand},
            {"defect_category": nfc_cat, "source": "클리앙", "vehicle_brand": nfc_brand},
        ]
    )
    assert f"| {nfc_cat} | 2 | 100.0% |" in stat_nfc
    assert "| 클리앙 | 2 | 100.0% |" in stat_nfc

    # DefectTracker.get_statistics _coerce_count_map NFC key normalization
    stats_file = tmp_path / "nfc_stats.json"
    stats_file.write_text(
        json.dumps(
            {
                "reports": [],
                "statistics": {
                    "total_filtered_defects": 3,
                    "category_distribution": {nfd_cat: 1, nfc_cat: 2},
                },
            }
        ),
        encoding="utf-8",
    )
    dt = dt_mod.DefectTracker(root_data_dir=tmp_path, web_data_dir=tmp_path)
    loaded_stats = dt.get_statistics(file_path=stats_file)
    assert loaded_stats["category_distribution"] == {nfc_cat: 3}


def test_decimal_overflow_and_float_underflow_in_rate_and_velocity(local_tracker) -> None:
    _aw, _dt, _rg, sm, st = local_tracker

    assert st.calculate_depletion_rate("1e999999", "2e999999") == 50.0
    assert st.calculate_depletion_rate(Decimal("1e999999"), Decimal("2e999999")) == 50.0
    assert st.calculate_depletion_rate("1e999999", "1e-10", clamp_100=True) == 100.0
    assert st.calculate_depletion_rate("1e999999", "1e-10", clamp_100=False) == 0.0
    assert st.calculate_depletion_rate("1e-400", "2e-400") == 50.0

    assert sm._safe_rate_percent("1e999999", "2e999999") == 50.0
    assert sm._safe_rate_percent(Decimal("1e999999"), Decimal("2e999999")) == 50.0
    assert sm._safe_rate_percent("1e999999", "1e-10") == 0.0
    assert sm._safe_rate_percent("1e-400", "2e-400") == 50.0

    assert st.calculate_depletion_velocity("1", "1e999999", "1e-10") == 0.0
    assert st.calculate_depletion_velocity("1e999999", "2e999999", "1e999999") == 1.0


def test_nationwide_summary_and_schema_validation_and_group_none_filtering(tmp_path: Path, local_tracker) -> None:
    _aw, _dt, _rg, sm, st = local_tracker
    tracker = st.SubsidyTracker(validate_cache=True, quarantine_corrupted=True)

    # RegionRecord with blank overall_status and default overall_depletion_rate=0.0 must classify from categories
    reg = sm.RegionRecord(
        region_id="KR-27",
        name_ko="대구광역시",
        name_en="Daegu",
        tier="metropolitan",
        overall_depletion_rate=0.0,
        overall_status="",
        residency_requirement_days=30,
        supplementary_budget_added=False,
        categories={
            "passenger": sm.CategoryMetrics(
                announced_units=100,
                applied_units=96,
                delivered_units=50,
                remaining_units=4,
                depletion_rate=96.0,
                delivery_rate=50.0,
                status="CRITICAL",
                max_local_subsidy_krw=3_000_000,
                max_total_subsidy_krw=9_500_000,
            )
        },
    )
    summary = tracker.compute_nationwide_summary([reg])
    assert summary.alert_region_counts["critical"] == 1
    assert summary.alert_region_counts["healthy"] == 0

    # load_cached_payload(validate=True) must reject non-dict category values like {"passenger": None}
    bad_cache = tmp_path / "bad_cat_val.json"
    bad_cache.write_text(
        json.dumps({"regions": [{"region_id": f"KR-{i}", "categories": {"passenger": None}} for i in range(17)]}),
        encoding="utf-8",
    )
    assert tracker.load_cached_payload(bad_cache, validate=True, quarantine=True) is None
    assert not bad_cache.exists()

    # execute_tracking_cycle must reject live_data with non-dict category values and fall back
    bad_live = {
        "regions": [{"region_id": f"KR-{i}", "categories": {"passenger": "corrupt"}} for i in range(17)]
    }
    with mock.patch.object(tracker, "fetch_live_updates", return_value=bad_live):
        payload, is_fallback = tracker.execute_tracking_cycle()
    assert is_fallback is True
    assert len(payload.regions) >= 17

    # compute_regional_group_summaries & group_regions_by_type ignore None elements
    grouped = st.group_regions_by_type([reg, None])
    assert "other" not in grouped
    group_sums = tracker.compute_regional_group_summaries([reg, None])
    assert group_sums["metropolitan_cities"]["region_count"] == 1
    assert group_sums["metropolitan_cities"]["regions"] == ["대구광역시"]
    assert "other" not in group_sums
