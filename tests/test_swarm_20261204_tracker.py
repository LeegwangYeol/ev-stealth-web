"""Regression test suite for 2026-12-04 tracker-subsidy audit fixes."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tracker import subsidy_baseline, subsidy_models, subsidy_tracker


def test_execute_tracking_cycle_rejects_corrupted_metrics_and_policy_year_before_coercion(
    tmp_path: Path,
) -> None:
    baseline_dict = subsidy_baseline.build_initial_baseline().to_dict()

    for bad_metric in ("NaN", "Inf", "corrupt", True):
        bad_dict = json.loads(json.dumps(baseline_dict))
        bad_dict["regions"][0]["categories"]["passenger"]["announced_units"] = bad_metric
        cache_path = tmp_path / f"bad_metric_{str(bad_metric)}.json"
        cache_path.write_text(json.dumps(bad_dict), encoding="utf-8")

        tracker = subsidy_tracker.SubsidyTracker(
            cache_fallback_path=cache_path,
            validate_cache=False,
            quarantine_corrupted=True,
        )
        payload, is_fallback = tracker.execute_tracking_cycle(mock_network_failure=True)
        assert is_fallback is True
        assert not cache_path.exists(), f"Corrupted metric {bad_metric!r} cache should be quarantined"
        assert payload.regions[0].categories["passenger"].announced_units > 0
        assert payload.nationwide_summary.total_announced_units == 148510

    for bad_year in ("NaN", "corrupt", None, True, 2026.5, 2025):
        bad_year_dict = json.loads(json.dumps(baseline_dict))
        bad_year_dict["metadata"]["policy_year"] = bad_year
        cache_path = tmp_path / f"bad_year_{str(bad_year)}.json"
        cache_path.write_text(json.dumps(bad_year_dict), encoding="utf-8")

        tracker = subsidy_tracker.SubsidyTracker(
            cache_fallback_path=cache_path,
            validate_cache=False,
            quarantine_corrupted=True,
        )
        payload, is_fallback = tracker.execute_tracking_cycle(mock_network_failure=True)
        assert is_fallback is True
        assert not cache_path.exists(), f"Invalid policy_year {bad_year!r} cache should be quarantined"
        assert payload.metadata.policy_year == 2026

    # Valid cache continues to load cleanly when validate_cache=False
    valid_dict = json.loads(json.dumps(baseline_dict))
    valid_dict["metadata"]["generated_at"] = "2026-12-04T00:00:00+00:00"
    valid_cache = tmp_path / "valid_cache.json"
    valid_cache.write_text(json.dumps(valid_dict), encoding="utf-8")
    tracker_ok = subsidy_tracker.SubsidyTracker(
        cache_fallback_path=valid_cache,
        validate_cache=False,
        quarantine_corrupted=True,
    )
    loaded_payload, is_fb_ok = tracker_ok.execute_tracking_cycle(mock_network_failure=True)
    assert is_fb_ok is True
    assert valid_cache.exists()
    assert loaded_payload.metadata.generated_at == "2026-12-04T00:00:00+00:00"


def test_get_region_rejects_short_or_generic_queries_and_resolves_abbreviated_do_aliases() -> None:
    payload = subsidy_baseline.build_initial_baseline()

    for bad_query in (
        "a",
        "s",
        "시",
        "도",
        "남",
        "북",
        "광역시",
        "특별시",
        "특별자치시",
        "특별자치도",
        "자치시",
        "자치도",
        "북도",
        "남도",
        "city",
        "province",
    ):
        assert payload.get_region(bad_query) is None, f"Unexpected match for generic/short query {bad_query!r}"

    expected_aliases = {
        "충북도": "KR-43",
        "충남도": "KR-44",
        "전북도": "KR-45",
        "전남도": "KR-46",
        "경북도": "KR-47",
        "경남도": "KR-48",
    }
    for alias, expected_id in expected_aliases.items():
        region = payload.get_region(alias)
        assert region is not None, f"Expected match for {alias!r}"
        assert region.region_id == expected_id

    assert payload.get_region("Seoul City").region_id == "KR-11"
    assert payload.get_region("gyeonggi-do").region_id == "KR-41"


def test_get_municipality_matches_sejong_headquarters_without_partial_false_positives() -> None:
    payload = subsidy_baseline.build_initial_baseline()
    sejong = payload.get_region("KR-36")
    assert sejong is not None

    muni = sejong.get_municipality("세종")
    assert muni is not None
    assert muni.name_ko == "세종시 본청"
    assert sejong.get_municipality("세종시").name_ko == "세종시 본청"
    assert sejong.get_municipality("본청").name_ko == "세종시 본청"

    busan = payload.get_region("KR-26")
    assert busan is not None
    assert busan.get_municipality("부산진구") is not None
    assert busan.get_municipality("진구") is None


def test_popular_model_get_regional_subsidy_symmetric_romanized_province_aliases() -> None:
    entry_full_keys = subsidy_models.PopularModelEntry(
        model_id="test_ev",
        name_ko="테스트 EV",
        manufacturer="Test",
        battery_type="NCM",
        battery_capacity_kwh=77.4,
        rated_range_km=450,
        base_price_krw=50_000_000,
        price_subsidy_ratio=1.0,
        national_subsidy_krw=6_500_000,
        regional_subsidy_samples={
            "chungcheongbuk": {"local_subsidy_krw": 6_000_000},
            "jeollabuk-do": {"local_subsidy_krw": 6_500_000},
            "Gyeongsangnam-do": {"local_subsidy_krw": 5_500_000},
        },
    )
    for q in ("KR-43", "충북", "충북도", "충청북도", "chungbuk", "chungcheongbuk"):
        assert entry_full_keys.get_regional_subsidy(q) == 6_000_000
    for q in ("KR-45", "전북", "전북도", "전북특별자치도", "jeonbuk", "jeollabuk-do"):
        assert entry_full_keys.get_regional_subsidy(q) == 6_500_000
    for q in ("KR-48", "경남", "경남도", "경상남도", "gyeongnam", "gyeongsangnam"):
        assert entry_full_keys.get_regional_subsidy(q) == 5_500_000

    entry_short_keys = subsidy_models.PopularModelEntry(
        model_id="test_ev_2",
        name_ko="테스트 EV 2",
        manufacturer="Test",
        battery_type="NCM",
        battery_capacity_kwh=77.4,
        rated_range_km=450,
        base_price_krw=50_000_000,
        price_subsidy_ratio=1.0,
        national_subsidy_krw=6_500_000,
        regional_subsidy_samples={
            "KR-43": {"local_subsidy_krw": 6_000_000},
            "충남": {"local_subsidy_krw": 6_200_000},
            "jeonbuk": {"local_subsidy_krw": 6_500_000},
        },
    )
    assert entry_short_keys.get_regional_subsidy("chungcheongbuk") == 6_000_000
    assert entry_short_keys.get_regional_subsidy("chungcheongnam-do") == 6_200_000
    assert entry_short_keys.get_regional_subsidy("jeollabuk-do") == 6_500_000


def test_billion_krw_decimal_round_half_even_consistency() -> None:
    tie_cases = [
        (1_050_000_000, 1.0),
        (2_550_000_000, 2.6),
        (123_450_000_000, 123.4),
    ]
    tracker = subsidy_tracker.SubsidyTracker()

    for total_krw, expected_billion in tie_cases:
        disbursed_krw = total_krw
        summary_from_dict = subsidy_models.NationwideSummary.from_dict(
            {
                "total_budget_krw": total_krw,
                "disbursed_budget_krw": disbursed_krw,
            }
        )
        assert summary_from_dict.total_budget_billion_krw == expected_billion
        assert summary_from_dict.disbursed_budget_billion_krw == expected_billion

        # Construct a minimal region with remaining_budget_krw=0 so disbursed == total
        region = subsidy_models.RegionRecord(
            region_id="KR-11",
            iso_code="KR-11",
            name_ko="서울특별시",
            name_en="Seoul",
            categories={
                "passenger": subsidy_models.CategoryMetrics(
                    announced_units=100,
                    applied_units=100,
                    delivered_units=100,
                    remaining_units=0,
                    depletion_rate=100.0,
                    delivery_rate=100.0,
                    status="DEPLETED",
                    max_local_subsidy_krw=1_500_000,
                    max_total_subsidy_krw=8_000_000,
                    total_budget_krw=total_krw,
                    remaining_budget_krw=0,
                )
            },
        )
        computed_summary = tracker.compute_nationwide_summary([region])
        assert computed_summary.total_budget_billion_krw == expected_billion
        assert computed_summary.disbursed_budget_billion_krw == expected_billion

        baseline_payload = subsidy_baseline.build_initial_baseline([region])
        assert baseline_payload.nationwide_summary.total_budget_billion_krw == expected_billion
        assert baseline_payload.nationwide_summary.disbursed_budget_billion_krw == expected_billion

    # Overflow guard on astronomically huge KRW ints
    assert subsidy_models._krw_to_billion_rounded(10**400) == 0.0
    assert subsidy_models._krw_to_billion_rounded(-1_000_000_000) == 0.0
