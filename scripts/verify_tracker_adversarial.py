#!/usr/bin/env python3
"""Adversarial Verification Harness for EV Subsidy Pipeline and Tracker Mechanics.

Exercises:
1. Statutory MSRP boundary conditions and bracket ratio transitions.
2. Budget arithmetic, quota clamping, and negative-value prevention.
3. Division-by-zero resilience across all mathematical helper functions.
4. Cache corruption resilience across structural anomalies and malformed files.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Tuple

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tracker.subsidy_tracker import (
    calculate_depletion_rate,
    calculate_remaining_units,
    calculate_price_cap_ratio,
    calculate_net_subsidy,
    SubsidyTracker,
)
from tracker.subsidy_models import (
    AlertSeverity,
    CategoryMetrics,
    RegionRecord,
    SubsidyPayload,
)


def verify_msrp_boundaries() -> List[Dict[str, Any]]:
    """Test statutory MSRP boundary conditions against calculate_price_cap_ratio."""
    # Statutory 2026 Korean Ministry of Environment rules:
    # <= 0 -> 0% (0.0)
    # 1 .. 55,000,000 KRW -> 100% (1.0)
    # > 55,000,000 and <= 85,000,000 KRW -> 50% (0.5)
    # > 85,000,000 KRW -> 0% (0.0)
    # Non-finite, booleans, None, and non-numeric strings -> 0% (0.0)
    cases: List[Tuple[Any, float, str]] = [
        (0, 0.0, "0 KRW (Zero MSRP -> 0.0)"),
        (-1, 0.0, "-1 KRW (Negative MSRP -> 0.0)"),
        (-50_000_000, 0.0, "-50M KRW (Large negative MSRP -> 0.0)"),
        (54_999_999, 1.0, "54.999M KRW (1 KRW below 55M)"),
        (55_000_000, 1.0, "55.000M KRW (Exact statutory 100% ceiling)"),
        (55_000_001, 0.5, "55.000M + 1 KRW (Enters 50% tier)"),
        (85_000_000, 0.5, "85.000M KRW (Exact statutory 50% ceiling)"),
        (85_000_001, 0.0, "85.000M + 1 KRW (Enters 0% luxury tier)"),
        (float("nan"), 0.0, "NaN MSRP -> 0.0"),
        (float("inf"), 0.0, "+Inf MSRP -> 0.0"),
        (float("-inf"), 0.0, "-Inf MSRP -> 0.0"),
        (True, 0.0, "Boolean True -> 0.0"),
        (False, 0.0, "Boolean False -> 0.0"),
        (None, 0.0, "None MSRP -> 0.0"),
        ("", 0.0, "Empty string MSRP -> 0.0"),
        ("not-a-number", 0.0, "Non-numeric string MSRP -> 0.0"),
        ("NaN", 0.0, "String 'NaN' MSRP -> 0.0"),
        ("Infinity", 0.0, "String 'Infinity' MSRP -> 0.0"),
        ("55,000,000", 1.0, "Comma-formatted 55M string -> 1.0"),
        ("55,000,001", 0.5, "Comma-formatted 55M+1 string -> 0.5"),
        ("85,000,001", 0.0, "Comma-formatted 85M+1 string -> 0.0"),
    ]
    results = []
    for msrp, statutory_expected, desc in cases:
        actual = calculate_price_cap_ratio(msrp)
        passed = (actual == statutory_expected)
        results.append({
            "msrp": msrp,
            "desc": desc,
            "statutory_expected": statutory_expected,
            "actual": actual,
            "pass": passed,
        })
    return results


def verify_budget_arithmetic() -> List[Dict[str, Any]]:
    """Test budget arithmetic, over-subscription clamping, and div0 safety."""
    results = []

    # 1. Depletion rate with 0 announced
    r1 = calculate_depletion_rate(0, 0)
    results.append({"name": "depletion_rate_0_0", "expected": 0.0, "actual": r1, "pass": r1 == 0.0})

    r2 = calculate_depletion_rate(50, 0)
    results.append({"name": "depletion_rate_50_0", "expected": 0.0, "actual": r2, "pass": r2 == 0.0})

    # 2. Over-depletion rate
    r3 = calculate_depletion_rate(150, 100)
    results.append({"name": "depletion_rate_150_100", "expected": 150.0, "actual": r3, "pass": r3 == 150.0})

    # 3. Remaining units clamping when applied > announced
    r4 = calculate_remaining_units(150, 100)
    results.append({"name": "remaining_units_clamped_150_100", "expected": 0, "actual": r4, "pass": r4 == 0})

    r5 = calculate_remaining_units(100, 100)
    results.append({"name": "remaining_units_exact_100_100", "expected": 0, "actual": r5, "pass": r5 == 0})

    r6 = calculate_remaining_units(50, 100)
    results.append({"name": "remaining_units_partial_50_100", "expected": 50, "actual": r6, "pass": r6 == 50})

    # 4. Net subsidy div0 safety (Tier 1 <= 55M)
    s_div0 = calculate_net_subsidy(model_national=6_500_000, max_national=0, max_local=1_500_000, msrp=50_000_000)
    results.append({
        "name": "net_subsidy_max_national_0",
        "expected_local": 0,
        "actual_local": s_div0["local_subsidy_krw"],
        "pass": s_div0["local_subsidy_krw"] == 0 and s_div0["total_subsidy_krw"] == 6_500_000,
    })

    # 5. Negative MSRP clamp
    s_neg = calculate_net_subsidy(model_national=6_500_000, max_national=6_500_000, max_local=1_500_000, msrp=-1_000_000)
    results.append({
        "name": "net_subsidy_negative_msrp",
        "expected_net": 0,
        "actual_net": s_neg["net_price_krw"],
        "pass": s_neg["net_price_krw"] == 0 and s_neg["total_subsidy_krw"] == 0,
    })

    # 5b. Tier 2 (50% MSRP tier: >55M and <=85M)
    s_tier2 = calculate_net_subsidy(model_national=6_000_000, max_national=6_000_000, max_local=2_000_000, msrp=60_000_000)
    results.append({
        "name": "net_subsidy_tier2_50pct",
        "pass": (
            s_tier2["price_cap_ratio"] == 0.5
            and s_tier2["national_subsidy_krw"] == 3_000_000
            and s_tier2["local_subsidy_krw"] == 1_000_000
            and s_tier2["total_subsidy_krw"] == 4_000_000
            and s_tier2["net_price_krw"] == 56_000_000
        ),
    })

    # 5c. Tier 3 (0% MSRP tier: >85M)
    s_tier3 = calculate_net_subsidy(model_national=6_000_000, max_national=6_000_000, max_local=2_000_000, msrp=90_000_000)
    results.append({
        "name": "net_subsidy_tier3_0pct",
        "pass": (
            s_tier3["price_cap_ratio"] == 0.0
            and s_tier3["national_subsidy_krw"] == 0
            and s_tier3["local_subsidy_krw"] == 0
            and s_tier3["total_subsidy_krw"] == 0
            and s_tier3["net_price_krw"] == 90_000_000
        ),
    })

    # 5d. Negative subsidy caps clamped cleanly
    s_neg_caps = calculate_net_subsidy(
        model_national=-500_000,
        max_national=-100_000,
        max_local=-200_000,
        msrp=50_000_000,
    )
    results.append({
        "name": "net_subsidy_negative_caps",
        "pass": (
            s_neg_caps["national_subsidy_krw"] == 0
            and s_neg_caps["local_subsidy_krw"] == 0
            and s_neg_caps["total_subsidy_krw"] == 0
            and s_neg_caps["net_price_krw"] == 50_000_000
        ),
    })

    # 5e. NaN and Inf inputs to budget/subsidy arithmetic
    s_non_finite = calculate_net_subsidy(
        model_national=float("inf"),
        max_national=float("nan"),
        max_local=1_000_000,
        msrp=float("nan"),
    )
    r_nan_dep = calculate_depletion_rate(float("nan"), 100)
    r_inf_rem = calculate_remaining_units(float("inf"), 100)
    r_nan_rem = calculate_remaining_units(50, float("nan"))
    results.append({
        "name": "budget_arithmetic_nan_inf_safety",
        "pass": (
            s_non_finite["total_subsidy_krw"] == 0
            and s_non_finite["net_price_krw"] == 0
            and math.isfinite(r_nan_dep)
            and r_nan_dep == 0.0
            and r_inf_rem == 0
            and r_nan_rem == 0
        ),
    })

    # 6. Category metrics with 0 quota
    tracker = SubsidyTracker()
    cat_0 = tracker.calculate_category_metrics(announced=0, applied=0, delivered=0, max_local_subsidy=0)
    results.append({
        "name": "category_metrics_zero_quota",
        "pass": (
            cat_0.depletion_rate == 0.0
            and cat_0.remaining_units == 0
            and cat_0.remaining_budget_krw == 0
        ),
    })

    # 7. Category metrics over-subscribed
    cat_over = tracker.calculate_category_metrics(
        announced=100, applied=150, delivered=120, max_local_subsidy=1_500_000
    )
    results.append({
        "name": "category_metrics_over_subscribed",
        "pass": (
            cat_over.remaining_units == 0
            and cat_over.remaining_budget_krw == 0
            and cat_over.depletion_rate == 150.0
            and cat_over.status == "DEPLETED"
        ),
    })

    return results


def verify_cache_corruption_scenarios() -> List[Dict[str, Any]]:
    """Test corrupted cache feeding into run_tracker.py and SubsidyTracker."""
    scenarios = [
        ("truncated_json", '{"metadata": {"version": "1.0.0"'),
        ("empty_file", ""),
        ("raw_garbage", "<<MALFORMED NON-JSON CONTENT>> \x00\x01\x02"),
        ("json_array", "[1, 2, 3, 4]"),
        ("json_int", "42"),
        ("json_null", "null"),
        ("regions_is_int", '{"regions": 123}'),
        ("regions_with_corrupt_string_record", '{"regions": ["corrupt_string"]}'),
        ("regions_missing_categories", '{"regions": [{"name_ko": "서울"}]}'),
        ("regions_less_than_17", '{"regions": [{"region_id": "KR-11", "categories": {}}]}'),
    ]

    results = []
    for name, content in scenarios:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "ev_subsidy_data.json"
            with open(cache_file, "w", encoding="utf-8") as f:
                f.write(content)
            try:
                os.chmod(cache_file, 0o644)
            except OSError:
                pass

            cmd = [sys.executable, "run_tracker.py", "--output", str(cache_file), "--mock-network", "--dry-run"]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(PROJECT_ROOT), timeout=30)
                returncode = proc.returncode
                stderr_text = proc.stderr
            except subprocess.TimeoutExpired:
                returncode = -1
                stderr_text = "Fatal error: subprocess timed out after 30s"

            err_line = ""
            has_unhandled_error = False
            for l in stderr_text.splitlines():
                if "Traceback" in l or "Fatal error" in l:
                    has_unhandled_error = True
                    if not err_line:
                        err_line = l.strip()
                elif not err_line and "Error" in l:
                    err_line = l.strip()

            crashed = (returncode != 0) or has_unhandled_error
            clean_fallback = (returncode == 0) and not has_unhandled_error

            results.append({
                "scenario": name,
                "exit_code": returncode,
                "clean_fallback": clean_fallback,
                "crashed": crashed,
                "error_detail": err_line,
            })
    return results


def verify_cache_quarantine_and_recovery() -> List[Dict[str, Any]]:
    """Verify non-dry-run cache quarantine creation and 17-region JSON restoration."""
    quarantine_cases = [
        ("truncated_json_recovery", '{"metadata": {"version": "1.0.0"'),
        ("corrupt_schema_recovery", '{"regions": [{"region_id": "KR-11", "categories": {}}]}'),
    ]
    results = []
    for name, content in quarantine_cases:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            cache_file = tmp_path / "ev_subsidy_data.json"
            cache_file.write_text(content, encoding="utf-8")

            cmd = [
                sys.executable,
                "run_tracker.py",
                "--output",
                str(cache_file),
                "--mock-network",
                "--no-sync-defects",
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(PROJECT_ROOT), timeout=30)
                returncode = proc.returncode
                stderr_text = proc.stderr
            except subprocess.TimeoutExpired:
                results.append({
                    "scenario": name,
                    "pass": False,
                    "detail": "subprocess timed out after 30s",
                })
                continue

            has_traceback = any("Traceback" in l or "Fatal error" in l for l in stderr_text.splitlines())
            quarantined_files = list(tmp_path.glob("ev_subsidy_data.corrupt_*.json"))
            restored_regions = 0
            restored_valid = False
            if cache_file.is_file():
                try:
                    restored = json.loads(cache_file.read_text(encoding="utf-8"))
                    if isinstance(restored, dict) and isinstance(restored.get("regions"), list):
                        restored_regions = len(restored["regions"])
                        restored_valid = restored_regions == 17
                except Exception:
                    restored_valid = False

            sibling_ok = (tmp_path / "subsidy_depletion_data.json").is_file()
            passed = (
                returncode == 0
                and not has_traceback
                and len(quarantined_files) >= 1
                and restored_valid
                and sibling_ok
            )
            results.append({
                "scenario": name,
                "pass": passed,
                "detail": (
                    f"rc={returncode}, quarantined={len(quarantined_files)}, "
                    f"regions={restored_regions}, sibling={sibling_ok}"
                ),
            })
    return results


def _format_msrp_label(val: Any) -> str:
    """Format MSRP value safely across ints, floats, strings, booleans, and None."""
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return f"{val:,}"
    return repr(val)


def run_full_suite() -> int:
    """Execute verification suite and print structured report."""
    print("=" * 80)
    print("EMPIRICAL ADVERSARIAL CHALLENGE REPORT: EV SUBSIDY TRACKER PIPELINE")
    print("=" * 80)

    # 1. MSRP Boundaries
    print("\n--- 1. MSRP Statutory Boundary Analysis ---")
    msrp_results = verify_msrp_boundaries()
    msrp_fails = 0
    for r in msrp_results:
        status_str = "PASS" if r["pass"] else "FAIL"
        if not r["pass"]:
            msrp_fails += 1
        print(
            f"[{status_str}] MSRP {_format_msrp_label(r['msrp'])} KRW ({r['desc']}): "
            f"Expected ratio {r['statutory_expected']}, got {r['actual']}"
        )

    # 2. Budget Arithmetic & Div0
    print("\n--- 2. Budget Arithmetic, Clamping & Div0 Safety ---")
    budget_results = verify_budget_arithmetic()
    budget_fails = 0
    for r in budget_results:
        status_str = "PASS" if r["pass"] else "FAIL"
        if not r["pass"]:
            budget_fails += 1
        print(f"[{status_str}] {r['name']}")

    # 3. Cache Corruption Resilience
    print("\n--- 3. Corrupted Cache Resilience in run_tracker.py ---")
    cache_results = verify_cache_corruption_scenarios()
    cache_fails = 0
    for r in cache_results:
        status_str = "PASS" if r["clean_fallback"] else "CRASH"
        if r["crashed"]:
            cache_fails += 1
        print(f"[{status_str}] Scenario: {r['scenario']} (exit code {r['exit_code']}) {r['error_detail']}")

    # 4. Cache Quarantine & 17-Region Recovery
    print("\n--- 4. Non-Dry-Run Cache Quarantine & 17-Region Recovery ---")
    recovery_results = verify_cache_quarantine_and_recovery()
    recovery_fails = 0
    for r in recovery_results:
        status_str = "PASS" if r["pass"] else "FAIL"
        if not r["pass"]:
            recovery_fails += 1
        print(f"[{status_str}] {r['scenario']} ({r['detail']})")

    print("\n" + "=" * 80)
    print(
        f"SUMMARY: MSRP Failures: {msrp_fails} | Budget Failures: {budget_fails} "
        f"| Cache Crashes: {cache_fails} | Recovery Failures: {recovery_fails}"
    )
    print("=" * 80)

    # Total issues found
    return msrp_fails + budget_fails + cache_fails + recovery_fails


if __name__ == "__main__":
    exit_code = run_full_suite()
    sys.exit(0 if exit_code == 0 else 1)
