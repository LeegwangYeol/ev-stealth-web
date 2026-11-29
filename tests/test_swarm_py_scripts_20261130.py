"""Targeted regression tests for 2026-11-30 backend utils, scripts, and runner audit fixes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import socket
import sys
from unittest.mock import MagicMock, patch
import urllib.request

import pytest

WEB_ROOT = Path(__file__).resolve().parent.parent
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import run_scraper
from models.complaint import ComplaintRecord
from scrapers.common_utils import VALID_CATEGORIES, VALID_PLATFORMS, VALID_SEVERITIES
from scripts import compile_database
from scripts import create_database
from scripts import multibrand_cases
from scripts import part1_tesla_hyundai
from scripts import part2_kia_genesis_mercedes
from scripts import part3_bmw_porsche_polestar_gm
from scripts import part4_chinese_ev
from scripts import sync_defect_reports as sdr
from scripts import validate_data
from scripts import verify_tracker_adversarial as vta
from utils.http_client import SafeRedirectHandler, is_safe_url
from utils.json_writer import write_daily_reports


def _make_sample_complaint(cid: str, title: str = "ICCU 결함 발생") -> ComplaintRecord:
    return ComplaintRecord(
        id=cid,
        source="bobaedream",
        url=f"https://www.bobaedream.co.kr/view?code=electric&No={cid}",
        title=title,
        author="차주",
        created_at="2026-11-30T00:00:00+00:00",
        vehicle_brand="현대자동차",
        vehicle_model="Ioniq 5",
        defect_category="BATTERY_CHARGING",
        summary="고속도로 주행 중 ICCU 경고등 점등 및 출력 제한 발생",
        verbatim_quote="ICCU 경고등 점등 후 멈춤",
        slang_terms_detected=["벽돌"],
        sentiment_polarity=-0.8,
        negativity_score=0.9,
        severity_index=9.0,
        is_authentic_defect=True,
        severity="CRITICAL",
        confidence_score=0.95,
    )


def _make_valid_subsidy_payload(pop_models: list | None = None) -> dict:
    return {
        "metadata": {
            "version": "1.0.0",
            "generated_at": "2026-11-30T00:00:00+00:00",
            "policy_year": 2026,
            "currency": "KRW",
        },
        "alert_thresholds": {
            t: {"min_percent": 0.0, "max_percent": 100.0, "severity": t}
            for t in ("HEALTHY", "CAUTION", "WARNING", "CRITICAL", "DEPLETED")
        },
        "nationwide_summary": {
            "total_announced_units": 170,
            "total_applied_units": 85,
            "total_remaining_units": 85,
            "nationwide_depletion_rate": 50.0,
        },
        "regions": [
            {
                "iso_code": f"KR-{i:02d}",
                "name_ko": f"지역{i}",
                "categories": {
                    c: {
                        "announced_units": 10,
                        "applied_units": 5,
                        "remaining_units": 5,
                        "depletion_rate": 50.0,
                        "status": "HEALTHY",
                    }
                    for c in ("passenger", "commercial", "bus")
                },
            }
            for i in range(17)
        ],
        "popular_models_matrix": (
            pop_models
            if pop_models is not None
            else [
                {
                    "model_id": "ioniq5",
                    "name_ko": "아이오닉 5",
                    "base_price_krw": 52_000_000,
                    "price_subsidy_ratio": 1.0,
                    "national_subsidy_krw": 6_500_000,
                }
            ]
        ),
    }


def _make_valid_models_matrix() -> list:
    return [
        {
            "model_id": f"ev-model-{i}",
            "name_ko": f"전기차 {i}",
            "manufacturer": "현대자동차",
            "battery_type": "NCM",
            "battery_capacity_kwh": 77.4,
            "rated_range_km": 450,
            "base_price_krw": 52_000_000,
            "price_subsidy_ratio": 1.0,
            "national_subsidy_krw": 6_500_000,
        }
        for i in range(15)
    ]


# ---------------------------------------------------------------------------
# 1. run_scraper.py: Historical mirror preservation across unique_paths
# ---------------------------------------------------------------------------


def test_scraper_pipeline_merges_historical_mirrors_when_output_is_new_or_corrupt(tmp_path: Path) -> None:
    """ScraperPipeline.run merges historical reports from other mirrors when primary path is new or corrupt."""
    custom_out = tmp_path / "new_output" / "daily_reports.json"
    web_root = tmp_path / "web_mirror"
    web_src_dir = web_root / "src" / "data"
    web_pub_dir = web_root / "public" / "data"
    web_src_dir.mkdir(parents=True)
    web_pub_dir.mkdir(parents=True)

    hist_report_1 = _make_sample_complaint("hist-101", title="기존 보배 결함 1")
    hist_report_2 = _make_sample_complaint("hist-102", title="기존 디시 결함 2")
    web_src_file = web_src_dir / "daily_reports.json"
    web_pub_file = web_pub_dir / "daily_reports.json"

    write_daily_reports(
        complaints=[hist_report_1],
        output_path=str(web_src_file),
        total_scraped=40,
        generated_at="2026-11-29T00:00:00+00:00",
        merge_existing=False,
    )
    write_daily_reports(
        complaints=[hist_report_1, hist_report_2],
        output_path=str(web_pub_file),
        total_scraped=55,
        generated_at="2026-11-29T12:00:00+00:00",
        merge_existing=False,
    )

    new_complaint = _make_sample_complaint("new-201", title="신규 수확 결함")

    with run_scraper.ScraperPipeline(enable_cache=False, cache_fallback=False) as pipeline:
        pipeline.harvest = MagicMock(return_value=([{"id": "raw-1"}], {"bobaedream": 1, "dcinside": 0}))
        pipeline.filter_defects = MagicMock(return_value=[new_complaint])

        summary = pipeline.run(
            sources="all",
            limit=5,
            output_path=str(custom_out),
            sync_web=True,
            web_dir=str(web_root),
            dry_run=False,
        )

    assert len(summary["written_paths"]) == 3
    for path_obj in (custom_out, web_src_file, web_pub_file):
        payload = json.loads(path_obj.read_text(encoding="utf-8"))
        ids = {r["id"] for r in payload["reports"]}
        assert ids == {"new-201", "hist-101", "hist-102"}
        assert payload["statistics"]["total_scraped"] == 56  # max(40, 55) + 1

    # All three mirrors must be bitwise identical
    hashes = {hashlib.sha256(p.read_bytes()).hexdigest() for p in (custom_out, web_src_file, web_pub_file)}
    assert len(hashes) == 1

    # Also test when unique_paths[0] exists but is corrupted while mirror has historical reports
    custom_out.write_text("{CORRUPT_JSON", encoding="utf-8")
    second_new = _make_sample_complaint("new-202", title="두번째 신규 결함")
    with run_scraper.ScraperPipeline(enable_cache=False, cache_fallback=False) as pipeline:
        pipeline.harvest = MagicMock(return_value=([{"id": "raw-2"}], {"bobaedream": 1, "dcinside": 0}))
        pipeline.filter_defects = MagicMock(return_value=[second_new])
        pipeline.run(
            sources="all",
            limit=5,
            output_path=str(custom_out),
            sync_web=True,
            web_dir=str(web_root),
            dry_run=False,
        )

    healed_payload = json.loads(custom_out.read_text(encoding="utf-8"))
    assert {r["id"] for r in healed_payload["reports"]} == {"new-202", "new-201", "hist-101", "hist-102"}
    quarantined = list(custom_out.parent.glob("daily_reports.corrupt_*.json"))
    assert len(quarantined) == 1


# ---------------------------------------------------------------------------
# 2 & 6. scripts/validate_data.py: Repair before schema validation & --strict
# ---------------------------------------------------------------------------


def _setup_minimal_project(root: Path) -> tuple[Path, Path, Path]:
    data_dir = root / "data"
    src_data = root / "ev-stealth-web" / "src" / "data"
    pub_data = root / "ev-stealth-web" / "public" / "data"
    for d in (data_dir, src_data, pub_data):
        d.mkdir(parents=True)

    # Slang & complaints (non-mirrored)
    slang = {f"term_{i}": {"meaning": "m"} for i in range(12)}
    (data_dir / "slang_dict.json").write_text(json.dumps(slang), encoding="utf-8")

    complaints = []
    platforms = ["bobaedream", "dcinside", "clien", "blind"]
    categories = ["parking", "charging", "rain_driving", "hill_climbing"]
    for i in range(32):
        complaints.append(
            {
                "id": f"C-{i:03d}",
                "platform": platforms[i % len(platforms)],
                "board_name": "board",
                "post_url": f"https://example.com/{i}",
                "post_title": f"title {i}",
                "target_vehicle": "Ioniq 5",
                "category": categories[i % len(categories)],
                "defect_topic": f"topic {i}",
                "raw_quote": f"unique quote text number {i} for validation testing",
                "slang_terms": ["ICCU"],
                "severity": "functional_failure",
                "collected_at": "2026-11-30T00:00:00Z",
            }
        )
    (data_dir / "compiled_complaints.json").write_text(json.dumps(complaints), encoding="utf-8")

    subsidy_bytes = json.dumps(_make_valid_subsidy_payload()).encode("utf-8")
    matrix_bytes = json.dumps(_make_valid_models_matrix()).encode("utf-8")
    reports_payload = sdr.build_canonical_payload(
        [
            {
                "id": "rep-1",
                "source": "bobaedream",
                "url": "https://www.bobaedream.co.kr/view?No=1",
                "title": "ICCU 결함",
                "date": "2026-11-30",
                "vehicle_model": "Ioniq 5",
                "defect_category": "BATTERY_CHARGING",
                "summary": "요약",
                "verbatim_quote": "인용",
                "sentiment_score": 0.9,
                "severity": "CRITICAL",
            }
        ],
        existing_meta={"statistics": {"total_scraped": 10}},
    )
    reports_bytes = json.dumps(reports_payload).encode("utf-8")
    extra_bytes = json.dumps({"items": [1]}).encode("utf-8")

    mirrored = {
        "ev_subsidy_data.json": subsidy_bytes,
        "subsidy_depletion_data.json": subsidy_bytes,
        "models_subsidy_matrix.json": matrix_bytes,
        "daily_reports.json": reports_bytes,
        "ev_recall_database.json": extra_bytes,
        "ev_reliability_trends.json": extra_bytes,
        "ev_depreciation_data.json": extra_bytes,
    }
    for fname, raw in mirrored.items():
        for d in (data_dir, src_data, pub_data):
            (d / fname).write_bytes(raw)

    return data_dir, src_data, pub_data


def test_validate_all_datasets_repairs_root_before_validation(tmp_path: Path) -> None:
    """validate_all_datasets(sync_web=True) heals missing/corrupt root_data first and returns is_valid=True."""
    data_dir, src_data, _ = _setup_minimal_project(tmp_path)

    # Corrupt root_data files while src_data & pub_data hold healthy copies
    (data_dir / "ev_subsidy_data.json").unlink()
    (data_dir / "daily_reports.json").write_text("{corrupt", encoding="utf-8")

    # Without repair (dry_run=True), validation fails
    ok_dry, errs_dry, _ = validate_data.validate_all_datasets(project_root=tmp_path, sync_web=True, dry_run=True)
    assert not ok_dry
    assert len(errs_dry) > 0

    # With sync_web=True and dry_run=False, root_data is repaired first and validation passes cleanly
    ok_repaired, errs_repaired, stats_repaired = validate_data.validate_all_datasets(
        project_root=tmp_path, sync_web=True, dry_run=False
    )
    assert ok_repaired, f"Expected repaired validation to pass, got errors: {errs_repaired}"
    assert errs_repaired == []
    assert stats_repaired["module_status"]["subsidy"] is True
    assert stats_repaired["module_status"]["daily_reports"] is True
    assert stats_repaired["module_status"]["parity"] is True
    assert (data_dir / "ev_subsidy_data.json").read_bytes() == (src_data / "ev_subsidy_data.json").read_bytes()


def test_validate_data_strict_cli_flag_enforces_strict_checks(tmp_path: Path) -> None:
    """--strict CLI flag is wired through validate_all_datasets and catches strict metadata mismatches."""
    data_dir, src_data, pub_data = _setup_minimal_project(tmp_path)

    # Clean strictly valid repo passes with --strict
    rc_ok = validate_data.main(["--root", str(tmp_path), "--strict", "--dry-run"])
    assert rc_ok == 0

    # Introduce strict-only anomaly: total_filtered_defects mismatch (len(reports)==1, stat==99)
    bad_reports = json.loads((data_dir / "daily_reports.json").read_text(encoding="utf-8"))
    bad_reports["statistics"]["total_filtered_defects"] = 99
    bad_bytes = json.dumps(bad_reports).encode("utf-8")
    for d in (data_dir, src_data, pub_data):
        (d / "daily_reports.json").write_bytes(bad_bytes)

    # Non-strict mode still passes schema check
    rc_lenient = validate_data.main(["--root", str(tmp_path), "--dry-run"])
    assert rc_lenient == 0

    # Strict mode fails
    rc_strict = validate_data.main(["--root", str(tmp_path), "--strict", "--dry-run"])
    assert rc_strict == 1


# ---------------------------------------------------------------------------
# 3 & 7. utils/http_client.py: Cross-origin Host strip & DNS fail-closed
# ---------------------------------------------------------------------------


def test_safe_redirect_handler_strips_host_on_cross_origin_redirect() -> None:
    """SafeRedirectHandler strips Host alongside Authorization/Cookie on cross-origin redirects."""
    handler = SafeRedirectHandler(allow_private_ips=False)
    req = urllib.request.Request(
        "https://origin-a.example.com/start",
        headers={
            "Host": "origin-a.example.com",
            "Authorization": "Bearer secret",
            "Proxy-Authorization": "Basic secret",
            "Cookie": "sid=xyz",
            "X-Trace": "keep-me",
        },
    )

    with patch("utils.http_client.is_safe_url", return_value=(True, "Safe URL")):
        cross_req = handler.redirect_request(
            req,
            fp=None,
            code=302,
            msg="Found",
            headers={},
            newurl="https://origin-b.example.com/dest",
        )
        assert cross_req is not None
        cross_hdrs = {k.lower(): v for k, v in cross_req.header_items()}
        assert "host" not in cross_hdrs
        assert "authorization" not in cross_hdrs
        assert "proxy-authorization" not in cross_hdrs
        assert "cookie" not in cross_hdrs
        assert cross_hdrs.get("x-trace") == "keep-me"

        same_req = handler.redirect_request(
            req,
            fp=None,
            code=302,
            msg="Found",
            headers={},
            newurl="https://origin-a.example.com/next",
        )
        assert same_req is not None
        same_hdrs = {k.lower(): v for k, v in same_req.header_items()}
        assert same_hdrs.get("host") == "origin-a.example.com"


def test_is_safe_url_fails_closed_on_invalid_dns_sockaddr() -> None:
    """is_safe_url fails closed when getaddrinfo yields an unparseable sockaddr[0]."""
    bad_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("not-an-ip-address", 443))]
    with patch("utils.http_client.socket.getaddrinfo", return_value=bad_addrinfo):
        safe, reason = is_safe_url("https://example.com/resource")
    assert not safe
    assert "invalid IP" in reason


# ---------------------------------------------------------------------------
# 4 & 5. scripts/sync_defect_reports.py: Errors, lock scope, and durable_fsync
# ---------------------------------------------------------------------------


def test_sync_defect_reports_raises_and_exits_1_on_missing_sources_or_write_failure(tmp_path: Path) -> None:
    """sync_defect_reports raises on missing candidates or write failures; main() returns 1."""
    root_dir = tmp_path / "data"
    web_dir = tmp_path / "web" / "src" / "data"
    root_dir.mkdir(parents=True)
    web_dir.mkdir(parents=True)

    # Missing candidate sources -> FileNotFoundError and main() exit 1
    with pytest.raises(FileNotFoundError):
        sdr.sync_defect_reports(root_dir=root_dir, web_dir=web_dir)
    assert sdr.main(["--root-dir", str(root_dir), "--web-dir", str(web_dir)]) == 1

    # Valid source -> first run writes and returns 0; second run is SHA-256 no-op and returns 0
    payload = sdr.build_canonical_payload([{"id": "d1", "source": "dcinside", "title": "t"}])
    (root_dir / "daily_reports.json").write_text(json.dumps(payload), encoding="utf-8")
    assert sdr.main(["--root-dir", str(root_dir), "--web-dir", str(web_dir)]) == 0
    assert sdr.main(["--root-dir", str(root_dir), "--web-dir", str(web_dir)]) == 0

    # Force write failure when web mirror is missing -> raises RuntimeError and main() returns 1
    (web_dir / "daily_reports.json").unlink()
    with patch("scripts.sync_defect_reports.os.replace", side_effect=OSError("disk full")):
        with pytest.raises(RuntimeError, match="Failed to synchronize defect reports"):
            sdr.sync_defect_reports(root_dir=root_dir, web_dir=web_dir)
        assert sdr.main(["--root-dir", str(root_dir), "--web-dir", str(web_dir)]) == 1


def test_sync_defect_reports_verifies_parity_inside_lock_and_uses_durable_fsync(tmp_path: Path) -> None:
    """Parity verification happens before FileLock.__exit__ and durable_fsync is invoked."""
    root_dir = tmp_path / "data"
    web_dir = tmp_path / "web" / "src" / "data"
    root_dir.mkdir(parents=True)
    web_dir.mkdir(parents=True)

    payload = sdr.build_canonical_payload([{"id": "d2", "source": "bobaedream", "title": "test"}])
    (root_dir / "daily_reports.json").write_text(json.dumps(payload), encoding="utf-8")

    events: list[str] = []

    class TrackingLock:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            events.append("lock_enter")
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            events.append("lock_exit")
            return False

    orig_logger_info = sdr.logger.info

    def track_info(msg, *args, **kwargs):
        if isinstance(msg, str) and "Cryptographic parity verified" in msg:
            events.append("parity_verified")
        return orig_logger_info(msg, *args, **kwargs)

    fsync_calls: list[int] = []

    def track_durable_fsync(fd: int) -> None:
        fsync_calls.append(fd)

    with patch("scripts.sync_defect_reports.FileLock", TrackingLock), \
         patch("scripts.sync_defect_reports.durable_fsync", side_effect=track_durable_fsync), \
         patch.object(sdr.logger, "info", side_effect=track_info):
        written = sdr.sync_defect_reports(root_dir=root_dir, web_dir=web_dir)

    assert len(written) >= 1
    assert "lock_enter" in events and "parity_verified" in events and "lock_exit" in events
    assert events.index("lock_enter") < events.index("parity_verified") < events.index("lock_exit")
    assert len(fsync_calls) >= 1


# ---------------------------------------------------------------------------
# 15. scripts/verify_tracker_adversarial.py: Full adversarial suite coverage
# ---------------------------------------------------------------------------


def test_verify_tracker_adversarial_expanded_coverage() -> None:
    """verify_tracker_adversarial covers extended MSRP/budget edge cases and temp quarantine recovery."""
    msrp_results = vta.verify_msrp_boundaries()
    assert len(msrp_results) >= 15
    assert all(r["pass"] for r in msrp_results), msrp_results

    budget_results = vta.verify_budget_arithmetic()
    budget_names = {r["name"] for r in budget_results}
    assert "net_subsidy_tier2_50pct" in budget_names
    assert "net_subsidy_tier3_0pct" in budget_names
    assert "net_subsidy_negative_caps" in budget_names
    assert "budget_arithmetic_nan_inf_safety" in budget_names
    assert all(r["pass"] for r in budget_results), budget_results

    recovery_results = vta.verify_cache_quarantine_and_recovery()
    assert len(recovery_results) >= 2
    assert all(r["pass"] for r in recovery_results), recovery_results


# ---------------------------------------------------------------------------
# 17. Generator scripts in scripts/ (schema & temp-dir compilation tests)
# ---------------------------------------------------------------------------


def test_dataset_generator_scripts_produce_valid_records(tmp_path: Path) -> None:
    """Dataset part modules, multibrand_cases, create_database, and compile_database produce valid schemas."""
    part_groups = [
        part1_tesla_hyundai.tesla_records,
        part1_tesla_hyundai.hyundai_records,
        part2_kia_genesis_mercedes.kia_records,
        part2_kia_genesis_mercedes.genesis_records,
        part2_kia_genesis_mercedes.mercedes_records,
        part3_bmw_porsche_polestar_gm.bmw_records,
        part3_bmw_porsche_polestar_gm.porsche_records,
        part3_bmw_porsche_polestar_gm.polestar_records,
        part3_bmw_porsche_polestar_gm.gm_records,
        part4_chinese_ev.chinese_records,
    ]
    total_part_records = sum(len(g) for g in part_groups)
    assert total_part_records >= 200
    for grp in part_groups:
        assert len(grp) > 0
        for rec in grp:
            assert len(rec) == 17
            assert rec[1] in VALID_PLATFORMS
            assert rec[6] in VALID_CATEGORIES
            assert rec[10] in VALID_SEVERITIES

    out_compiled = tmp_path / "compiled_complaints.json"
    res = compile_database.compile_database(output_path=str(out_compiled))
    assert out_compiled.is_file()
    assert len(res) == total_part_records
    loaded = json.loads(out_compiled.read_text(encoding="utf-8"))
    assert len(loaded) == total_part_records

    mb_records = multibrand_cases.MULTIBRAND_RECORDS
    assert len(mb_records) > 0
    for item in mb_records:
        assert item["platform"] in VALID_PLATFORMS
        assert item["category"] in VALID_CATEGORIES
        assert item["severity"] in VALID_SEVERITIES

    created_cases = create_database.generate_all_cases()
    assert len(created_cases) == len(part1_tesla_hyundai.tesla_records)
    assert all(c["id"].startswith("TS_") for c in created_cases)
