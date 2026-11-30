"""Regression tests for py-tracker-subsidy 2026-12-01 audit fixes."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import enum
import importlib
import json
from pathlib import Path
import socket
import sys
import time
import unicodedata
from unittest import mock

import pytest

_LOCAL_ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def _local_tracker_modules():
    """Ensure tracker.* imports resolve to ev-stealth-web/tracker."""
    import tracker.subsidy_tracker as current_st

    local_tracker_dir = (_LOCAL_ROOT / "tracker").resolve()
    current_file = Path(current_st.__file__).resolve()
    if current_file.parent == local_tracker_dir:
        yield (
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
        sb = importlib.import_module("tracker.subsidy_baseline")
        sm = importlib.import_module("tracker.subsidy_models")
        st = importlib.import_module("tracker.subsidy_tracker")
        yield sb, sm, st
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


def test_huge_decimal_exponents_do_not_hang_int_coercion_or_exhaustion(local_tracker) -> None:
    sb, sm, st = local_tracker
    huge_dec = Decimal("1e10000000")

    t0 = time.monotonic()
    assert sm._safe_int(huge_dec, default=-1) == -1
    assert sb._safe_int_val(huge_dec, default=-1) == -1
    assert sb._coerce_non_negative_int(huge_dec) == 0
    assert st._to_non_neg_int(huge_dec) is None
    assert st._safe_int_metric(huge_dec, default=-1) == -1
    assert st.predict_exhaustion_days(Decimal("1e500000"), Decimal("1e-400000")) is None
    assert (time.monotonic() - t0) < 0.5


def test_ssrf_rejects_authority_whitespace_and_scoped_sockaddr(local_tracker) -> None:
    _sb, _sm, st = local_tracker

    ok_ws, reason_ws = st._validate_endpoint_url("https://example.com :443/api")
    assert not ok_ws
    assert "whitespace" in reason_ws.lower()

    scoped_no_pct = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:4860:4860::8888", 0, 0, 3))]
    with mock.patch("socket.getaddrinfo", return_value=scoped_no_pct):
        ok_scope, reason_scope = st._validate_endpoint_url("https://example.com/api")
        assert not ok_scope
        assert "scoped" in reason_scope.lower()


def test_load_cached_payload_ttl_safety_and_non_quarantine_on_stale(tmp_path: Path, local_tracker) -> None:
    sb, _sm, st = local_tracker
    cache_file = tmp_path / "cache.json"
    data = sb.build_initial_baseline().to_dict()
    stale_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%Sz")
    data["metadata"]["generated_at"] = stale_ts
    cache_file.write_text(json.dumps(data), encoding="utf-8")

    # Malformed max_age_seconds must not quarantine a valid cache file
    tracker_q = st.SubsidyTracker(cache_fallback_path=cache_file, validate_cache=True, quarantine_corrupted=True)
    loaded = tracker_q.load_cached_payload(cache_file, validate=True, max_age_seconds="not-a-number")  # type: ignore[arg-type]
    assert loaded is not None
    assert cache_file.exists()

    # Stale cache returns None without quarantining the file, even when validate_cache=False
    tracker_ttl = st.SubsidyTracker(
        cache_fallback_path=cache_file,
        validate_cache=False,
        quarantine_corrupted=True,
        cache_max_age_seconds=60.0,
    )
    assert tracker_ttl.load_cached_payload(cache_file, validate=False) is None
    assert cache_file.exists()

    payload, is_fb = tracker_ttl.execute_tracking_cycle(mock_network_failure=True)
    assert is_fb is True
    assert payload.metadata.generated_at != stale_ts


def test_nfd_korean_and_enum_lookups_in_models_and_region_classifier(local_tracker) -> None:
    sb, _sm, st = local_tracker
    payload = sb.build_initial_baseline()

    class _RegionEnum(enum.Enum):
        SEOUL = "KR-11"
        GYEONGBUK = unicodedata.normalize("NFD", "경상북도")

    nfd_seoul = unicodedata.normalize("NFD", "서울특별시")
    nfd_gangnam = unicodedata.normalize("NFD", "강남구")
    nfd_ioniq5 = unicodedata.normalize("NFD", "아이오닉 5")
    nfd_seoul_short = unicodedata.normalize("NFD", "서울")

    assert st.classify_region_group(nfd_seoul) == st.REGIONAL_GROUP_METROPOLITAN
    assert st.classify_region_group({"name_ko": unicodedata.normalize("NFD", "경기도")}) == st.REGIONAL_GROUP_PROVINCES
    assert st.classify_region_group(_RegionEnum.SEOUL) == st.REGIONAL_GROUP_METROPOLITAN
    assert st.classify_region_group(_RegionEnum.GYEONGBUK) == st.REGIONAL_GROUP_PROVINCES

    reg = payload.get_region(nfd_seoul)
    assert reg is not None
    assert reg.region_id == "KR-11"
    assert payload.get_region(_RegionEnum.GYEONGBUK) is not None
    assert reg.get_municipality(nfd_gangnam) is not None

    model = payload.get_model(nfd_ioniq5)
    assert model is not None
    assert model.get_regional_subsidy(nfd_seoul_short) > 0
    assert model.get_regional_subsidy(_RegionEnum.SEOUL) > 0
