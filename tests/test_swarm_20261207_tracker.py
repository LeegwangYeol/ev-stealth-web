"""Regression test suite for 2026-12-07 Backend-Tracker-Scripts audit remediation."""

from __future__ import annotations

import errno
import io
import json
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
from scripts import (
    domain_tokenizer,
    mine_community_data,
    sentiment_engine,
    statistical_ranker,
    sync_defect_reports as sdr,
    validate_data,
)
from tracker import (
    atomic_writer,
    subsidy_baseline,
    subsidy_tracker,
)


def _make_valid_report_item(rid: str = "rep-1", **overrides: object) -> dict:
    item = {
        "id": rid,
        "source": "bobaedream",
        "url": f"https://www.bobaedream.co.kr/view?code=national&No={rid}",
        "title": f"ICCU 결함 사례 {rid}",
        "date": "2026-12-07",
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


def test_atomic_writer_sanitizes_unpaired_utf16_surrogates(tmp_path: Path) -> None:
    bad_payload = {
        "key_\ud800": "value_\udfff_정상한글_🚗",
        "nested": ["ok", "\ud83d"],
    }
    sanitized = atomic_writer.sanitize_nan_inf(bad_payload)
    assert "\ud800" not in next(iter(sanitized.keys()))
    assert "\udfff" not in next(iter(sanitized.values()))
    assert "정상한글_🚗" in next(iter(sanitized.values()))
    assert "\ud83d" not in sanitized["nested"][1]

    json_target = tmp_path / "single.json"
    atomic_writer.atomic_write_json(bad_payload, json_target)
    loaded_single = json.loads(json_target.read_text(encoding="utf-8"))
    assert "정상한글_🚗" in next(iter(loaded_single.values()))

    multi_targets = [tmp_path / "m1.json", tmp_path / "m2.json"]
    atomic_writer.atomic_write_json_multiple(bad_payload, multi_targets)
    for mt in multi_targets:
        loaded_m = json.loads(mt.read_text(encoding="utf-8"))
        assert "정상한글_🚗" in next(iter(loaded_m.values()))

    text_target = tmp_path / "surrogate.txt"
    atomic_writer.atomic_write_text("hello_\ud800_한글", text_target)
    written_text = text_target.read_text(encoding="utf-8")
    assert "hello_" in written_text
    assert "_한글" in written_text
    assert "\ud800" not in written_text


def test_subsidy_baseline_and_tracker_return_isolated_threshold_copies() -> None:
    orig_max = subsidy_baseline.DEFAULT_ALERT_THRESHOLDS["HEALTHY"].max_percent
    orig_keys = set(subsidy_baseline.DEFAULT_ALERT_THRESHOLDS.keys())

    p1 = subsidy_baseline.build_initial_baseline()
    assert p1.alert_thresholds is not subsidy_baseline.DEFAULT_ALERT_THRESHOLDS
    p1.alert_thresholds["HEALTHY"].max_percent = 12.3
    p1.alert_thresholds["EXTRA"] = p1.alert_thresholds["HEALTHY"]

    assert subsidy_baseline.DEFAULT_ALERT_THRESHOLDS["HEALTHY"].max_percent == orig_max
    assert set(subsidy_baseline.DEFAULT_ALERT_THRESHOLDS.keys()) == orig_keys

    t_thresholds = subsidy_tracker.get_baseline_thresholds()
    assert t_thresholds is not subsidy_baseline.DEFAULT_ALERT_THRESHOLDS
    t_thresholds["HEALTHY"].max_percent = 99.9
    t_thresholds.pop("CRITICAL", None)

    assert subsidy_baseline.DEFAULT_ALERT_THRESHOLDS["HEALTHY"].max_percent == orig_max
    assert set(subsidy_baseline.DEFAULT_ALERT_THRESHOLDS.keys()) == orig_keys


def test_run_scraper_symlink_hardening_and_source_filtered_cache_fallback(tmp_path: Path) -> None:
    ext_dir = tmp_path / "ext"
    work_dir = tmp_path / "work"
    ext_dir.mkdir()
    work_dir.mkdir()

    src_real = work_dir / "src.json"
    valid_payload = sdr.build_canonical_payload([_make_valid_report_item("s1")])
    src_real.write_text(json.dumps(valid_payload), encoding="utf-8")

    ext_secret = ext_dir / "secret.json"
    ext_secret.write_text('{"secret": true}', encoding="utf-8")

    dest_link = work_dir / "dest_link.json"
    src_link = work_dir / "src_link.json"
    dangling_link = work_dir / "dangling_link.json"
    try:
        dest_link.symlink_to(ext_secret)
        src_link.symlink_to(src_real)
        dangling_link.symlink_to(ext_dir / "missing.json")
    except OSError:
        pytest.skip("Symlinks not supported in this environment")

    for bad_dest in (dest_link, dangling_link):
        with pytest.raises(OSError) as exc_dest:
            run_scraper._atomic_copy_file(src_real, bad_dest)
        assert exc_dest.value.errno == errno.ELOOP

    with pytest.raises(OSError) as exc_src:
        run_scraper._atomic_copy_file(src_link, work_dir / "normal_out.json")
    assert exc_src.value.errno == errno.ELOOP

    assert ext_secret.read_text(encoding="utf-8") == '{"secret": true}'
    assert run_scraper._is_valid_daily_report(src_link) is False

    # Zero-defect ScraperPipeline.run must not read or overwrite symlinked targets
    web_dir = tmp_path / "web"
    pub_dir = web_dir / "public" / "data"
    web_dir.mkdir(parents=True)
    pub_dir.mkdir(parents=True)
    (pub_dir / "daily_reports.json").write_text(json.dumps(valid_payload), encoding="utf-8")
    sym_web_target = web_dir / "daily_reports.json"
    sym_web_target.symlink_to(ext_secret)

    with run_scraper.ScraperPipeline(cache_fallback=False) as pipeline:
        pipeline.harvest = MagicMock(return_value=([], {"bobaedream": 0, "dcinside": 0}))
        with pytest.raises(OSError) as exc_run:
            pipeline.run(sources="all", limit=1, sync_web=True, web_dir=web_dir, dry_run=False)
        assert exc_run.value.errno == errno.ELOOP
    assert ext_secret.read_text(encoding="utf-8") == '{"secret": true}'

    # Source filter on cache fallback must NOT return dcinside posts for bobaedream-only request
    cache_dir = tmp_path / "cache"
    with run_scraper.ScraperPipeline(enable_cache=True, cache_fallback=True, cache_dir=str(cache_dir)) as pipeline:
        pipeline._save_harvest_cache([
            {
                "platform": "dcinside",
                "post_id": "dc-1",
                "url": "https://gall.dcinside.com/1",
                "title": "ICCU 결함",
                "content": "주행 중 셧다운",
            }
        ])
        with patch.object(pipeline, "harvest_bobaedream", return_value=[]), \
             patch.object(pipeline, "harvest_dcinside", return_value=[]), \
             patch.object(pipeline, "_load_seed_fallback", return_value=[]):
            posts, stats = pipeline.harvest(source_choice="bobaedream", limit=10)
            assert posts == []
            assert stats["dcinside"] == 0
            assert stats["bobaedream"] == 0


def test_run_tracker_symlink_skip_and_canonical_lock_coordination(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    ext_dir = tmp_path / "ext"
    (root_dir / "data").mkdir(parents=True)
    (root_dir / "ev-stealth-web" / "src" / "data").mkdir(parents=True)
    (root_dir / "ev-stealth-web" / "public" / "data").mkdir(parents=True)
    web_dir.mkdir(parents=True)
    ext_dir.mkdir()

    valid_payload = sdr.build_canonical_payload([_make_valid_report_item("heal-1")])
    (root_dir / "data" / "daily_reports.json").write_text(json.dumps(valid_payload), encoding="utf-8")

    ext_secret = ext_dir / "external.json"
    ext_secret.write_text(json.dumps(sdr.build_canonical_payload([_make_valid_report_item("ext-only")] * 5)), encoding="utf-8")

    sym_src_data = root_dir / "ev-stealth-web" / "src" / "data" / "daily_reports.json"
    try:
        sym_src_data.symlink_to(ext_secret)
    except OSError:
        pytest.skip("Symlinks not supported in this environment")

    repaired = run_tracker.auto_heal_mirrored_parity(root_dir)
    # Symlinked mirror must neither be selected as best_cand nor overwritten
    assert sym_src_data.is_symlink()
    assert json.loads(ext_secret.read_text(encoding="utf-8"))["reports"][0]["id"] == "ext-only"
    pub_repaired = json.loads((root_dir / "ev-stealth-web" / "public" / "data" / "daily_reports.json").read_text(encoding="utf-8"))
    assert len(pub_repaired["reports"]) == 1
    assert pub_repaired["reports"][0]["id"] == "heal-1"
    assert any("public/data/daily_reports.json" in r for r in repaired)

    # sync_defect_reports must skip symlink candidates before _evaluate_candidate and acquire per-target FileLocks
    sync_root = tmp_path / "sync_root"
    sync_web = tmp_path / "sync_web"
    sync_root.mkdir()
    sync_web.mkdir()
    (sync_root / "daily_reports.json").write_text(json.dumps(valid_payload), encoding="utf-8")
    sym_cand = sync_web / "daily_reports.json"
    sym_cand.symlink_to(ext_secret)

    acquired_locks: list[str] = []
    from tracker.atomic_writer import FileLock as RealFileLock, get_lock_path

    class RecordingFileLock(RealFileLock):
        def __enter__(self):
            acquired_locks.append(self.lock_path)
            return super().__enter__()

    with patch("tracker.atomic_writer.FileLock", RecordingFileLock):
        written = run_tracker.sync_defect_reports(root_dir=sync_root, web_dir=sync_web, dry_run=False)

    assert str(sym_cand) not in written
    assert sym_cand.is_symlink()
    assert str(get_lock_path(sync_root / "daily_reports.json").resolve()) in acquired_locks
    assert str(get_lock_path(sync_web / "daily_reports.json").resolve()) in acquired_locks


def test_validate_data_output_trailing_slash_directory(tmp_path: Path) -> None:
    target_dir = tmp_path / "new_report_dir"
    parsed = validate_data.parse_arguments(["--output", str(target_dir) + "/"])
    assert isinstance(parsed.output, str)
    assert parsed.output.endswith("/")

    # Build minimal valid project root for validate_data.main
    proj = tmp_path / "proj"
    data_d = proj / "data"
    src_d = proj / "src" / "data"
    pub_d = proj / "public" / "data"
    for d in (data_d, src_d, pub_d):
        d.mkdir(parents=True)

    complaints = [
        {
            "id": "C-1",
            "platform": "bobaedream",
            "board_name": "국산차",
            "post_url": "https://example.com/1",
            "post_title": "ICCU 결함",
            "target_vehicle": "Ioniq 5",
            "category": "charging",
            "defect_topic": "ICCU",
            "raw_quote": "고속도로 주행 중 ICCU 경고등 점등",
            "slang_terms": ["ICCU폭탄"],
            "severity": "critical",
        }
    ]
    slang = {"ICCU폭탄": {"category": "hyundai", "meaning": "ICCU 결함", "context": "주행", "example": "예시"}}
    sub_dict = subsidy_baseline.build_initial_baseline().to_dict()
    models_list = [
        {
            "model_id": "ioniq-5",
            "name_ko": "아이오닉 5",
            "manufacturer": "현대자동차",
            "battery_type": "NCM",
            "battery_capacity_kwh": 84.0,
            "rated_range_km": 485,
            "base_price_krw": 54000000,
            "price_subsidy_ratio": 1.0,
            "national_subsidy_krw": 6500000,
            "regional_subsidy_samples": {},
        }
    ]
    rep_dict = sdr.build_canonical_payload([_make_valid_report_item("v1")])

    for d in (data_d, src_d, pub_d):
        (d / "compiled_complaints.json").write_text(json.dumps(complaints, ensure_ascii=False), encoding="utf-8")
        (d / "slang_dict.json").write_text(json.dumps(slang, ensure_ascii=False), encoding="utf-8")
        (d / "ev_subsidy_data.json").write_text(json.dumps(sub_dict, ensure_ascii=False), encoding="utf-8")
        (d / "subsidy_depletion_data.json").write_text(json.dumps(sub_dict, ensure_ascii=False), encoding="utf-8")
        (d / "models_subsidy_matrix.json").write_text(json.dumps(models_list, ensure_ascii=False), encoding="utf-8")
        (d / "daily_reports.json").write_text(json.dumps(rep_dict, ensure_ascii=False), encoding="utf-8")

    rc = validate_data.main(["--root", str(proj), "--output", str(target_dir) + "/", "--format", "json"])
    assert rc in (0, 1)
    assert target_dir.is_dir()
    assert (target_dir / "validation_report.json").is_file()


def test_domain_tokenizer_word_boundary_and_affix_trie_lookup() -> None:
    tok = domain_tokenizer.DomainTokenizer()

    for intact in ("ASSERT", "SEALED", "i40", "iX1", "씰링"):
        tokens = tok.tokenize(intact)
        assert len(tokens) == 1, f"Expected single intact token for {intact!r}, got {tokens}"
        assert tokens[0]["raw"] == intact
        assert tokens[0]["is_domain"] is False

    # Affix-inflected domain words must hit post-strip_affixes Trie lookup
    for inflected in ("배트맨타이어가", "입차거부까지", "단차가", "ICCU에서"):
        tokens = tok.tokenize(inflected)
        assert len(tokens) == 1, f"Expected single domain token for {inflected!r}, got {tokens}"
        assert tokens[0]["is_domain"] is True
        assert tokens[0]["raw"] == inflected


def test_sentiment_engine_zero_pct_negation_leak_lexicon_and_multiplier() -> None:
    eng = sentiment_engine.SentimentEngine()

    # 1. Non-zero percentages ending in 0% must NOT trigger 0% safety rule
    for text in ("가성비 100% 만족합니다", "배터리 80% 충전 완료", "잔량 20% 남음", "10% 할인"):
        res = eng.classify(text)
        assert res.dsi_score == 0.0, f"Unexpected DSI for {text!r}: {res}"
        assert res.detected_complaints == []

    res_zero = eng.classify("고속도로에서 0% 셧다운")
    assert res_zero.dsi_breakdown["safety"] >= 8.5

    # 2. Negate flag must not leak across clauses/sentences; post-negators invert backward
    res_no_prob = eng.classify("문제 없음. 가성비 최고")
    assert res_no_prob.polarity_score > 0.3
    assert res_no_prob.tier_label == "POSITIVE"

    res_no_charge = eng.classify("충전 안 됨. 가성비 최고")
    assert res_no_charge.polarity_score > 0.3
    assert res_no_charge.tier_label == "POSITIVE"

    res_no_defect = eng.classify("결함 없음. 가성비 최고")
    assert res_no_defect.polarity_score > 0.3
    assert res_no_defect.tier_label == "POSITIVE"

    res_defect_none = eng.classify("결함 없음")
    assert res_defect_none.polarity_score > 0.3
    assert res_defect_none.negation_flag is True

    # 3. Spaceless & canonical defect terms match POLARITY_LEXICON
    for defect_term in (
        "배트맨타이어", "단차누수", "거북이모드", "열쓰로틀링", "팬텀브레이킹",
        "유령급제동", "차체털림", "환경부튕김", "세션튕김", "부품수급",
        "이중주차불가", "롤백덜컹", "하부부식", "지하주차장입차거부", "12V 방전",
    ):
        res_def = eng.classify(defect_term)
        assert res_def.polarity_score <= -0.5, f"Expected negative polarity for {defect_term!r}, got {res_def}"

    # 4. Applied intensifier reported in SentimentResult.intensity_multiplier
    res_int = eng.classify("진짜 최고... 완전 만족")
    assert res_int.intensity_multiplier == 1.5
    assert res_int.tier_label == "POSITIVE"


def test_statistical_ranker_sorting_no_fabrication_canonical_maps_and_byd_boundaries() -> None:
    # 1. Empty corpus must NOT fabricate positive raw_count or ccs_score
    empty_ranker = statistical_ranker.StatisticalRanker([])
    empty_top = empty_ranker.compute_top_keywords(top_n=5)
    assert len(empty_top) == 5
    assert all(row["raw_count"] == 0 and row["ccs_score"] == 0.0 and row["tfidf"] == 0.0 for row in empty_top)

    # 2. High-frequency late topic (#30 블레이드배터리 화재공포) ranks #1 even when top_n=5
    late_records = [
        {
            "id": f"late-{i}",
            "target_vehicle": "BYD Seal",
            "post_title": "블레이드배터리 열폭주",
            "defect_topic": "배터리 안전",
            "raw_quote": "블레이드배터리 자폭차 공포",
        }
        for i in range(6)
    ]
    late_ranker = statistical_ranker.StatisticalRanker(late_records)
    top5 = late_ranker.compute_top_keywords(top_n=5)
    assert [r["rank"] for r in top5] == [1, 2, 3, 4, 5]
    assert top5[0]["keyword"] == "블레이드배터리 화재공포"
    assert top5[0]["raw_count"] >= 6
    assert top5 == sorted(top5, key=lambda r: (r["ccs_score"], r["raw_count"]), reverse=True)

    # 3. Canonical stems in compute_brand_top_keywords use aligned weights/categories (not 1.2 / General Defect)
    assert statistical_ranker.DOMAIN_SEVERITY_MAP["순정 Atlas Batman OE 타이어"] == 2.5
    assert statistical_ranker.TERM_CATEGORY_MAP["순정 Atlas Batman OE 타이어"] == "Rainy Driving / Tire"
    assert statistical_ranker.DOMAIN_SEVERITY_MAP["지하주차장 입차 거부"] == 2.5
    assert statistical_ranker.TERM_CATEGORY_MAP["지하주차장 입차 거부"] == "Parking / Social"

    tok = domain_tokenizer.DomainTokenizer()
    # Force canonical stem without slang_dict override
    with patch.object(tok, "tokenize", return_value=[
        {"raw": "배트맨타이어", "stem": "순정 Atlas Batman OE 타이어", "category": "rain_driving_tires", "weight": 2.5, "is_domain": True},
        {"raw": "입차거부", "stem": "지하주차장 입차 거부", "category": "parking_social", "weight": 2.5, "is_domain": True},
    ]):
        brand_ranker = statistical_ranker.StatisticalRanker(
            [{"target_vehicle": "BYD Atto 3", "post_title": "타이어", "raw_quote": "배트맨타이어 입차거부", "defect_topic": "안전"}],
            tokenizer=tok,
        )
        byd_kws = brand_ranker.compute_brand_top_keywords(brand="byd", top_n=5)
        by_kw = {r["keyword"]: r for r in byd_kws}
        assert by_kw["순정 Atlas Batman OE 타이어"]["category"] == "Rainy Driving / Tire"
        assert by_kw["지하주차장 입차 거부"]["category"] == "Parking / Social"

    # 4. BYD brand matcher must not match 'weather seal', 'water seal', or 'sealing'
    seal_noise_records = [
        {"target_vehicle": "", "post_title": "weather seal leak", "raw_quote": "door weather seal and sealing issue", "defect_topic": "leak"},
        {"target_vehicle": "", "post_title": "water seal defect", "raw_quote": "trunk water seal peeling", "defect_topic": "leak"},
        {"target_vehicle": "", "post_title": "BYD Seal review", "raw_quote": "Seal 단차 문제", "defect_topic": "단차"},
    ]
    noise_ranker = statistical_ranker.StatisticalRanker(seal_noise_records)
    byd_only = noise_ranker.compute_brand_top_keywords(brand="byd", top_n=10)
    assert len(byd_only) > 0
    assert all("weather" not in r["representative_quote"] and "water seal" not in r["representative_quote"] for r in byd_only)


def test_mine_community_data_bobaedream_cafe_and_dry_run_output(tmp_path: Path) -> None:
    out_path = tmp_path / "compiled.json"
    orch = mine_community_data.CommunityDataMiningOrchestrator(
        min_delay=0.0,
        max_delay=0.0,
        output_path=str(out_path),
    )

    # Bobaedream: missing 'url' item ignored, duplicate URLs across keywords fetched only once
    orch.bobae_scraper.search_board = MagicMock(
        return_value=[
            {"title": "no-url"},
            {"url": "https://www.bobaedream.co.kr/view?code=national&No=100", "title": "BYD 결함"},
        ]
    )
    orch.bobae_scraper.fetch_post_detail = MagicMock(
        return_value={"url": "https://www.bobaedream.co.kr/view?code=national&No=100", "title": "BYD 결함", "body": "배트맨타이어 수막현상 발생합니다"}
    )
    orch.bobae_scraper.extract_complaint_records = MagicMock(return_value=[])

    # Cafe/Portal: 'raw_quote' dicts deduplicated and normalized (short quotes filtered out)
    dup_url = "https://www.ppomppu.co.kr/zboard/view.php?id=car&no=999"
    orch.cafe_miner.mine_pomppu = MagicMock(
        return_value=[
            {
                "platform": "pomppu",
                "url": dup_url,
                "post_title": "아토3 충전 튕김",
                "target_vehicle": "BYD Atto 3",
                "raw_quote": "환경부 급속 충전기 꽂으면 세션이 자꾸 튕겨서 불편합니다",
            },
            {
                "platform": "pomppu",
                "url": dup_url,
                "post_title": "아토3 충전 튕김",
                "target_vehicle": "BYD Atto 3",
                "raw_quote": "환경부 급속 충전기 꽂으면 세션이 자꾸 튕겨서 불편합니다",
            },
            {
                "platform": "pomppu",
                "url": "https://www.ppomppu.co.kr/zboard/view.php?id=car&no=998",
                "post_title": "짧음",
                "raw_quote": "짧다",
            },
        ]
    )
    orch.cafe_miner.mine_clien = MagicMock(return_value=[])

    with patch("scripts.mine_community_data.compile_database", return_value=[]):
        res = orch.run_mining_pipeline(
            platforms=["bobaedream", "cafe_portal"],
            keywords=["BYD", "아토3"],
            limit_per_target=5,
            dry_run=False,
        )

    assert orch.bobae_scraper.fetch_post_detail.call_count == 1
    assert len(res) == 1
    assert res[0]["post_url"] == dup_url

    # main() with --dry-run must NOT print 'Output saved to:'
    stdout_buf = io.StringIO()
    with patch.object(sys, "argv", ["mine_community_data.py", "--dry-run", "--platforms", "bobaedream", "--output", str(out_path)]), \
         patch("sys.stdout", stdout_buf):
        mine_community_data.main()
    assert "Output saved to:" not in stdout_buf.getvalue()
