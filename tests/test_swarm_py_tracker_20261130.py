"""Regression tests for py-tracker 2026-11-30 audit fixes."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import enum
import errno
import importlib
import json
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
            importlib.import_module("tracker.subsidy_baseline"),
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
        sb = importlib.import_module("tracker.subsidy_baseline")
        sm = importlib.import_module("tracker.subsidy_models")
        st = importlib.import_module("tracker.subsidy_tracker")
        yield aw, dt, rg, sb, sm, st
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


def _build_17_region_dict_list(sb) -> list[dict]:
    return [r.to_dict() for r in sb.build_initial_baseline().regions]


# ---------------------------------------------------------------------------
# 1. TOCTOU in DefectTracker._ensure_reports_loaded
# ---------------------------------------------------------------------------
def test_ensure_reports_loaded_toctou_does_not_poison_cache(tmp_path: Path, local_tracker) -> None:
    _aw, dt_mod, _rg, _sb, _sm, _st = local_tracker
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()
    report_path = root_dir / "daily_reports.json"

    old_payload = {"reports": [{"id": "old-1", "defect_category": "BATTERY"}]}
    new_payload = {"reports": [{"id": "new-2-updated", "defect_category": "ICCU"}]}
    report_path.write_text(json.dumps(old_payload), encoding="utf-8")
    old_mtime = time.time() - 10.0
    os.utime(report_path, (old_mtime, old_mtime))

    tracker = dt_mod.DefectTracker(root_data_dir=root_dir, web_data_dir=web_dir)

    orig_resolve = tracker._resolve_and_load_primary_reports

    def racing_resolve():
        cand, loaded, pre_stat = orig_resolve()
        # Simulate another process atomically replacing report_path right after read
        tmp_new = root_dir / "daily_reports.json.tmp"
        tmp_new.write_text(json.dumps(new_payload), encoding="utf-8")
        new_mtime = old_mtime + 5.0
        os.utime(tmp_new, (new_mtime, new_mtime))
        os.replace(tmp_new, report_path)
        return cand, loaded, pre_stat

    with mock.patch.object(tracker, "_resolve_and_load_primary_reports", side_effect=racing_resolve):
        first_reports = tracker.load_reports()

    assert [r["id"] for r in first_reports] == ["old-1"]

    # Subsequent read must detect the new file signature rather than serving stale cached old-1
    second_reports = tracker.load_reports()
    assert [r["id"] for r in second_reports] == ["new-2-updated"]


# ---------------------------------------------------------------------------
# 2. Lock coordination, permission preservation, and EXDEV in sync_defect_reports
# ---------------------------------------------------------------------------
def test_sync_defect_reports_respects_per_file_locks_and_preserves_permissions(
    tmp_path: Path, local_tracker
) -> None:
    aw, dt_mod, _rg, _sb, _sm, _st = local_tracker
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()

    src = root_dir / "daily_reports.json"
    tgt = web_dir / "daily_reports.json"

    src_data = {"reports": [{"id": "src-1", "defect_category": "BATTERY"}]}
    tgt_data = {"reports": [{"id": "tgt-existing", "defect_category": "MOTOR"}]}
    src.write_text(json.dumps(src_data), encoding="utf-8")
    tgt.write_text(json.dumps(tgt_data), encoding="utf-8")
    os.chmod(tgt, 0o640)
    src_mtime = time.time() - 60.0
    os.utime(src, (src_mtime, src_mtime))
    os.utime(tgt, (src_mtime - 30.0, src_mtime - 30.0))

    tracker = dt_mod.DefectTracker(root_data_dir=root_dir, web_data_dir=web_dir)

    # Simulate another process holding get_lock_path(tgt)
    real_lock_cls = aw.FileLock
    held_tgt_lock_path = str(aw.get_lock_path(tgt))

    class _TargetContendedLock:
        def __init__(self, lock_path, *args, **kwargs):
            self._is_tgt = str(lock_path) == held_tgt_lock_path
            self._inner = None if self._is_tgt else real_lock_cls(lock_path, *args, **kwargs)
            self.acquired = False

        def __enter__(self):
            if self._is_tgt:
                self.acquired = False
                return self
            self._inner.__enter__()
            self.acquired = self._inner.acquired
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            if self._inner is not None:
                return self._inner.__exit__(exc_type, exc_val, exc_tb)
            return None

    with mock.patch("tracker.atomic_writer.FileLock", _TargetContendedLock):
        written_contended = tracker.sync_defect_reports(lock_timeout=0.05)

    assert written_contended == []
    assert json.loads(tgt.read_text(encoding="utf-8")) == tgt_data

    # When uncontended, sync succeeds, preserves tgt permissions (0o640), and preserves src mtime
    written = tracker.sync_defect_reports()
    assert str(tgt) in written
    assert json.loads(tgt.read_text(encoding="utf-8")) == src_data
    assert (tgt.stat().st_mode & 0o777) == 0o640
    assert abs(tgt.stat().st_mtime - src_mtime) < 1e-3


def test_sync_defect_reports_handles_exdev_via_atomic_write_json(tmp_path: Path, local_tracker) -> None:
    _aw, dt_mod, _rg, _sb, _sm, _st = local_tracker
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()

    src = root_dir / "daily_reports.json"
    tgt = web_dir / "daily_reports.json"
    src_data = {"reports": [{"id": "exdev-1", "defect_category": "ICCU"}]}
    src.write_text(json.dumps(src_data), encoding="utf-8")

    tracker = dt_mod.DefectTracker(root_data_dir=root_dir, web_data_dir=web_dir)
    real_replace = os.replace
    calls = {"n": 0}

    def exdev_once(a, b):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_replace(a, b)

    with mock.patch("os.replace", side_effect=exdev_once):
        written = tracker.sync_defect_reports()

    assert str(tgt) in written
    assert json.loads(tgt.read_text(encoding="utf-8")) == src_data


# ---------------------------------------------------------------------------
# 3. load_full_report_data must not quarantine when FileLock is not acquired
# ---------------------------------------------------------------------------
def test_load_full_report_data_skips_quarantine_when_lock_unacquired(tmp_path: Path, local_tracker) -> None:
    _aw, dt_mod, _rg, _sb, _sm, _st = local_tracker
    corrupt_file = tmp_path / "daily_reports.json"
    corrupt_file.write_text("{corrupt json", encoding="utf-8")

    class _UnacquiredLock:
        def __init__(self, *args, **kwargs):
            self.acquired = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return None

    tracker = dt_mod.DefectTracker(root_data_dir=tmp_path, web_data_dir=tmp_path, reports_file=corrupt_file)
    with mock.patch("tracker.atomic_writer.FileLock", _UnacquiredLock):
        res = tracker.load_full_report_data(file_path=corrupt_file, quarantine_corrupted=True)

    assert res == {"reports": [], "statistics": {}}
    assert corrupt_file.exists()
    assert list(tmp_path.glob("daily_reports.corrupt_*")) == []


# ---------------------------------------------------------------------------
# 4. ReportGenerator NFD normalization & whitespace-only fallbacks
# ---------------------------------------------------------------------------
def test_report_generator_normalizes_nfd_and_skips_whitespace_strings(local_tracker) -> None:
    _aw, _dt, rg_mod, _sb, _sm, _st = local_tracker
    rg = rg_mod.ReportGenerator()

    class _RegionEnum(enum.Enum):
        SEOUL = "kr-11"

    nfd_seoul = unicodedata.normalize("NFD", "서울특별시")
    nfd_maker = unicodedata.normalize("NFD", "현대자동차")
    nfd_model = unicodedata.normalize("NFD", "아이오닉 5")

    payload = {
        "nationwide_summary": {
            "total_announced_units": 100,
            "total_applied_units": 96,
            "nationwide_depletion_rate": 96.0,
            "category_totals": {
                "passenger": {
                    "announced_units": 100,
                    "applied_units": 96,
                    "depletion_rate": 96.0,
                    "remaining_units": 4,
                    "status": "   ",
                },
                "commercial": {"status": _RegionEnum.SEOUL},
            },
        },
        "regions": [
            {
                "name_ko": "   ",
                "name": nfd_seoul,
                "overall_depletion_rate": 96.0,
                "overall_status": "CRITICAL",
                "categories": {"passenger": {"remaining_units": 4}},
            },
            {
                "name_ko": "   ",
                "name": "  ",
                "region_id": "",
                "overall_depletion_rate": 98.0,
                "overall_status": "CRITICAL",
                "categories": {"passenger": {"remaining_units": 2}},
            },
        ],
        "popular_models_matrix": [
            {
                "manufacturer": "   ",
                "brand": nfd_maker,
                "name_ko": "\t\n",
                "model_name": nfd_model,
                "base_price_krw": 50_000_000,
                "national_subsidy_krw": 6_000_000,
                "regional_subsidy_samples": {"KR-11": {"local_subsidy_krw": 1_500_000}},
            },
            {
                "manufacturer": "   ",
                "name_ko": "   ",
                "base_price_krw": 40_000_000,
                "national_subsidy_krw": 5_000_000,
            },
        ],
    }

    briefing = rg.generate_subsidy_briefing(payload, include_models=True)
    assert unicodedata.normalize("NFC", "서울특별시") in briefing
    assert nfd_seoul not in briefing
    assert "지자체 (98.0%" in briefing
    assert "[N/A]" in briefing
    assert "[kr-11]" in briefing

    vehicle_table = rg.generate_vehicle_subsidy_briefing(payload, target_region=_RegionEnum.SEOUL)
    assert "기준: 서울특별시" in vehicle_table
    assert unicodedata.normalize("NFC", "현대자동차") in vehicle_table
    assert unicodedata.normalize("NFC", "아이오닉 5") in vehicle_table
    assert nfd_maker not in vehicle_table
    assert nfd_model not in vehicle_table
    assert "| 미지정 | 미지정 차종 |" in vehicle_table


# ---------------------------------------------------------------------------
# 5. SubsidyTracker cache validation, policy_year, TTL, and timestamp preservation
# ---------------------------------------------------------------------------
def test_subsidy_tracker_cache_validation_policy_year_ttl_and_timestamp(
    tmp_path: Path, local_tracker
) -> None:
    _aw, _dt, _rg, sb, _sm, st = local_tracker

    # 5a. Valid-JSON cache lacking 17 regions must NOT return 0-region payload even with validate_cache=False
    empty_cache = tmp_path / "empty_regions.json"
    empty_cache.write_text('{"hello": "world"}', encoding="utf-8")
    tracker_default = st.SubsidyTracker(cache_fallback_path=empty_cache, validate_cache=False)
    payload, is_fb = tracker_default.execute_tracking_cycle(mock_network_failure=True)
    assert is_fb is True
    assert len(payload.regions) == 17
    assert payload.nationwide_summary.total_announced_units > 0

    # 5b. Cached 17-region payload preserves original generated_at instead of overwriting with now()
    orig_ts = "2026-11-20T01:23:45+00:00"
    valid_cache = tmp_path / "valid_cache.json"
    base_dict = sb.build_initial_baseline().to_dict()
    base_dict["metadata"]["generated_at"] = orig_ts
    base_dict["metadata"]["policy_year"] = 2026
    valid_cache.write_text(json.dumps(base_dict), encoding="utf-8")

    tracker_valid = st.SubsidyTracker(cache_fallback_path=valid_cache, validate_cache=True)
    cached_payload, is_fb_cached = tracker_valid.execute_tracking_cycle(mock_network_failure=True)
    assert is_fb_cached is True
    assert cached_payload.metadata.generated_at == orig_ts

    # 5c. Prior-year cache (policy_year != 2026) is rejected when validate=True and in execute_tracking_cycle
    old_year_cache = tmp_path / "old_year.json"
    old_year_dict = sb.build_initial_baseline().to_dict()
    old_year_dict["metadata"]["policy_year"] = 2025
    old_year_cache.write_text(json.dumps(old_year_dict), encoding="utf-8")
    assert tracker_valid.load_cached_payload(old_year_cache, validate=True) is None

    tracker_old_year = st.SubsidyTracker(cache_fallback_path=old_year_cache, validate_cache=False)
    fallback_payload, _ = tracker_old_year.execute_tracking_cycle(mock_network_failure=True)
    assert fallback_payload.metadata.policy_year == 2026

    # 5d. Optional TTL check rejects stale generated_at and accepts fresh generated_at
    stale_cache = tmp_path / "stale_cache.json"
    stale_dict = sb.build_initial_baseline().to_dict()
    stale_dict["metadata"]["generated_at"] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    stale_cache.write_text(json.dumps(stale_dict), encoding="utf-8")
    assert tracker_valid.load_cached_payload(stale_cache, validate=True, max_age_seconds=60.0) is None

    fresh_cache = tmp_path / "fresh_cache.json"
    fresh_dict = sb.build_initial_baseline().to_dict()
    fresh_dict["metadata"]["generated_at"] = datetime.now(timezone.utc).isoformat()
    fresh_cache.write_text(json.dumps(fresh_dict), encoding="utf-8")
    assert tracker_valid.load_cached_payload(fresh_cache, validate=True, max_age_seconds=60.0) is not None


# ---------------------------------------------------------------------------
# 6. _validate_regions_schema enforces distinct identifiers and finite metrics
# ---------------------------------------------------------------------------
def test_validate_regions_schema_rejects_duplicates_missing_ids_and_non_numeric_metrics(
    local_tracker,
) -> None:
    _aw, _dt, _rg, sb, _sm, st = local_tracker
    valid_regions = _build_17_region_dict_list(sb)

    # Duplicate region ID repeated 17 times must fail
    dup_regions = [dict(valid_regions[0]) for _ in range(17)]
    with pytest.raises(ValueError, match="distinct"):
        st.SubsidyTracker._validate_regions_schema(dup_regions)

    # 17 dicts lacking any identifier must fail
    no_id_regions = [{"categories": {}} for _ in range(17)]
    with pytest.raises(ValueError, match="identifier"):
        st.SubsidyTracker._validate_regions_schema(no_id_regions)

    # Non-finite / garbage metric values inside category dict must fail
    bad_metric_regions = _build_17_region_dict_list(sb)
    bad_metric_regions[0]["categories"]["passenger"]["announced_units"] = "N/A"
    with pytest.raises(ValueError, match="announced_units"):
        st.SubsidyTracker._validate_regions_schema(bad_metric_regions)

    bad_bool_regions = _build_17_region_dict_list(sb)
    bad_bool_regions[0]["categories"]["passenger"]["applied_units"] = True
    with pytest.raises(ValueError, match="applied_units"):
        st.SubsidyTracker._validate_regions_schema(bad_bool_regions)


# ---------------------------------------------------------------------------
# 7. predict_exhaustion_days handles extreme integers and Decimal exponents
# ---------------------------------------------------------------------------
def test_predict_exhaustion_days_extreme_scale_inputs(local_tracker) -> None:
    _aw, _dt, _rg, _sb, _sm, st = local_tracker
    assert st.predict_exhaustion_days(10**309, 10**308) == 10
    assert st.predict_exhaustion_days(Decimal("1e400"), Decimal("1e399")) == 10
    assert st.predict_exhaustion_days(Decimal("1e-400"), Decimal("1e-401")) == 10
    assert st.predict_exhaustion_days(Decimal("1e-2000"), Decimal("1e2000")) == 1
    assert st.predict_exhaustion_days("NaN", 10) is None
    assert st.predict_exhaustion_days(10, "inf") is None
    assert st.predict_exhaustion_days(0, 10) == 0


# ---------------------------------------------------------------------------
# 8. NationwideSummary exact KRW budget precision
# ---------------------------------------------------------------------------
def test_nationwide_summary_preserves_exact_krw_precision(local_tracker) -> None:
    _aw, _dt, _rg, sb, sm, st = local_tracker
    baseline = sb.build_initial_baseline()

    expected_total_krw = 0
    expected_disbursed_krw = 0
    for r in baseline.regions:
        for c in r.categories.values():
            expected_total_krw += c.total_budget_krw
            expected_disbursed_krw += max(0, c.total_budget_krw - min(c.total_budget_krw, c.remaining_budget_krw))

    assert baseline.nationwide_summary.total_budget_krw == expected_total_krw
    assert baseline.nationwide_summary.disbursed_budget_krw == expected_disbursed_krw

    # Round-trip through to_dict / from_dict must preserve exact integers
    roundtrip = sm.NationwideSummary.from_dict(baseline.nationwide_summary.to_dict())
    assert roundtrip.total_budget_krw == expected_total_krw
    assert roundtrip.disbursed_budget_krw == expected_disbursed_krw

    # compute_nationwide_summary must also preserve exact integers
    computed = st.SubsidyTracker().compute_nationwide_summary(baseline.regions)
    assert computed.total_budget_krw == expected_total_krw
    assert computed.disbursed_budget_krw == expected_disbursed_krw


# ---------------------------------------------------------------------------
# 9. from_dict recalculates derived fields when inputs are non-numeric/non-finite
# ---------------------------------------------------------------------------
def test_models_from_dict_recalculates_non_numeric_derived_fields(local_tracker) -> None:
    _aw, _dt, _rg, _sb, sm, _st = local_tracker

    cat = sm.CategoryMetrics.from_dict(
        {
            "announced_units": 100,
            "applied_units": 90,
            "delivered_units": 50,
            "remaining_units": "N/A",
            "depletion_rate": "NaN",
            "delivery_rate": "inf",
        }
    )
    assert cat.remaining_units == 10
    assert cat.depletion_rate == 90.0
    assert cat.delivery_rate == 50.0
    assert cat.status == "WARNING"

    muni = sm.MunicipalityMetrics.from_dict(
        {
            "announced_units": 100,
            "applied_units": 96,
            "remaining_units": "N/A",
            "depletion_rate": "NaN",
        }
    )
    assert muni.remaining_units == 4
    assert muni.depletion_rate == 96.0
    assert muni.status == "CRITICAL"

    ns = sm.NationwideSummary.from_dict(
        {
            "total_announced_units": 200,
            "total_applied_units": 100,
            "total_remaining_units": "N/A",
            "nationwide_depletion_rate": "NaN",
        }
    )
    assert ns.total_remaining_units == 100
    assert ns.nationwide_depletion_rate == 50.0


# ---------------------------------------------------------------------------
# 10. predict_region_exhaustion handles missing category and raw dict without remaining_units
# ---------------------------------------------------------------------------
def test_predict_region_exhaustion_missing_category_and_raw_dict(local_tracker) -> None:
    _aw, _dt, _rg, _sb, _sm, st = local_tracker
    tracker = st.SubsidyTracker()

    missing_cat_res = tracker.predict_region_exhaustion({"categories": {}}, category_name="passenger")
    assert missing_cat_res["days_to_exhaustion"] is None
    assert missing_cat_res["status"] == "DEPLETED"

    raw_dict_res = tracker.predict_region_exhaustion(
        {"categories": {"passenger": {"announced_units": 100, "applied_units": 60}}},
        category_name="passenger",
        reference_days=30.0,
    )
    assert raw_dict_res["remaining_units"] == 40
    assert raw_dict_res["daily_velocity"] == 2.0
    assert raw_dict_res["days_to_exhaustion"] == 20
    assert raw_dict_res["status"] == "CAUTION"
