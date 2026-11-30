"""Targeted regression tests for py-tracker-core 2026-12-01 audit fixes."""

from __future__ import annotations

from contextlib import contextmanager
import enum
import importlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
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
        yield aw, dt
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


def test_query_defects_keyword_unwraps_enum_fields(local_tracker) -> None:
    """Keyword matching unwraps Enum field values consistently with category/brand/model."""
    _aw, dt_mod = local_tracker

    class _TopicEnum(enum.Enum):
        ICCU_FAILURE = "충전모듈결함"

    records = [
        SimpleNamespace(
            id="enum-1",
            defect_category="ICCU",
            title=_TopicEnum.ICCU_FAILURE,
            defect_topic="",
            summary="",
            verbatim_quote="",
            raw_quote="",
        )
    ]
    dt = dt_mod.DefectTracker()
    res = dt.query_defects(keyword="충전모듈결함", reports=records)
    assert [r["id"] for r in res] == ["enum-1"]


def test_get_statistics_accumulates_duplicate_normalized_top_defect_categories(
    tmp_path: Path, local_tracker
) -> None:
    """top_defect_categories accumulates counts when NFD/NFC or blank categories collide."""
    _aw, dt_mod = local_tracker
    nfd_cat = unicodedata.normalize("NFD", "배터리")
    nfc_cat = unicodedata.normalize("NFC", "배터리")
    report_file = tmp_path / "top_cats.json"
    report_file.write_text(
        json.dumps(
            {
                "reports": [{"id": "r1", "defect_category": nfc_cat}],
                "statistics": {"total_filtered_defects": 8},
                "top_defect_categories": [
                    {"category": nfd_cat, "count": 2},
                    {"category": nfc_cat, "count": 3},
                    {"category": "   ", "count": 1},
                    {"category": "", "count": 2},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    dt = dt_mod.DefectTracker(root_data_dir=tmp_path, web_data_dir=tmp_path)
    stats = dt.get_statistics(file_path=report_file)
    assert stats["category_distribution"] == {nfc_cat: 5, "UNKNOWN": 3}


def test_get_statistics_cache_swap_fallback_preserves_nonstrict_file_read(
    tmp_path: Path, local_tracker
) -> None:
    """get_statistics(file_path=...) falls back to non-strict read if cache is swapped mid-call."""
    _aw, dt_mod = local_tracker
    report_file = tmp_path / "nonstrict.json"
    report_file.write_text(
        '{"reports": [{"id": "1", "defect_category": "BATTERY", "negativity_score": NaN}], '
        '"statistics": {"total_filtered_defects": 1, "avg_negativity_score": NaN}}',
        encoding="utf-8",
    )
    dt = dt_mod.DefectTracker(root_data_dir=tmp_path, web_data_dir=tmp_path)

    orig_ensure = dt._ensure_reports_loaded

    def swapping_ensure(*args, **kwargs):
        res = orig_ensure(*args, **kwargs)
        dt.invalidate_cache()
        return res

    with mock.patch.object(dt, "_ensure_reports_loaded", side_effect=swapping_ensure):
        stats = dt.get_statistics(file_path=report_file)

    assert stats["total_filtered_defects"] == 1
    assert stats["avg_negativity_score"] == 0.0
    assert report_file.exists()


def test_file_lock_handles_bare_blocking_io_error_without_errno(
    tmp_path: Path, local_tracker
) -> None:
    """FileLock treats BlockingIOError(errno=None) as lock contention rather than crashing."""
    aw, _dt = local_tracker
    lock_path = tmp_path / "bare_blocking.lock"
    calls = {"n": 0}
    real_flock = aw.fcntl.flock

    def flaky_flock(fd, op):
        calls["n"] += 1
        if calls["n"] == 1:
            raise BlockingIOError("temporarily locked")
        return real_flock(fd, op)

    with mock.patch("tracker.atomic_writer.fcntl.flock", side_effect=flaky_flock):
        lock = aw.FileLock(lock_path, timeout=0.5, poll_interval=0.01)
        with lock:
            assert lock.acquired
    assert calls["n"] >= 2


def test_quarantine_corrupted_file_avoids_overwriting_dangling_symlink(
    tmp_path: Path, local_tracker
) -> None:
    """quarantine_corrupted_file skips colliding dangling symlinks at the quarantine target."""
    aw, _dt = local_tracker
    corrupt_file = tmp_path / "payload.json"
    corrupt_file.write_text("{bad json", encoding="utf-8")

    expected_dest = tmp_path / "payload.corrupt_fixed.json"
    dangling_target = tmp_path / "nonexistent_target.json"
    try:
        expected_dest.symlink_to(dangling_target)
    except OSError:
        pytest.skip("Symlinks not supported in this environment")

    quarantined = aw.quarantine_corrupted_file(corrupt_file, suffix=".corrupt_fixed.json")
    assert quarantined is not None
    assert quarantined != expected_dest
    assert expected_dest.is_symlink()
    assert not dangling_target.exists()
    assert quarantined.read_text(encoding="utf-8") == "{bad json"
