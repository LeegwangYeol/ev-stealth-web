"""Regression test suite for 2026-12-05 tracker, scripts, and runner audit fixes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import errno
import json
import math
import os
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

import pytest

WEB_ROOT = Path(__file__).resolve().parent.parent
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import run_scraper
import run_tracker
from scripts import build_casebook, cross_aggregator, sync_defect_reports as sdr, validate_data
from tracker import (
    atomic_writer,
    defect_tracker,
    report_generator,
    subsidy_baseline,
    subsidy_models,
    subsidy_tracker,
)


def _make_valid_report_item(rid: str = "rep-1", **overrides: object) -> dict:
    item = {
        "id": rid,
        "source": "bobaedream",
        "url": f"https://www.bobaedream.co.kr/view?code=national&No={rid}",
        "title": f"ICCU 결함 사례 {rid}",
        "date": "2026-12-05",
        "vehicle_model": "Ioniq 5",
        "defect_category": "BATTERY_CHARGING",
        "defect_category_ko": "배터리/충전",
        "summary": "주행 중 출력 저하 발생",
        "verbatim_quote": "고속도로에서 경고등 점등",
        "slang_tags": ["ICCU폭탄"],
        "sentiment_score": 0.9,
        "negativity_score": 0.9,
        "sentiment_tier": "STRONGLY_NEGATIVE",
        "severity": "HIGH",
        "severity_index": 8.0,
    }
    item.update(overrides)
    return item


def test_atomic_writer_rejects_leaf_symlinks_but_allows_dir_symlinks(tmp_path: Path) -> None:
    external_dir = tmp_path / "external"
    external_dir.mkdir()
    external_file = external_dir / "secret.json"
    external_file.write_text('{"secret": true}', encoding="utf-8")

    work_dir = tmp_path / "work"
    work_dir.mkdir()

    live_link = work_dir / "live_link.json"
    dangling_link = work_dir / "dangling_link.json"
    dangling_target = external_dir / "missing.json"
    try:
        live_link.symlink_to(external_file)
        dangling_link.symlink_to(dangling_target)
    except OSError:
        pytest.skip("Symlinks not supported in this environment")

    for link_path in (live_link, dangling_link):
        with pytest.raises(OSError) as exc_json:
            atomic_writer.atomic_write_json({"overwrite": True}, link_path)
        assert exc_json.value.errno == errno.ELOOP

        with pytest.raises(OSError) as exc_text:
            atomic_writer.atomic_write_text("overwrite", link_path)
        assert exc_text.value.errno == errno.ELOOP

        with pytest.raises(OSError) as exc_multi:
            atomic_writer.atomic_write_json_multiple({"overwrite": True}, [link_path])
        assert exc_multi.value.errno == errno.ELOOP

        assert atomic_writer.quarantine_corrupted_file(link_path) is None

    assert external_file.read_text(encoding="utf-8") == '{"secret": true}'
    assert not dangling_target.exists()

    # Directory symlinks must still work normally
    real_sub = tmp_path / "real_sub"
    real_sub.mkdir()
    dir_link = tmp_path / "dir_link"
    dir_link.symlink_to(real_sub, target_is_directory=True)
    written = atomic_writer.atomic_write_json({"ok": 1}, dir_link / "ok.json")
    assert written == (real_sub / "ok.json").resolve()
    assert json.loads((real_sub / "ok.json").read_text(encoding="utf-8")) == {"ok": 1}


def test_defect_tracker_primary_load_quarantines_corrupted_and_skips_symlinks(tmp_path: Path) -> None:
    # 1. Corrupted reports_file on primary load (file_path=None) must be quarantined
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()

    bad_reports_file = tmp_path / "primary_bad.json"
    bad_reports_file.write_text("{truncated json", encoding="utf-8")
    dt_primary = defect_tracker.DefectTracker(
        root_data_dir=root_dir,
        web_data_dir=web_dir,
        reports_file=bad_reports_file,
    )
    loaded = dt_primary.load_full_report_data(quarantine_corrupted=True)
    assert loaded == {"reports": [], "statistics": {}}
    assert not bad_reports_file.exists()
    assert list(tmp_path.glob("primary_bad.corrupt_*.json"))

    # 2. Corrupted sole candidate daily_reports.json on primary load must be quarantined
    cand_bad = root_dir / "daily_reports.json"
    cand_bad.write_text('{"reports": "not-a-list"}', encoding="utf-8")
    dt_cand = defect_tracker.DefectTracker(root_data_dir=root_dir, web_data_dir=web_dir)
    assert dt_cand.load_full_report_data(quarantine_corrupted=True) == {"reports": [], "statistics": {}}
    assert not cand_bad.exists()
    assert list(root_dir.glob("daily_reports.corrupt_*.json"))

    # 3. Leaf symlink at daily_reports.json must never be read, quarantined, or overwritten
    ext_secret = tmp_path / "external_valid.json"
    ext_secret.write_text(json.dumps({"reports": [_make_valid_report_item("ext-1")]}), encoding="utf-8")
    symlink_root = root_dir / "daily_reports.json"
    try:
        symlink_root.symlink_to(ext_secret)
    except OSError:
        pytest.skip("Symlinks not supported in this environment")

    dt_sym = defect_tracker.DefectTracker(root_data_dir=root_dir, web_data_dir=web_dir)
    assert dt_sym.validate_report_file(symlink_root) is False
    assert dt_sym.load_full_report_data(file_path=symlink_root, quarantine_corrupted=True) == {
        "reports": [],
        "statistics": {},
    }
    assert ext_secret.exists()

    # Sync from valid web_dir must skip symlinked root_dir target without overwriting ext_secret
    web_valid = web_dir / "daily_reports.json"
    web_valid.write_text(json.dumps({"reports": [_make_valid_report_item("web-1")]}), encoding="utf-8")
    dt_sym.sync_defect_reports(quarantine_corrupted=True, dry_run=False)
    assert json.loads(ext_secret.read_text(encoding="utf-8"))["reports"][0]["id"] == "ext-1"
    assert symlink_root.is_symlink()


def test_subsidy_models_region_and_model_lookup_fixes() -> None:
    payload = subsidy_baseline.build_initial_baseline()

    province_queries = {
        "Chungcheongbuk Province": "KR-43",
        "Chungcheongnam Province": "KR-44",
        "Jeollabuk Province": "KR-45",
        "Jeollanam Province": "KR-46",
        "Gyeongsangbuk Province": "KR-47",
        "Gyeongsangnam Province": "KR-48",
        "강원자치도": "KR-42",
        "전북자치도": "KR-45",
        "제주자치도": "KR-49",
    }
    for q, expected_id in province_queries.items():
        reg = payload.get_region(q)
        assert reg is not None, f"Expected region match for {q!r}"
        assert reg.region_id == expected_id

    for generic in ("특별", "자치", "광역", "special", "metropolitan"):
        assert payload.get_region(generic) is None, f"Generic query {generic!r} should return None"

    # Underscore-normalized get_model and 1-char guard
    payload_custom = subsidy_models.SubsidyPayload(
        metadata=payload.metadata,
        nationwide_summary=payload.nationwide_summary,
        alert_thresholds=payload.alert_thresholds,
        regions=payload.regions,
        historical_depletion_trajectory=payload.historical_depletion_trajectory,
        popular_models_matrix=[
            subsidy_models.PopularModelEntry(
                model_id="ioniq-5-2026",
                name_ko="아이오닉 5",
                manufacturer="현대자동차",
                battery_type="NCM",
                battery_capacity_kwh=84.0,
                rated_range_km=485,
                base_price_krw=54_000_000,
                price_subsidy_ratio=1.0,
                national_subsidy_krw=6_500_000,
                regional_subsidy_samples={},
            ),
            subsidy_models.PopularModelEntry(
                model_id="kia_ev3_std",
                name_ko="기아 EV3",
                manufacturer="기아",
                battery_type="NCM",
                battery_capacity_kwh=58.3,
                rated_range_km=350,
                base_price_krw=42_000_000,
                price_subsidy_ratio=1.0,
                national_subsidy_krw=5_600_000,
                regional_subsidy_samples={},
            ),
        ],
    )
    assert payload_custom.get_model("ioniq_5").model_id == "ioniq-5-2026"
    assert payload_custom.get_model("kia-ev3").model_id == "kia_ev3_std"
    assert payload_custom.get_model("a") is None
    assert payload_custom.get_model("2") is None


def test_subsidy_tracker_load_cached_payload_defaults_and_ttl_resilience(tmp_path: Path) -> None:
    base_dict = subsidy_baseline.build_initial_baseline().to_dict()

    # 1. validate_cache=True is honored when validate=None in load_cached_payload()
    bad_year_dict = json.loads(json.dumps(base_dict))
    bad_year_dict["metadata"]["policy_year"] = 2024
    bad_year_cache = tmp_path / "bad_year.json"
    bad_year_cache.write_text(json.dumps(bad_year_dict), encoding="utf-8")

    tr_validate = subsidy_tracker.SubsidyTracker(
        cache_fallback_path=bad_year_cache,
        validate_cache=True,
        quarantine_corrupted=False,
    )
    assert tr_validate.load_cached_payload() is None

    # 2. Missing or unparseable generated_at under active TTL returns None WITHOUT quarantining
    for bad_gen in ("", "not-a-timestamp"):
        no_gen_dict = json.loads(json.dumps(base_dict))
        no_gen_dict["metadata"]["generated_at"] = bad_gen
        no_gen_cache = tmp_path / f"no_gen_{len(bad_gen)}.json"
        no_gen_cache.write_text(json.dumps(no_gen_dict), encoding="utf-8")

        tr_ttl = subsidy_tracker.SubsidyTracker(
            cache_fallback_path=no_gen_cache,
            validate_cache=True,
            quarantine_corrupted=True,
            cache_max_age_seconds=60.0,
        )
        assert tr_ttl.load_cached_payload() is None
        assert no_gen_cache.exists(), "Valid schema cache missing generated_at must not be quarantined on TTL check"

    # 3. Invalid/negative max_age_seconds must NOT bypass configured self.cache_max_age_seconds
    stale_dict = json.loads(json.dumps(base_dict))
    stale_dict["metadata"]["generated_at"] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    stale_cache = tmp_path / "stale_cache.json"
    stale_cache.write_text(json.dumps(stale_dict), encoding="utf-8")

    tr_stale = subsidy_tracker.SubsidyTracker(
        cache_fallback_path=stale_cache,
        validate_cache=True,
        quarantine_corrupted=True,
        cache_max_age_seconds=60.0,
    )
    assert tr_stale.load_cached_payload(max_age_seconds=-1.0) is None
    assert tr_stale.load_cached_payload(max_age_seconds="bad") is None  # type: ignore[arg-type]
    assert tr_stale.load_cached_payload(max_age_seconds=True) is None  # type: ignore[arg-type]
    assert stale_cache.exists()


def test_run_scraper_zero_defect_ranking_and_cli_flag_edge_cases(tmp_path: Path) -> None:
    # 1. Zero-defect branch picks richer mirror (highest rep_count, mtime) instead of first 1-report mirror
    web_dir = tmp_path / "web"
    pub_dir = web_dir / "public" / "data"
    web_dir.mkdir(parents=True)
    pub_dir.mkdir(parents=True)

    stale_mirror = web_dir / "daily_reports.json"
    rich_mirror = pub_dir / "daily_reports.json"
    stale_payload = sdr.build_canonical_payload([_make_valid_report_item("old-1")])
    rich_payload = sdr.build_canonical_payload([
        _make_valid_report_item("rich-1"),
        _make_valid_report_item("rich-2"),
        _make_valid_report_item("rich-3"),
    ])
    stale_mirror.write_text(json.dumps(stale_payload), encoding="utf-8")
    rich_mirror.write_text(json.dumps(rich_payload), encoding="utf-8")

    with run_scraper.ScraperPipeline(cache_fallback=False) as pipeline:
        pipeline.harvest = MagicMock(return_value=([], {"bobaedream": 0, "dcinside": 0}))
        pipeline.run(sources="all", limit=1, sync_web=True, web_dir=web_dir, dry_run=False)

    replicated = json.loads(stale_mirror.read_text(encoding="utf-8"))
    assert len(replicated["reports"]) == 3

    # 2. --web-dir "" / "." disables env var fallback and whitespace --output falls back to --output-path
    out_file = tmp_path / "explicit_out.json"
    with patch.dict(os.environ, {"EV_SCRAPER_WEB_DIR": str(tmp_path / "env_web")}):
        with patch.object(run_scraper.ScraperPipeline, "run", return_value={"total_scraped": 0, "total_filtered_defects": 0, "written_paths": [], "preserved_paths": []}) as mock_run:
            rc1 = run_scraper.main(["--web-dir", "", "--sync-web", "--dry-run", "--output", "   ", "--output-path", str(out_file)])
            assert rc1 == 0
            kwargs1 = mock_run.call_args.kwargs
            assert kwargs1["output_path"] == str(out_file)
            assert kwargs1["web_dir"] == ""

    # Confirm ScraperPipeline.run(web_dir="") does not resolve EV_SCRAPER_WEB_DIR
    env_web = tmp_path / "env_web"
    with patch.dict(os.environ, {"EV_SCRAPER_WEB_DIR": str(env_web)}):
        with run_scraper.ScraperPipeline(cache_fallback=False) as pipeline:
            pipeline.harvest = MagicMock(return_value=([], {"bobaedream": 0, "dcinside": 0}))
            summary = pipeline.run(sources="all", limit=1, sync_web=True, web_dir="", dry_run=True)
        resolved = {Path(p).resolve() for p in summary["target_paths"]}
        assert (env_web / "daily_reports.json").resolve() not in resolved


def test_run_tracker_sync_defect_reports_skips_leaf_symlinks(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    ext_dir = tmp_path / "ext"
    root_dir.mkdir()
    web_dir.mkdir()
    ext_dir.mkdir()

    src = root_dir / "daily_reports.json"
    src.write_text(json.dumps(sdr.build_canonical_payload([_make_valid_report_item("rt-1")])), encoding="utf-8")

    ext_file = ext_dir / "secret.json"
    ext_file.write_text('{"reports": []}', encoding="utf-8")
    dst_link = web_dir / "daily_reports.json"
    try:
        dst_link.symlink_to(ext_file)
    except OSError:
        pytest.skip("Symlinks not supported in this environment")

    written = run_tracker.sync_defect_reports(root_dir=root_dir, web_dir=web_dir, dry_run=False)
    assert str(dst_link) not in written
    assert ext_file.read_text(encoding="utf-8") == '{"reports": []}'
    assert dst_link.is_symlink()


def test_report_generator_statistical_and_briefing_fixes() -> None:
    rg = report_generator.ReportGenerator()

    briefing = rg.generate_defect_briefing(
        {
            "generated_at": "2026-12-05T00:00:00Z",
            "statistics": {},
            "reports": [
                {"vehicle_brand": "Brand7", "defect_category": "CAT", "defect_topic": f"sev7-{i}", "severity_index": 7.0, "sentiment_score": 0.8}
                for i in range(6)
            ] + [
                {"vehicle_brand": "Brand10", "defect_category": "CAT", "defect_topic": "sev10-critical", "severity_index": 10.0, "sentiment_score": 1.0}
            ],
        }
    )
    assert "0.83 / 1.00" in briefing
    assert "sev10-critical" in briefing

    stat_md = rg.generate_statistical_report(
        [
            {"manufacturer": "현대자동차", "platform": "bobaedream", "category": "charging", "severity": "CRITICAL"},
            {"target_vehicle": "Tesla Model Y", "platform": "dcinside", "category": "parking", "severity": "HIGH"},
        ]
    )
    assert "| 현대자동차 | 1 | 50.0% |" in stat_md
    assert "| Tesla Model Y | 1 | 50.0% |" in stat_md
    assert "8.50 / 10.00" in stat_md

    stat_fallback = rg.generate_statistical_report([], summary_stats={"avg_dsi": 6.25})
    assert "6.25 / 10.00" in stat_fallback


def test_validate_data_and_sync_defect_reports_fixes(tmp_path: Path) -> None:
    # 1. validate_daily_reports requires slang_tags as list[str]
    for bad_item in (
        {k: v for k, v in _make_valid_report_item("m1").items() if k != "slang_tags"},
        _make_valid_report_item("m2", slang_tags=None),
        _make_valid_report_item("m3", slang_tags="ICCU폭탄"),
        _make_valid_report_item("m4", slang_tags=["ok", 123]),
    ):
        p = tmp_path / f"bad_{bad_item['id']}.json"
        payload = sdr.build_canonical_payload([_make_valid_report_item("seed")])
        payload["reports"] = [bad_item]
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        ok, errs, _ = validate_data.validate_daily_reports(p)
        assert not ok
        assert any("slang_tags" in e for e in errs)

    # 2. merge_report_records derives missing date from created_at and updates sentiment_tier
    merged = sdr.merge_report_records(
        {
            "id": "r-1",
            "date": "",
            "created_at": "2026-11-01T00:00:00Z",
            "negativity_score": 0.45,
            "sentiment_score": 0.45,
            "sentiment_tier": "NEUTRAL",
        },
        {
            "id": "r-1",
            "created_at": "2026-12-05T12:00:00Z",
            "negativity_score": 0.92,
        },
    )
    assert merged["date"] == "2026-12-05"
    assert merged["sentiment_tier"] == "STRONGLY_NEGATIVE"

    norm = sdr.normalize_report_item(
        _make_valid_report_item("n1", negativity_score=0.95, sentiment_score=0.95, sentiment_tier="POSITIVE")
    )
    assert norm["sentiment_tier"] == "STRONGLY_NEGATIVE"

    # 3. dedup_only=True writes only primary_source and does not propagate to web_dir
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()
    root_file = root_dir / "daily_reports.json"
    web_file = web_dir / "daily_reports.json"
    dup_payload = sdr.build_canonical_payload([_make_valid_report_item("dup-1")])
    dup_payload["reports"].append(_make_valid_report_item("dup-1"))
    root_file.write_text(json.dumps(dup_payload, ensure_ascii=False), encoding="utf-8")

    written_dedup = sdr.sync_defect_reports(root_dir=root_dir, web_dir=web_dir, dedup_only=True)
    assert written_dedup == [str(root_file)]
    assert not web_file.exists()
    assert len(json.loads(root_file.read_text(encoding="utf-8"))["reports"]) == 1

    # 4. --check-only validates additional_paths, schema, duplicates, and SHA-256 parity
    valid_payload = sdr.build_canonical_payload([_make_valid_report_item("chk-1")])
    root_file.write_text(json.dumps(valid_payload, ensure_ascii=False), encoding="utf-8")
    web_file.write_text(json.dumps(valid_payload, ensure_ascii=False, indent=4), encoding="utf-8")
    # Different formatting -> SHA-256 parity mismatch -> exit code 1
    assert sdr.main(["--check-only", "--root-dir", str(root_dir), "--web-dir", str(web_dir)]) == 1

    # Identical bytes -> exit code 0
    web_file.write_bytes(root_file.read_bytes())
    assert sdr.main(["--check-only", "--root-dir", str(root_dir), "--web-dir", str(web_dir)]) == 0


def test_build_casebook_and_cross_aggregator_fixes(tmp_path: Path) -> None:
    complaints = [
        {
            "id": "   ",
            "category": "repair_as",
            "target_vehicle": "Tesla Model Y",
            "platform": "bobaedream",
            "board_name": "수입차",
            "post_url": "https://example.com/1",
            "post_title": "기가캐스팅",
            "defect_topic": "수리비",
            "raw_quote": "수리비 폭탄",
            "slang_terms": ["기가캐스팅 전손"],
            "severity": "critical",
        }
    ]
    data_p = tmp_path / "complaints.json"
    slang_p = tmp_path / "slang.json"
    out_p = tmp_path / "CASEBOOK.md"
    data_p.write_text(json.dumps(complaints, ensure_ascii=False), encoding="utf-8")
    slang_p.write_text(json.dumps({"기가캐스팅 전손": {"category": "tesla", "meaning": "전손", "context": "수리", "example": "예시"}}, ensure_ascii=False), encoding="utf-8")

    build_casebook.build_casebook(data_p, slang_p, out_p)
    md = out_p.read_text(encoding="utf-8")
    assert "## 7. 카테고리 5:" in md
    assert "## 8. 출처 및 검증 링크 색인" in md
    assert "### 8.1 플랫폼별" in md
    assert "총 1개 도메인 전문 은어" in md
    assert "총 수록 사례**: 1건" in md
    assert "수리/AS 1건" in md
    assert "Case-UNKNOWN_1" in md
    assert "1개 은어 용어" in md

    # CrossAggregator blank-field contingency parity and overflow guards
    agg = cross_aggregator.CrossAggregator()
    records = [
        {"platform": "  ", "category": None, "sentiment_tier": "", "target_vehicle": "Tesla Model 3", "dsi_score": 1e308},
        {"platform": None, "category": "   ", "sentiment_tier": None, "target_vehicle": "Tesla Model 3", "dsi_score": 1e308},
    ]
    res = agg.analyze(records)
    assert math.isfinite(res["brands"]["Tesla"]["mean_dsi"])
    assert math.isfinite(res["platforms"]["unknown"]["mean_dsi"])
    assert math.isfinite(res["vehicles"]["Tesla Model 3"]["mean_dsi"])
    assert math.isfinite(res["temporal"]["2026"]["mean_dsi"])

    for matrix_name in ("platform_sentiment", "category_segment", "brand_category", "brand_sentiment"):
        matrix = res["contingency"][matrix_name]["matrix"]
        assert sum(sum(row) for row in matrix) == 2

    chi2, dof, _p_val = agg.compute_chi_square([[1e200, 2e200], [2e200, 1e200]])
    assert dof == 1
    assert math.isfinite(chi2)
    assert chi2 > 0.0
