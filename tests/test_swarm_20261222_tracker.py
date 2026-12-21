"""Targeted regression tests for 2026-12-22 backend tracker/scripts/utils fixes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from models.complaint import DailyReportPayload, _sanitize_json_value
from scripts import generate_report, mine_community_data, sync_defect_reports, validate_data
from scripts.cross_aggregator import CrossAggregator
from scripts.domain_tokenizer import DomainTokenizer
from scripts.sentiment_engine import SentimentEngine
from scripts.statistical_ranker import StatisticalRanker
from tracker.defect_tracker import DefectTracker
from tracker.subsidy_baseline import build_initial_baseline, calculate_net_subsidy
from tracker.subsidy_models import PopularModelEntry
from tracker.subsidy_tracker import SubsidyTracker
from utils.http_client import SafeHttpClient
from utils.json_writer import format_daily_report_payload, write_daily_reports


# ---------------------------------------------------------------------------
# 1. DefectTracker symlink concurrency & cache path isolation
# ---------------------------------------------------------------------------
def test_defect_tracker_rejects_leaf_symlink_even_when_target_cached(tmp_path: Path) -> None:
    real_file = tmp_path / "real_reports.json"
    payload = {
        "generated_at": "2026-12-22T00:00:00+00:00",
        "pipeline_version": "1.0.0",
        "statistics": {"total_scraped": 1, "total_filtered_defects": 1, "avg_negativity_score": 0.8, "critical_defect_count": 1},
        "reports": [
            {
                "id": "r-1",
                "source": "bobaedream",
                "url": "https://example.com/1",
                "title": "ICCU 결함",
                "date": "2026-12-22",
                "vehicle_model": "Ioniq 5",
                "defect_category": "BATTERY_CHARGING",
                "defect_category_ko": "배터리/충전",
                "summary": "ICCU 셧다운",
                "verbatim_quote": "고속도로 주행 중 ICCU 셧다운",
                "slang_tags": [],
                "sentiment_score": 0.8,
                "severity": "CRITICAL",
            }
        ],
    }
    real_file.write_text(json.dumps(payload), encoding="utf-8")

    sym_file = tmp_path / "sym_reports.json"
    sym_file.symlink_to(real_file)

    tracker = DefectTracker(reports_file=real_file)
    # Warm cache with real_file
    assert len(tracker.query_defects(file_path=real_file)) == 1
    assert tracker.get_statistics(file_path=real_file)["total_filtered_defects"] == 1

    # Symlink pointing to the already-cached real_file must STILL be refused
    assert tracker.query_defects(file_path=sym_file) == []
    stats_sym = tracker.get_statistics(file_path=sym_file)
    assert stats_sym["total_filtered_defects"] == 0
    assert tracker._cached_reports_path == real_file.parent.resolve() / real_file.name

    # Fresh tracker calling directly on symlink must not cache symlink path
    tracker2 = DefectTracker()
    assert tracker2.load_reports(file_path=sym_file) == []
    assert tracker2._cached_reports_path is None


# ---------------------------------------------------------------------------
# 2. PopularModelEntry.from_dict alias parity
# ---------------------------------------------------------------------------
def test_popular_model_entry_from_dict_honors_all_aliases() -> None:
    entry = PopularModelEntry.from_dict(
        {
            "id": "m-alias",
            "name": "아이오닉 5",
            "brand": "Hyundai",
            "capacity": 84.0,
            "range": 485,
            "base_price": 52_000_000,
            "subsidy": 6_500_000,
            "samples": {"KR-11": {"total_subsidy_krw": 8_000_000}},
        }
    )
    assert entry.battery_capacity_kwh == 84.0
    assert entry.rated_range_km == 485
    assert entry.base_price_krw == 52_000_000
    assert entry.national_subsidy_krw == 6_500_000
    assert entry.get_regional_subsidy("KR-11") == 1_500_000


# ---------------------------------------------------------------------------
# 3 & 4. DailyReportPayload.validate_payload NaN checks & _sanitize_json_value cycle guard
# ---------------------------------------------------------------------------
def test_daily_report_payload_validate_rejects_nonfinite_and_sanitize_guards_cycles() -> None:
    nan_json = json.dumps({"generated_at": "2026-12-22", "reports": []})[:-1] + ', "statistics": {"total_scraped": NaN}}'
    ok, errs = DailyReportPayload.validate_payload(nan_json)
    assert not ok
    assert any("JSON decode failure" in e for e in errs)

    ok_dict, errs_dict = DailyReportPayload.validate_payload(
        {
            "generated_at": "2026-12-22",
            "statistics": {"avg_negativity_score": float("inf"), "total_scraped": True},
            "total_complaints_today": float("nan"),
            "reports": [],
        }
    )
    assert not ok_dict
    assert len(errs_dict) >= 3

    cyclic_dict: dict = {}
    cyclic_dict["self"] = cyclic_dict
    with pytest.raises(ValueError, match="Circular reference"):
        _sanitize_json_value(cyclic_dict)

    cyclic_list: list = []
    cyclic_list.append(cyclic_list)
    with pytest.raises(ValueError, match="Circular reference"):
        _sanitize_json_value(cyclic_list)

    # Non-cyclic shared DAG object must still succeed
    shared = {"x": float("nan")}
    dag = _sanitize_json_value({"a": shared, "b": shared})
    assert dag == {"a": {"x": 0.0}, "b": {"x": 0.0}}


# ---------------------------------------------------------------------------
# 6, 7, 8, 9. SubsidyTracker lock check, EV_TRACKER_WEB_DIR, NaN rejection, discard_corrupted_cache, leaf dedup
# ---------------------------------------------------------------------------
def test_subsidy_tracker_lock_web_dir_nan_discard_and_leaf_dedup(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    # 6a. collect_and_save aborts on unacquired FileLock
    tracker = SubsidyTracker()
    fake_lock = MagicMock()
    fake_lock.__enter__.return_value = SimpleNamespace(acquired=False)
    fake_lock.__exit__.return_value = False
    with patch("tracker.subsidy_tracker.FileLock", return_value=fake_lock):
        with pytest.raises(TimeoutError):
            tracker.collect_and_save(output_path=tmp_path / "ev_subsidy_data.json", dry_run=False)

    # 6b. EV_TRACKER_WEB_DIR normalization (<root>/src/data resolution, '.' ignored, null byte rejected)
    web_root = tmp_path / "web_root"
    (web_root / "src" / "data").mkdir(parents=True)
    out_file = tmp_path / "out" / "ev_subsidy_data.json"
    with patch.dict(os.environ, {"EV_TRACKER_WEB_DIR": f"  {web_root}  "}):
        tracker.collect_and_save(output_path=out_file, sync_web=True, dry_run=False)
    assert (web_root / "src" / "data" / "ev_subsidy_data.json").is_file()

    with patch("tracker.subsidy_tracker.os.getenv", return_value="bad\x00dir"):
        with pytest.raises(ValueError, match="null bytes"):
            tracker.collect_and_save(output_path=out_file, sync_web=True, dry_run=False)

    with patch("tracker.subsidy_tracker.os.getenv", return_value="."), patch.object(
        tracker, "save_payload", return_value=[]
    ) as mock_save:
        tracker.collect_and_save(output_path=out_file, sync_web=True, dry_run=False)
        dests = mock_save.call_args[0][1]
        assert all(d.parent != Path(".") for d in dests)

    # 7. load_cached_payload & fetch_live_updates reject bare NaN/Infinity
    bad_cache = tmp_path / "nan_cache.json"
    base_json = json.dumps(build_initial_baseline().to_dict())
    nan_json = re.sub(r'"depletion_rate":\s*[0-9.]+', '"depletion_rate": NaN', base_json, count=1)
    assert "NaN" in nan_json
    bad_cache.write_text(nan_json, encoding="utf-8")
    tr_nan = SubsidyTracker(cache_fallback_path=bad_cache, validate_cache=True, quarantine_corrupted=False)
    assert tr_nan.load_cached_payload() is None

    tr_live = SubsidyTracker(endpoint_url="https://example.com/subsidy.json")
    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.getcode.return_value = 200
    mock_resp.geturl.return_value = "https://example.com/subsidy.json"
    mock_resp.headers = {}
    mock_resp.read.return_value = b'{"regions": [], "rate": NaN}'
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = False
    caplog.clear()
    with patch("tracker.subsidy_tracker._validate_endpoint_url", return_value=(True, "ok")), patch(
        "urllib.request.urlopen", return_value=mock_resp
    ):
        assert tr_live.fetch_live_updates(max_retries=1) is None
    assert "Non-standard JSON constant: NaN" in caplog.text

    # 8. discard_corrupted_cache refuses symlinks and directories, deletes regular files
    real_corrupt = tmp_path / "corrupt.json"
    real_corrupt.write_text("{bad", encoding="utf-8")
    sym_corrupt = tmp_path / "sym_corrupt.json"
    sym_corrupt.symlink_to(real_corrupt)
    subdir = tmp_path / "subdir"
    subdir.mkdir()

    assert tracker.discard_corrupted_cache(sym_corrupt) is False
    assert sym_corrupt.is_symlink()
    assert real_corrupt.exists()
    assert tracker.discard_corrupted_cache(subdir) is False
    assert subdir.is_dir()
    assert tracker.discard_corrupted_cache(real_corrupt) is True
    assert not real_corrupt.exists()

    # 9. save_payload deduplication preserves regular target even if a symlink to it appears earlier
    real_dest = tmp_path / "real_dest.json"
    sym_dest = tmp_path / "sym_dest.json"
    sym_dest.symlink_to(real_dest)
    with patch("tracker.subsidy_tracker.atomic_write_json_multiple", return_value=[real_dest]) as mock_multi:
        tracker.save_payload(build_initial_baseline(), [sym_dest, real_dest], export_models_matrix=False)
        passed_dests = mock_multi.call_args[0][1]
        assert sym_dest in passed_dests and real_dest in passed_dests

    # 9b. sync_defect_reports deduplication preserves regular mirror when root_dir is a symlink to web_dir
    import run_tracker

    sync_root = tmp_path / "sync_root"
    sync_web = tmp_path / "sync_web"
    sync_pub = sync_web / "public" / "data"
    sync_root.mkdir()
    sync_pub.mkdir(parents=True)
    real_rep = sync_web / "daily_reports.json"
    real_rep.write_text(
        json.dumps(
            format_daily_report_payload([
                {
                    "id": "sync-1",
                    "source": "bobaedream",
                    "url": "https://example.com/s1",
                    "title": "결함",
                    "date": "2026-12-22",
                    "vehicle_model": "EV6",
                    "defect_category": "BATTERY_CHARGING",
                    "summary": "요약",
                    "verbatim_quote": "인용",
                    "severity": "HIGH",
                }
            ]).to_dict()
        ),
        encoding="utf-8",
    )
    sym_rep = sync_root / "daily_reports.json"
    sym_rep.symlink_to(real_rep)
    written_sync = run_tracker.sync_defect_reports(root_dir=sync_root, web_dir=sync_web, dry_run=False, run_crawler=False)
    assert (sync_pub / "daily_reports.json").is_file()
    assert str(sync_pub / "daily_reports.json") in [str(Path(p).resolve()) for p in written_sync]
    assert sym_rep.is_symlink()


# ---------------------------------------------------------------------------
# 10. calculate_net_subsidy exact Fraction arithmetic
# ---------------------------------------------------------------------------
def test_calculate_net_subsidy_uses_exact_fraction_for_half_tie() -> None:
    # max_local=1, model_national=1, max_national=2, msrp=60_000_000 (ratio=0.5)
    # exact Fraction(1*1, 2*2) = 1/4 -> round(1/4) = 0; check exact tie:
    # max_local=1, model_national=1, max_national=2, msrp=40_000_000 (ratio=1.0) -> Fraction(1, 2) -> round=0 (banker's)
    # max_local=3, model_national=1, max_national=2, msrp=40_000_000 (ratio=1.0) -> Fraction(3, 2) -> round=2 (banker's)
    # Check 0.5 tie where float vs Fraction could diverge for large integers > 2^53 or binary ulp:
    # model_national = 3, max_national = 5, max_local = 1, msrp = 40_000_000 -> Fraction(3, 5)=0.6 -> 1
    # Check exact tie with 2^53 + 1:
    res = calculate_net_subsidy(
        model_national=(1 << 53) + 1,
        max_national=(1 << 53) + 3,
        max_local=1,
        msrp=60_000_000,
    )
    assert res["local_subsidy_krw"] == 0
    # Check small half-integer tie: prod = 3, max_nat = 6, ratio = 1.0 -> Fraction(3, 6) = 1/2 -> 0 (round half to even)
    res_tie = calculate_net_subsidy(model_national=3, max_national=6, max_local=1, msrp=40_000_000)
    assert res_tie["local_subsidy_krw"] == 0
    # prod = 9, max_nat = 6, ratio = 1.0 -> Fraction(9, 6) = 3/2 -> 2 (round half to even)
    res_tie2 = calculate_net_subsidy(model_national=3, max_national=6, max_local=3, msrp=40_000_000)
    assert res_tie2["local_subsidy_krw"] == 2


# ---------------------------------------------------------------------------
# 11. sync_defect_reports.normalize_report_item category aliases
# ---------------------------------------------------------------------------
def test_sync_defect_reports_normalize_category_aliases() -> None:
    cases = [
        ("charging", "BATTERY_CHARGING"),
        ("battery", "BATTERY_CHARGING"),
        ("배터리/충전", "BATTERY_CHARGING"),
        ("rain_driving", "DRIVING_POWERTRAIN"),
        ("hill_climbing", "DRIVING_POWERTRAIN"),
        ("powertrain", "DRIVING_POWERTRAIN"),
        ("repair_as", "SERVICE_REPAIR_COST"),
        ("service", "SERVICE_REPAIR_COST"),
        ("COLD_WEATHER", "COLD_WEATHER"),
        ("parking", "BUILD_QUALITY"),
    ]
    for raw_cat, expected in cases:
        norm = sync_defect_reports.normalize_report_item({"id": f"id-{raw_cat}", "category": raw_cat, "title": "t"})
        assert norm["defect_category"] == expected


# ---------------------------------------------------------------------------
# 12. utils/json_writer.py normalizes dict items to pass validate_daily_reports
# ---------------------------------------------------------------------------
def test_json_writer_dict_records_pass_validate_daily_reports(tmp_path: Path) -> None:
    out_file = tmp_path / "daily_reports.json"
    raw_items = [
        {
            "id": "dict-1",
            "platform": "dcinside",
            "post_url": "https://example.com/p1",
            "post_title": "겨울철 급속충전 저하",
            "target_vehicle": "BYD Atto 3",
            "category": "charging",
            "raw_quote": "영하 10도에서 충전이 느립니다.",
            "slang_terms_detected": ["굼벵이충전"],
            "negativity_score": 1.8,  # out-of-range -> clamped to 1.0
            "severity_index": 8.5,
        }
    ]
    write_daily_reports(raw_items, output_path=str(out_file), merge_existing=False)
    ok, errs, _ = validate_data.validate_daily_reports(out_file)
    assert ok, f"Unexpected validation errors: {errs}"
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    rep = loaded["reports"][0]
    assert rep["sentiment_score"] == 1.0
    assert rep["verbatim_quote"] == "영하 10도에서 충전이 느립니다."
    assert rep["defect_category"] == "BATTERY_CHARGING"
    assert rep["severity"] == "CRITICAL"


# ---------------------------------------------------------------------------
# 13. scripts/validate_data.py delivered_units, bounds, severity, and parity repair
# ---------------------------------------------------------------------------
def test_validate_data_enforces_delivered_units_bounds_severity_and_nonregular_repair(tmp_path: Path) -> None:
    # 13a. delivered_units > applied_units and negative delivered_units
    sub_dict = build_initial_baseline().to_dict()
    sub_dict["regions"][0]["categories"]["passenger"]["delivered_units"] = (
        sub_dict["regions"][0]["categories"]["passenger"]["applied_units"] + 10
    )
    sub_dict["regions"][1]["categories"]["commercial"]["delivered_units"] = -1
    sub_file = tmp_path / "bad_deliv.json"
    sub_file.write_text(json.dumps(sub_dict), encoding="utf-8")
    ok_sub, errs_sub, _ = validate_data.validate_subsidy_data(sub_file)
    assert not ok_sub
    assert any("delivered_units" in e and "exceeds applied_units" in e for e in errs_sub)
    assert any("delivered_units" in e and "non-negative" in e for e in errs_sub)

    # 13b. validate_daily_reports rejects out-of-range sentiment/avg_negativity and HEALTHY/DEPLETED
    rep_file = tmp_path / "bad_reports.json"
    rep_payload = format_daily_report_payload([
        {
            "id": "r1",
            "source": "blind",
            "url": "https://example.com/1",
            "title": "결함",
            "date": "2026-12-22",
            "vehicle_model": "EV6",
            "defect_category": "BATTERY_CHARGING",
            "defect_category_ko": "배터리/충전",
            "summary": "요약",
            "verbatim_quote": "인용",
            "slang_tags": [],
            "sentiment_score": 0.5,
            "severity": "HEALTHY",
        }
    ]).to_dict()
    rep_payload["statistics"]["avg_negativity_score"] = 1.5
    rep_payload["reports"][0]["sentiment_score"] = 1.5
    rep_file.write_text(json.dumps(rep_payload), encoding="utf-8")
    ok_rep, errs_rep, _ = validate_data.validate_daily_reports(rep_file)
    assert not ok_rep
    assert any("avg_negativity_score" in e for e in errs_rep)
    assert any("sentiment_score" in e for e in errs_rep)
    assert any("Unknown severity" in e for e in errs_rep)

    # 13c. validate_data_parity(..., repair=True) skips directory target without crashing os.replace
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()
    (root_dir / "daily_reports.json").write_text(json.dumps(format_daily_report_payload([]).to_dict()), encoding="utf-8")
    (web_dir / "daily_reports.json").mkdir()  # Non-regular directory at mirror path
    ok_par, errs_par, _ = validate_data.validate_data_parity(
        root_dir, web_dir, target_files=["daily_reports.json"], repair=True
    )
    assert not ok_par
    assert (web_dir / "daily_reports.json").is_dir()
    assert any("not a regular file" in e for e in errs_par)


# ---------------------------------------------------------------------------
# 14. scripts/mine_community_data.py preserves existing live-mined records when added_count == 0
# ---------------------------------------------------------------------------
def test_mine_community_data_preserves_existing_records_when_added_zero(tmp_path: Path) -> None:
    out_file = tmp_path / "compiled_complaints.json"
    existing_live = {
        "id": "LIVE_EXISTING_999",
        "platform": "bobaedream",
        "post_url": "https://example.com/live999",
        "post_title": "기존 라이브 수집 결함",
        "raw_quote": "기존에 수집된 라이브 결함 기록입니다.",
    }
    out_file.write_text(json.dumps([existing_live]), encoding="utf-8")

    orch = mine_community_data.CommunityDataMiningOrchestrator(
        min_delay=0.0, max_delay=0.0, output_path=str(out_file)
    )
    orch.bobae_scraper = MagicMock()
    orch.bobae_scraper.search_board.return_value = []

    res = orch.run_mining_pipeline(platforms=["bobaedream"], keywords=["BYD"], limit_per_target=1, dry_run=False)
    ids = {r["id"] for r in res}
    assert "LIVE_EXISTING_999" in ids
    persisted = json.loads(out_file.read_text(encoding="utf-8"))
    assert any(r.get("id") == "LIVE_EXISTING_999" for r in persisted)


# ---------------------------------------------------------------------------
# 15. scripts/generate_report.py renders dynamic corpus metrics
# ---------------------------------------------------------------------------
def test_generate_report_renders_dynamic_tables() -> None:
    tok = DomainTokenizer()
    sent = SentimentEngine(tok)
    records = [
        {
            "platform": "bobaedream",
            "post_title": "ICCU 결함 발생",
            "defect_topic": "충전",
            "raw_quote": "ICCU 폭탄 터져서 주행 중 셧다운",
            "target_vehicle": "Hyundai Ioniq 5",
            "category": "charging",
            "slang_terms": ["ICCU 폭탄"],
            "collected_at": "2026-02-01T00:00:00Z",
        },
        {
            "platform": "bobaedream",
            "post_title": "ICCU 리콜 후기",
            "defect_topic": "충전",
            "raw_quote": "ICCU 폭탄 또 터져서 견인",
            "target_vehicle": "Hyundai Ioniq 5",
            "category": "charging",
            "slang_terms": ["ICCU 폭탄"],
            "collected_at": "2025-05-01T00:00:00Z",
        },
    ]
    ranker = StatisticalRanker(records, tok, sent)
    agg = CrossAggregator(tok, sent)
    md = generate_report.generate_statistical_report_content(records, ranker, agg)
    assert "**합계 (Total Corpus)** | **2건**" in md
    assert "| **Hyundai / Kia / Genesis** | 2건 | 100.0%" in md
    assert "482회" not in md  # Old static hardcoded Top-30 count must not appear
    assert "180건" not in md  # Old static hardcoded contingency total must not appear


# ---------------------------------------------------------------------------
# 16. utils/http_client.py thread-local flags & thread-safe disk cache
# ---------------------------------------------------------------------------
def test_safe_http_client_thread_local_flags_and_concurrent_disk_cache(tmp_path: Path) -> None:
    cache_dir = tmp_path / "http_cache"
    client = SafeHttpClient(enable_jitter=False, enable_cache=True, cache_fallback=True, cache_dir=str(cache_dir))

    errors: list[Exception] = []
    results: dict[int, bool] = {}

    def worker(idx: int) -> None:
        try:
            url = f"https://example.com/item/{idx}"
            client.set_cached_response(url, 200, f"body-{idx}", f"body-{idx}".encode("utf-8"))
            cached = client.get_cached_response(url)
            if cached is not None:
                assert cached[1] == f"body-{idx}"
            client.last_response_from_cache = (idx % 2 == 0)
            client.last_response_truncated = (idx % 2 == 1)
            results[idx] = client.last_response_from_cache
            if idx == 3:
                client.clear_cache()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    for i in range(8):
        assert results[i] is (i % 2 == 0)
