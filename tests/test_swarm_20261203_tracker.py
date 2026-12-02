"""Regression test suite for 2026-12-03 tracker, runner, and scripts audit fixes."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import hashlib
import importlib
import json
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import run_scraper
from scripts import (
    build_casebook,
    cross_aggregator,
    sentiment_engine,
    statistical_ranker,
    sync_defect_reports,
    validate_data,
)
from tracker import report_generator, subsidy_baseline, subsidy_models, subsidy_tracker


def test_report_generator_defect_briefing_overflow_safe_negativity() -> None:
    rg = report_generator.ReportGenerator()
    md = rg.generate_defect_briefing(
        {
            "generated_at": "2026-12-03T00:00:00Z",
            "statistics": {"critical_defect_count": 0},
            "reports": [
                {"negativity_score": 1e308, "defect_category": "BUILD_QUALITY", "severity_index": 3.0},
                {"negativity_score": 1e308, "defect_category": "BUILD_QUALITY", "severity_index": 3.0},
            ],
        }
    )
    assert "inf / 1.00" not in md
    assert "nan" not in md.lower()

    md_neg_zero = rg.generate_defect_briefing(
        {
            "generated_at": "2026-12-03T00:00:00Z",
            "statistics": {"avg_negativity_score": -0.0, "critical_defect_count": 0},
            "reports": [],
        }
    )
    assert "-0.00 / 1.00" not in md_neg_zero
    assert "0.00 / 1.00" in md_neg_zero


def test_subsidy_payload_get_region_english_suffix_queries() -> None:
    payload = subsidy_baseline.build_initial_baseline()
    assert payload.get_region("gyeonggi-do") is not None
    assert payload.get_region("gyeonggi-do").iso_code == "KR-41"
    assert payload.get_region("gangwon-do") is not None
    assert payload.get_region("gangwon-do").iso_code == "KR-42"
    assert payload.get_region("jeju-do") is not None
    assert payload.get_region("jeju-do").iso_code == "KR-49"
    assert payload.get_region("Seoul City") is not None
    assert payload.get_region("Seoul City").iso_code == "KR-11"
    assert payload.get_region("Gyeonggi Province") is not None
    assert payload.get_region("Gyeonggi Province").iso_code == "KR-41"


def test_decimal_precision_rate_and_velocity() -> None:
    assert subsidy_tracker.calculate_depletion_rate(3, 2000) == 0.2
    assert subsidy_tracker.calculate_depletion_rate(Decimal(3), Decimal(2000)) == 0.2
    assert subsidy_tracker.calculate_depletion_rate("3", "2000") == 0.2
    assert subsidy_tracker.calculate_depletion_rate(1, 2000) == 0.0

    assert subsidy_models._safe_rate_percent(3, 2000) == 0.2
    assert subsidy_models._safe_rate_percent(Decimal(3), Decimal(2000)) == 0.2
    assert subsidy_models._safe_rate_percent("3", "2000") == 0.2
    assert subsidy_models._safe_rate_percent(1, 2000) == 0.0

    assert subsidy_tracker.calculate_depletion_velocity(0, 15, 1000) == 0.02
    assert subsidy_tracker.calculate_depletion_velocity(0, 5, 1000) == 0.0

    with localcontext() as ctx:
        ctx.prec = 34
        for n in range(1, 201):
            expected = float(((Decimal(n) / Decimal(2000)) * Decimal(100)).quantize(Decimal("0.1"), rounding=ROUND_HALF_EVEN))
            assert subsidy_tracker.calculate_depletion_rate(n, 2000) == expected
            assert subsidy_tracker.calculate_depletion_rate(Decimal(n), Decimal(2000)) == expected
            assert subsidy_models._safe_rate_percent(n, 2000) == expected


def test_sync_defect_reports_normalizes_required_url_and_quote_and_validates(tmp_path: Path) -> None:
    norm = sync_defect_reports.normalize_report_item(
        {
            "id": "norm-1",
            "source": "dcinside",
            "date": "2026-12-03",
            "title": "충전 오류",
            "vehicle_model": "Ioniq 5",
            "defect_category": "BATTERY_CHARGING",
            "severity": "HIGH",
            "sentiment_score": 0.8,
            "slang_tags": [],
        }
    )
    assert norm["url"] == ""
    assert norm["verbatim_quote"] == ""

    payload = sync_defect_reports.build_canonical_payload([norm])
    rep_file = tmp_path / "daily_reports.json"
    rep_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    ok, errors, _ = validate_data.validate_daily_reports(rep_file)
    assert ok, f"Unexpected validation errors: {errors}"


def test_sync_defect_reports_aborts_on_lock_timeout(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()

    src_file = root_dir / "daily_reports.json"
    src_file.write_text("CORRUPTED_NOT_JSON", encoding="utf-8")

    fake_lock = MagicMock()
    fake_lock.acquired = False
    fake_lock.__enter__.return_value = fake_lock
    fake_lock.__exit__.return_value = False

    with patch.object(sync_defect_reports, "FileLock", return_value=fake_lock):
        with pytest.raises(TimeoutError):
            sync_defect_reports.sync_defect_reports(root_dir=root_dir, web_dir=web_dir, dry_run=False)

    assert src_file.exists(), "Corrupted file must not be quarantined when lock acquisition times out"
    assert not (web_dir / "daily_reports.json").exists()


def test_validate_data_parity_skips_repair_on_lock_timeout(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    root_dir.mkdir()
    web_dir.mkdir()

    (root_dir / "daily_reports.json").write_text(json.dumps({"reports": [{"id": "1"}]}), encoding="utf-8")

    fake_lock = MagicMock()
    fake_lock.acquired = False
    fake_lock.__enter__.return_value = fake_lock
    fake_lock.__exit__.return_value = False

    with patch("tracker.atomic_writer.FileLock", return_value=fake_lock):
        ok, errors, _ = validate_data.validate_data_parity(
            root_dir=root_dir,
            web_src_dir=web_dir,
            target_files=["daily_reports.json"],
            repair=True,
        )

    assert not ok
    assert any("lock" in e.lower() for e in errors)
    assert not (web_dir / "daily_reports.json").exists()


def test_validate_subsidy_data_rejects_null_fields_and_zero_price_ratio(tmp_path: Path) -> None:
    payload = subsidy_baseline.build_initial_baseline().to_dict()
    payload["alert_thresholds"]["HEALTHY"]["min_percent"] = None
    payload["alert_thresholds"]["HEALTHY"]["severity"] = None
    payload["nationwide_summary"]["total_announced_units"] = None
    payload["regions"][0]["categories"]["passenger"]["status"] = None
    payload["popular_models_matrix"][0]["base_price_krw"] = 0
    payload["popular_models_matrix"][0]["price_subsidy_ratio"] = 1.0

    f = tmp_path / "ev_subsidy_data.json"
    f.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    ok, errors, _ = validate_data.validate_subsidy_data(f)
    assert not ok
    assert any("min_percent" in e for e in errors)
    assert any("severity" in e for e in errors)
    assert any("total_announced_units" in e for e in errors)
    assert any("unknown status 'None'" in e for e in errors)
    assert any("price <=0" in e for e in errors)

    # Also verify validate_models_matrix expects ratio == 0.0 for base_price_krw <= 0
    models_data = payload["popular_models_matrix"]
    while len(models_data) < 15:
        clone = dict(models_data[-1])
        clone["model_id"] = f"extra_{len(models_data)}"
        models_data.append(clone)
    for m in models_data:
        m.setdefault("manufacturer", "Test")
        m.setdefault("battery_type", "LFP")
        m.setdefault("battery_capacity_kwh", 60.0)
        m.setdefault("rated_range_km", 400)
    models_data[0]["base_price_krw"] = 0
    models_data[0]["price_subsidy_ratio"] = 1.0
    mf = tmp_path / "models_subsidy_matrix.json"
    mf.write_text(json.dumps(models_data, ensure_ascii=False), encoding="utf-8")
    m_ok, m_errors, _ = validate_data.validate_models_matrix(mf)
    assert not m_ok
    assert any("Price <= 0" in e for e in m_errors)

    models_data[0]["price_subsidy_ratio"] = 0.0
    mf.write_text(json.dumps(models_data, ensure_ascii=False), encoding="utf-8")
    m_ok2, m_errors2, _ = validate_data.validate_models_matrix(mf)
    assert m_ok2, f"Unexpected errors when 0-price ratio is 0.0: {m_errors2}"


def test_run_scraper_zero_defects_restores_parity_over_empty_shell(tmp_path: Path) -> None:
    mirror_a = tmp_path / "a" / "daily_reports.json"
    mirror_b = tmp_path / "b" / "daily_reports.json"
    mirror_c = tmp_path / "c" / "daily_reports.json"
    for p in (mirror_a, mirror_b, mirror_c):
        p.parent.mkdir(parents=True, exist_ok=True)

    # mirror_a is an empty valid shell; mirror_b has authentic report
    mirror_a.write_text(json.dumps({"generated_at": "2026-12-01T00:00:00Z", "reports": []}), encoding="utf-8")
    mirror_b.write_text(
        json.dumps({"generated_at": "2026-12-02T00:00:00Z", "reports": [{"id": "rep-1", "title": "ICCU"}]}),
        encoding="utf-8",
    )
    mirror_c.write_text(json.dumps({"generated_at": "2026-12-01T00:00:00Z", "reports": []}), encoding="utf-8")

    rs_mod = sys.modules[run_scraper.ScraperPipeline.run.__module__]
    isolated_repo = tmp_path / "isolated_repo"
    isolated_repo.mkdir(parents=True, exist_ok=True)
    with run_scraper.ScraperPipeline(cache_fallback=False) as pipeline:
        pipeline.harvest = MagicMock(return_value=([], {"bobaedream": 0, "dcinside": 0}))
        with (
            patch.object(rs_mod, "REPO_ROOT", isolated_repo),
            patch.object(rs_mod, "DEFAULT_OUTPUT_PATH", str(mirror_b)),
            patch.object(rs_mod, "_resolve_web_reports_path", return_value=mirror_a),
            patch.object(rs_mod, "_resolve_root_reports_path", return_value=mirror_b),
            patch.object(rs_mod, "_resolve_public_reports_path", return_value=mirror_c),
        ):
            pipeline.run(sources="all", limit=1, output_path=str(mirror_a), sync_web=True, dry_run=False)

    hashes = {hashlib.sha256(p.read_bytes()).hexdigest() for p in (mirror_a, mirror_b, mirror_c)}
    assert len(hashes) == 1, "All three mirrors must have byte-for-byte parity"
    assert len(json.loads(mirror_a.read_text(encoding="utf-8"))["reports"]) == 1


def test_build_casebook_includes_repair_as_and_full_totals(tmp_path: Path) -> None:
    complaints = [
        {
            "id": "CT_01",
            "category": "repair_as",
            "target_vehicle": "Tesla Cybertruck",
            "platform": "bobaedream",
            "board_name": "수입차게시판",
            "post_url": "https://example.com/1",
            "post_title": "기가캐스팅 수리비",
            "defect_topic": "수리비 전손",
            "raw_quote": "기가캐스팅 전손 처리",
            "slang_terms": ["전손 폭탄"],
            "severity": "critical",
        }
    ]
    data_p = tmp_path / "complaints.json"
    slang_p = tmp_path / "slang.json"
    out_p = tmp_path / "CASEBOOK.md"
    data_p.write_text(json.dumps(complaints, ensure_ascii=False), encoding="utf-8")
    slang_p.write_text(json.dumps({}, ensure_ascii=False), encoding="utf-8")

    build_casebook.build_casebook(data_p, slang_p, out_p)
    md = out_p.read_text(encoding="utf-8")
    assert "CT_01" in md
    assert "repair_as" in md
    assert "| **Tesla Cybertruck** | 0건 | 0건 | 0건 | 0건 | 1건 | **1건** |" in md


def test_build_full_database_safe_import_and_main(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import scripts.build_full_database as bfd

    importlib.reload(bfd)
    captured = capsys.readouterr()
    assert captured.out == ""

    out_json = tmp_path / "compiled.json"
    rc = bfd.main(output_path=str(out_json))
    assert rc == 0
    assert out_json.is_file()
    records = json.loads(out_json.read_text(encoding="utf-8"))
    assert len(records) == 264


def test_cross_aggregator_brand_and_contingency_all_264_records() -> None:
    data_path = PROJECT_ROOT / "data" / "compiled_complaints.json"
    records = json.loads(data_path.read_text(encoding="utf-8"))
    agg = cross_aggregator.CrossAggregator()
    res = agg.analyze(records)

    assert sum(v["total_cases"] for v in res["brands"].values()) == 264
    for matrix_key in ("platform_sentiment", "category_segment", "brand_category", "brand_sentiment"):
        matrix = res["contingency"][matrix_key]["matrix"]
        assert sum(sum(row) for row in matrix) == 264

    # Verify targeted edge cases that previously misclassified
    edge_samples = [
        ({"target_vehicle": "Hyundai Porter II Electric", "raw_quote": "테슬라 비교"}, "Hyundai_Kia_Genesis"),
        ({"target_vehicle": "Kia EV3", "raw_quote": "BYD 비교"}, "Hyundai_Kia_Genesis"),
        ({"target_vehicle": "Kia Bongo III EV", "raw_quote": "충전 불량"}, "Hyundai_Kia_Genesis"),
        ({"target_vehicle": "Chevrolet Equinox EV", "raw_quote": "충전 지연"}, "Global_Imports"),
        ({"target_vehicle": "Chevrolet Bolt EUV", "raw_quote": "아이오닉5와 비교"}, "Global_Imports"),
        ({"target_vehicle": "DFSK Masada 2-Van", "raw_quote": "12볼트 방전"}, "BYD_Chinese"),
        ({"target_vehicle": "BYD Seal", "raw_quote": "테슬라 모델3보다 무거움 matrix"}, "BYD_Chinese"),
    ]
    for rec, expected_family in edge_samples:
        assert cross_aggregator._classify_brand_family(rec) == expected_family


def test_sentiment_engine_negated_predicate_and_spaced_dsi() -> None:
    eng = sentiment_engine.SentimentEngine()

    res_not_rec = eng.classify("안 추천합니다")
    assert res_not_rec.polarity_score < -0.3
    assert res_not_rec.tier_label == "NEGATIVE"
    assert res_not_rec.negation_flag is True

    res_not_anx = eng.classify("전혀 불안하지 않음")
    assert res_not_anx.polarity_score > 0.3
    assert res_not_anx.tier_label == "POSITIVE"
    assert res_not_anx.negation_flag is True

    res_wiper = eng.classify("정신병 와이퍼 오작동")
    assert res_wiper.dsi_score > 0.0
    assert res_wiper.dsi_breakdown["safety"] >= 9.0

    res_pedal = eng.classify("벽돌 페달")
    assert res_pedal.dsi_breakdown["safety"] == 9.4
    assert any("브레이크" in c for c in res_pedal.detected_complaints)


def test_statistical_ranker_brand_filter_no_fallback_and_complete_keywords() -> None:
    records = [
        {"target_vehicle": "Hyundai Porter II Electric", "post_title": "포터 충전", "raw_quote": "포터 ICCU 충전 지연", "defect_topic": "충전"},
        {"target_vehicle": "BYD Atto 3", "post_title": "matrix fix", "raw_quote": "볼트 풀림 matrix fix", "defect_topic": "하체"},
    ]
    ranker = statistical_ranker.StatisticalRanker(records)

    # Hyundai Porter matches only Hyundai record, not BYD
    hy_kws = ranker.compute_brand_top_keywords(brand="hyundai", top_n=5)
    assert len(hy_kws) > 0
    assert all("볼트" not in item["keyword"] for item in hy_kws)

    # BMW should NOT match "matrix"/"fix" and must return [] (not all-brand fallback)
    assert ranker.compute_brand_top_keywords(brand="bmw", top_n=5) == []

    # Non-existent brand returns []
    assert ranker.compute_brand_top_keywords(brand="rivian", top_n=5) == []
