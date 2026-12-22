"""Targeted regression tests for Phase 2 backend tracker & scripts remediation (2026-12-23)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

_WEB_ROOT = Path(__file__).resolve().parent.parent
if str(_WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(_WEB_ROOT))

from scripts import cross_aggregator, domain_tokenizer, mine_community_data, sentiment_engine, sync_defect_reports, validate_data
from tracker import atomic_writer, subsidy_baseline, subsidy_tracker


# ---------------------------------------------------------------------------
# 1. SubsidyTracker: FileLock + re-validation before quarantining cache
# ---------------------------------------------------------------------------


def test_subsidy_tracker_load_cached_payload_recovers_if_repaired_before_lock(tmp_path: Path) -> None:
    cache_path = tmp_path / "ev_subsidy_data.json"
    cache_path.write_text("{corrupt_json", encoding="utf-8")

    valid_dict = subsidy_baseline.build_initial_baseline().to_dict()
    valid_json = json.dumps(valid_dict, ensure_ascii=False)

    tr = subsidy_tracker.SubsidyTracker(
        cache_fallback_path=cache_path,
        validate_cache=True,
        quarantine_corrupted=True,
    )

    real_file_lock = atomic_writer.FileLock

    class _RepairingLock:
        def __init__(self, lock_path, *args, **kwargs):
            self._inner = real_file_lock(lock_path, *args, **kwargs)
            self.acquired = True

        def __enter__(self):
            ctx = self._inner.__enter__()
            self.acquired = getattr(ctx, "acquired", True)
            # Simulate a concurrent writer atomically replacing the corrupt file right before lock acquisition
            cache_path.write_text(valid_json, encoding="utf-8")
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return self._inner.__exit__(exc_type, exc_val, exc_tb)

    with patch.object(subsidy_tracker, "FileLock", _RepairingLock):
        loaded = tr.load_cached_payload(cache_path, validate=True, quarantine=True)

    assert loaded is not None
    assert len(loaded.regions) == 17
    assert cache_path.exists()
    assert list(tmp_path.glob("ev_subsidy_data.corrupt_*.json")) == []


def test_subsidy_tracker_skips_quarantine_when_file_lock_unacquired(tmp_path: Path) -> None:
    cache_path = tmp_path / "ev_subsidy_data.json"
    cache_path.write_text("{corrupt_json", encoding="utf-8")

    tr = subsidy_tracker.SubsidyTracker(
        cache_fallback_path=cache_path,
        validate_cache=True,
        quarantine_corrupted=True,
    )

    class _UnacquiredLock:
        def __init__(self, *args, **kwargs):
            self.acquired = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return False

    with patch.object(subsidy_tracker, "FileLock", _UnacquiredLock):
        loaded = tr.load_cached_payload(cache_path, validate=True, quarantine=True)

    assert loaded is None
    assert cache_path.exists()
    assert list(tmp_path.glob("ev_subsidy_data.corrupt_*.json")) == []


def test_subsidy_tracker_execute_tracking_cycle_revalidates_under_lock_before_quarantine(tmp_path: Path) -> None:
    cache_path = tmp_path / "ev_subsidy_data.json"
    # Initially write a payload with a valid-looking dict that fails execute_tracking_cycle policy_year check
    bad_payload = subsidy_baseline.build_initial_baseline()
    bad_payload.metadata.policy_year = 2025  # invalid policy_year -> fails post-load check in execute_tracking_cycle
    cache_path.write_text(json.dumps(bad_payload.to_dict(), ensure_ascii=False), encoding="utf-8")

    valid_json = json.dumps(subsidy_baseline.build_initial_baseline().to_dict(), ensure_ascii=False)
    tr = subsidy_tracker.SubsidyTracker(
        cache_fallback_path=cache_path,
        validate_cache=True,
        quarantine_corrupted=True,
    )

    real_file_lock = atomic_writer.FileLock

    class _RepairingLock:
        def __init__(self, lock_path, *args, **kwargs):
            self._inner = real_file_lock(lock_path, *args, **kwargs)
            self.acquired = True

        def __enter__(self):
            ctx = self._inner.__enter__()
            self.acquired = getattr(ctx, "acquired", True)
            cache_path.write_text(valid_json, encoding="utf-8")
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return self._inner.__exit__(exc_type, exc_val, exc_tb)

    with patch.object(tr, "load_cached_payload", return_value=bad_payload), patch.object(
        subsidy_tracker, "FileLock", _RepairingLock
    ):
        result_payload, is_fallback = tr.execute_tracking_cycle(mock_network_failure=True, quarantine_corrupted=True)

    assert is_fallback is True
    assert result_payload.metadata.policy_year == 2026
    assert cache_path.exists()
    assert list(tmp_path.glob("ev_subsidy_data.corrupt_*.json")) == []


# ---------------------------------------------------------------------------
# 2. CommunityDataMiningOrchestrator: URL+quote fallback dedup for keyed records
# ---------------------------------------------------------------------------


def test_mine_community_data_deduplicates_keyed_and_unkeyed_by_url_quote(tmp_path: Path) -> None:
    out_file = tmp_path / "compiled_complaints.json"
    orch = mine_community_data.CommunityDataMiningOrchestrator(
        min_delay=0.0,
        max_delay=0.0,
        output_path=str(out_file),
    )
    orch.sleep_polite = lambda: None  # type: ignore[method-assign]

    compiled_seed = [
        {
            "id": "TS_PK_001",
            "platform": "bobaedream",
            "post_url": "https://www.bobaedream.co.kr/view?code=national&No=555",
            "raw_quote": "비오는 날 수막현상 피쉬테일 너무 무섭습니다.",
        },
        # Minimal keyed mock without URL/quote must still coexist with other minimal keyed mocks
        {"id": "MINIMAL_001"},
    ]

    orch.bobae_scraper = type(
        "_StubBobae",
        (),
        {
            "search_board": staticmethod(lambda *a, **kw: [{"url": "https://www.bobaedream.co.kr/view?code=national&No=555"}]),
            "fetch_post_detail": staticmethod(lambda url: {"url": url}),
            "extract_complaint_records": staticmethod(
                lambda detail, board_name=None: [
                    {
                        "id": "BOBAE_DUP_999",
                        "platform": "bobaedream",
                        "post_url": "https://www.bobaedream.co.kr/view?code=national&No=555",
                        "raw_quote": "비오는 날 수막현상 피쉬테일 너무 무섭습니다.",
                    },
                    {
                        "id": "",
                        "platform": "bobaedream",
                        "post_url": "https://www.bobaedream.co.kr/view?code=national&No=555",
                        "raw_quote": "비오는 날 수막현상 피쉬테일 너무 무섭습니다.",
                    },
                    {"id": "MINIMAL_002"},
                ]
            ),
        },
    )()

    with patch.object(mine_community_data, "BOBAE_BOARDS", {"national": "국산차"}), patch.object(
        mine_community_data, "compile_database", return_value=compiled_seed
    ):
        res = orch.run_mining_pipeline(
            platforms=["bobaedream"],
            keywords=["BYD"],
            limit_per_target=5,
            dry_run=False,
        )

    ids = [r.get("id") for r in res]
    assert ids == ["TS_PK_001", "MINIMAL_001", "MINIMAL_002"]


# ---------------------------------------------------------------------------
# 3. CrossAggregator: aggregate_by_vehicle_model includes repair_as: 0
# ---------------------------------------------------------------------------


def test_cross_aggregator_vehicle_model_category_breakdown_includes_repair_as() -> None:
    agg = cross_aggregator.CrossAggregator()
    records = [
        {
            "platform": "bobaedream",
            "target_vehicle": "Tesla Model Y",
            "category": "parking",
            "raw_quote": "주차 센서 왜곡",
            "dsi_score": 6.0,
        },
        {
            "platform": "dcinside",
            "target_vehicle": "Hyundai Ioniq 5",
            "category": "repair_as",
            "raw_quote": "블루핸즈 부품 수급 3개월 대기",
            "dsi_score": 8.0,
        },
    ]
    veh_stats = agg.aggregate_by_vehicle_model(records)
    assert veh_stats["Tesla Model Y"]["category_breakdown"] == {
        "parking": 1,
        "charging": 0,
        "rain_driving": 0,
        "hill_climbing": 0,
        "repair_as": 0,
    }
    assert veh_stats["Hyundai Ioniq 5"]["category_breakdown"]["repair_as"] == 1


# ---------------------------------------------------------------------------
# 4, 5, 6. SentimentEngine & DomainTokenizer NLP fixes
# ---------------------------------------------------------------------------


def test_sentiment_engine_negated_spaceless_and_canonical_predicates() -> None:
    eng = sentiment_engine.SentimentEngine()

    for text in (
        "안 통신튕김",
        "전혀 통신튕김 없음",
        "안 배트맨타이어",
        "안 거북이모드",
        "안 팬텀브레이킹",
        "안 팬텀브레이킹됨",
    ):
        res = eng.classify(text)
        assert res.negation_flag is True, f"Expected negation_flag=True for {text!r}"
        assert res.polarity_score > 0.3, f"Expected POSITIVE polarity for {text!r}, got {res}"
        assert res.tier_label == "POSITIVE"

    res_park = eng.classify("안 지하주차장입차거부")
    assert res_park.negation_flag is True
    assert res_park.polarity_score == pytest.approx(0.765, abs=0.01)
    assert res_park.tier_label == "POSITIVE"


def test_domain_tokenizer_preserves_clause_delims_and_skips_punct_negation_unification() -> None:
    tok = domain_tokenizer.DomainTokenizer()
    eng = sentiment_engine.SentimentEngine(tok)

    for delim in ("!", "?", ";", ":"):
        text = f"절대 안{delim} 가성비 최고"
        assert delim in tok.normalize_text(text)
        res = eng.classify(text)
        assert res.polarity_score == pytest.approx(0.725, abs=0.01), f"Clause leak for {text!r}: {res}"
        assert res.tier_label == "POSITIVE"
        assert res.intensity_multiplier == pytest.approx(1.0, abs=0.01)

    for punct_neg in ("안. 최고", "안, 최고", "안! 최고", "안 ! 최고", "안 . 최고"):
        tokens = tok.tokenize(punct_neg)
        assert not any(t.get("category") == "negated_predicate" for t in tokens), (
            f"Unexpected negated_predicate across punctuation for {punct_neg!r}: {tokens}"
        )
        res = eng.classify(punct_neg)
        assert res.polarity_score >= 0.80, f"Unexpected polarity for {punct_neg!r}: {res}"
        assert res.tier_label == "POSITIVE"


# ---------------------------------------------------------------------------
# 7. validate_data: daily_reports schema & strict consistency checks
# ---------------------------------------------------------------------------


def _make_strict_project(root: Path, reports: list[dict], extra_top: dict | None = None, stats_override: dict | None = None) -> tuple[Path, Path, Path]:
    data_dir = root / "data"
    src_data = root / "ev-stealth-web" / "src" / "data"
    pub_data = root / "ev-stealth-web" / "public" / "data"
    for d in (data_dir, src_data, pub_data):
        d.mkdir(parents=True)

    slang = {f"term_{i}": {"meaning": "m"} for i in range(12)}
    complaints = [
        {
            "id": f"C-{i:03d}",
            "platform": ["bobaedream", "dcinside", "clien", "blind"][i % 4],
            "board_name": "board",
            "post_url": f"https://example.com/{i}",
            "post_title": f"title {i}",
            "target_vehicle": "Ioniq 5",
            "category": ["parking", "charging", "rain_driving", "hill_climbing"][i % 4],
            "defect_topic": f"topic {i}",
            "raw_quote": f"unique quote text number {i} for validation testing",
            "slang_terms": ["ICCU"],
            "severity": "functional_failure",
            "collected_at": "2026-12-23T00:00:00Z",
        }
        for i in range(32)
    ]
    sub_bytes = json.dumps(subsidy_baseline.build_initial_baseline().to_dict(), ensure_ascii=False).encode("utf-8")
    matrix_bytes = json.dumps(subsidy_tracker.build_comprehensive_models_matrix(), ensure_ascii=False).encode("utf-8")

    rep_payload = sync_defect_reports.build_canonical_payload(reports)
    if stats_override:
        rep_payload["statistics"].update(stats_override)
    if extra_top:
        rep_payload.update(extra_top)
    rep_bytes = json.dumps(rep_payload, ensure_ascii=False).encode("utf-8")
    extra_bytes = json.dumps({"items": [1]}).encode("utf-8")

    for d in (data_dir, src_data, pub_data):
        (d / "slang_dict.json").write_text(json.dumps(slang), encoding="utf-8")
        (d / "compiled_complaints.json").write_text(json.dumps(complaints), encoding="utf-8")
        (d / "ev_subsidy_data.json").write_bytes(sub_bytes)
        (d / "subsidy_depletion_data.json").write_bytes(sub_bytes)
        (d / "models_subsidy_matrix.json").write_bytes(matrix_bytes)
        (d / "daily_reports.json").write_bytes(rep_bytes)
        (d / "ev_recall_database.json").write_bytes(extra_bytes)
        (d / "ev_reliability_trends.json").write_bytes(extra_bytes)
        (d / "ev_depreciation_data.json").write_bytes(extra_bytes)

    return data_dir, src_data, pub_data


def test_validate_daily_reports_rejects_invalid_category_date_and_optional_bounds(tmp_path: Path) -> None:
    bad_report = {
        "id": "r-bad",
        "source": "dcinside",
        "url": "https://example.com/1",
        "title": "결함 테스트",
        "date": "2026-02-30",  # invalid calendar date
        "vehicle_model": "Ioniq 5",
        "defect_category": "INVALID_CAT",
        "defect_category_ko": "기타",
        "summary": "요약",
        "verbatim_quote": "인용",
        "slang_tags": [],
        "sentiment_score": 0.8,
        "negativity_score": 1.2,
        "sentiment_polarity": -1.5,
        "severity": "HIGH",
        "severity_index": 120.0,
        "dsi_breakdown": {"safety": 11.0, "functional": -0.5},
    }
    payload = {
        "generated_at": "2026-12-23T00:00:00Z",
        "pipeline_version": "1.0.0",
        "statistics": {
            "total_scraped": 1,
            "total_filtered_defects": 1,
            "avg_negativity_score": 0.8,
            "critical_defect_count": 0,
        },
        "reports": [bad_report],
    }
    rep_file = tmp_path / "daily_reports.json"
    rep_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    ok, errors, _ = validate_data.validate_daily_reports(rep_file)
    assert not ok
    assert any("Unknown defect_category" in e for e in errors)
    assert any("YYYY-MM-DD" in e for e in errors)
    assert any("negativity_score" in e for e in errors)
    assert any("sentiment_polarity" in e for e in errors)
    assert any("severity_index" in e for e in errors)
    assert any("dsi_breakdown['safety']" in e for e in errors)
    assert any("dsi_breakdown['functional']" in e for e in errors)

    # Optional fields set to None remain valid (matches legacy daily_reports.json records)
    valid_report = dict(bad_report)
    valid_report.update(
        {
            "date": "2026-12-23",
            "defect_category": "BATTERY_CHARGING",
            "negativity_score": None,
            "sentiment_polarity": None,
            "severity_index": None,
            "dsi_breakdown": None,
        }
    )
    payload["reports"] = [valid_report]
    rep_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    ok_valid, errs_valid, _ = validate_data.validate_daily_reports(rep_file)
    assert ok_valid, f"Expected None optional fields to pass, got: {errs_valid}"


def test_validate_all_datasets_strict_checks_avg_negativity_and_total_complaints_today(tmp_path: Path) -> None:
    base_reports = [
        {
            "id": "r1",
            "source": "bobaedream",
            "url": "https://www.bobaedream.co.kr/view?No=1",
            "title": "ICCU 결함",
            "date": "2026-12-23",
            "vehicle_model": "Ioniq 5",
            "defect_category": "BATTERY_CHARGING",
            "summary": "요약 1",
            "verbatim_quote": "인용 1",
            "sentiment_score": 0.9,
            "negativity_score": 0.9,
            "severity": "CRITICAL",
        },
        {
            "id": "r2",
            "source": "dcinside",
            "url": "https://gall.dcinside.com/board/view/?id=car_new1&no=2",
            "title": "단차 결함",
            "date": "2026-12-23",
            "vehicle_model": "EV6",
            "defect_category": "BUILD_QUALITY",
            "summary": "요약 2",
            "verbatim_quote": "인용 2",
            "sentiment_score": 0.5,
            "negativity_score": 0.5,
            "severity": "MEDIUM",
        },
    ]

    proj_ok = tmp_path / "proj_ok"
    _make_strict_project(proj_ok, base_reports)
    ok, errs, _ = validate_data.validate_all_datasets(proj_ok, strict=True)
    assert ok, f"Expected valid strict project to pass, got: {errs}"

    proj_bad = tmp_path / "proj_bad"
    _make_strict_project(
        proj_bad,
        base_reports,
        extra_top={"total_complaints_today": 99},
        stats_override={"avg_negativity_score": 0.1},
    )
    ok_bad, errs_bad, _ = validate_data.validate_all_datasets(proj_bad, strict=True)
    assert not ok_bad
    assert any("total_complaints_today" in e for e in errs_bad)
    assert any("avg_negativity_score" in e for e in errs_bad)
