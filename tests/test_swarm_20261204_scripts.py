"""Regression tests for 2026-12-04 runners-scripts domain audit fixes."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

import pytest

WEB_ROOT = Path(__file__).resolve().parent.parent
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import run_scraper
from scripts import sync_defect_reports as sdr
from scripts import validate_data
from tracker import subsidy_baseline


def test_run_scraper_find_repo_root_and_sync_web_targets() -> None:
    """run_scraper._find_repo_root resolves repository root rather than ev-stealth-web/."""
    expected_root = WEB_ROOT.parent.resolve()
    assert run_scraper._find_repo_root() == expected_root
    assert run_scraper.REPO_ROOT == expected_root
    assert run_scraper._resolve_root_reports_path() == (expected_root / "data" / "daily_reports.json").resolve()

    with run_scraper.ScraperPipeline(cache_fallback=False) as pipeline:
        pipeline.harvest = MagicMock(return_value=([], {"bobaedream": 0, "dcinside": 0}))
        summary = pipeline.run(sources="all", limit=1, sync_web=True, dry_run=True)

    resolved_targets = {Path(p).resolve() for p in summary["target_paths"]}
    assert (expected_root / "data" / "daily_reports.json").resolve() in resolved_targets
    assert (expected_root / "public" / "data" / "daily_reports.json").resolve() in resolved_targets
    assert (expected_root / "ev-stealth-web" / "src" / "data" / "daily_reports.json").resolve() in resolved_targets
    assert (expected_root / "ev-stealth-web" / "public" / "data" / "daily_reports.json").resolve() in resolved_targets
    assert (expected_root / "ev-stealth-web" / "data" / "daily_reports.json").resolve() in resolved_targets


def test_validate_data_rejects_null_and_corrupt_types_across_schemas(tmp_path: Path) -> None:
    """Validators reject null metadata/strings and non-string/non-list corrupt complaint fields."""
    # 1. validate_subsidy_data rejects null metadata fields and invalid policy_year
    sub_payload = subsidy_baseline.build_initial_baseline().to_dict()
    sub_payload["metadata"]["version"] = None
    sub_payload["metadata"]["generated_at"] = "  "
    sub_payload["metadata"]["policy_year"] = True
    sub_payload["metadata"]["currency"] = None
    sub_file = tmp_path / "ev_subsidy_data.json"
    sub_file.write_text(json.dumps(sub_payload, ensure_ascii=False), encoding="utf-8")
    ok_sub, errs_sub, _ = validate_data.validate_subsidy_data(sub_file)
    assert not ok_sub
    assert any("Metadata 'version'" in e for e in errs_sub)
    assert any("Metadata 'generated_at'" in e for e in errs_sub)
    assert any("Metadata 'policy_year'" in e for e in errs_sub)
    assert any("Metadata 'currency'" in e for e in errs_sub)

    # 2. validate_models_matrix rejects null/non-string name_ko, manufacturer, battery_type
    models = []
    for idx in range(15):
        models.append(
            {
                "model_id": f"m-{idx}",
                "name_ko": None if idx == 0 else f"모델 {idx}",
                "manufacturer": "" if idx == 1 else "현대자동차",
                "battery_type": 123 if idx == 2 else "NCM",
                "battery_capacity_kwh": 77.4,
                "rated_range_km": 450,
                "base_price_krw": 50_000_000,
                "price_subsidy_ratio": 1.0,
                "national_subsidy_krw": 6_500_000,
            }
        )
    models_file = tmp_path / "models_subsidy_matrix.json"
    models_file.write_text(json.dumps(models, ensure_ascii=False), encoding="utf-8")
    ok_mod, errs_mod, _ = validate_data.validate_models_matrix(models_file)
    assert not ok_mod
    assert any("Field 'name_ko'" in e for e in errs_mod)
    assert any("Field 'manufacturer'" in e for e in errs_mod)
    assert any("Field 'battery_type'" in e for e in errs_mod)

    # 3. validate_daily_reports rejects null/empty generated_at and pipeline_version
    rep_payload = sdr.build_canonical_payload([])
    rep_payload["generated_at"] = None
    rep_payload["pipeline_version"] = 100
    rep_file = tmp_path / "daily_reports.json"
    rep_file.write_text(json.dumps(rep_payload, ensure_ascii=False), encoding="utf-8")
    ok_rep, errs_rep, _ = validate_data.validate_daily_reports(rep_file)
    assert not ok_rep
    assert any("Top-level 'generated_at'" in e for e in errs_rep)
    assert any("Top-level 'pipeline_version'" in e for e in errs_rep)

    # 4. validate_database rejects missing/null severity and non-string/non-list corrupt fields
    slang_file = tmp_path / "slang.json"
    slang_file.write_text(json.dumps({f"term_{i}": "meaning" for i in range(12)}), encoding="utf-8")
    corrupt_comp = [
        {
            "id": "C-1",
            "platform": "bobaedream",
            "board_name": {"corrupt": "dict"},
            "post_url": "https://www.bobaedream.co.kr/view?code=national&No=1",
            "post_title": "ICCU 결함",
            "target_vehicle": "Ioniq 5",
            "category": "charging",
            "defect_topic": "충전 불가",
            "raw_quote": ["not", "a", "string", "quote", "at_all"],
            "slang_terms": {"not": "a_list"},
            "severity": None,
            "collected_at": 12345,
        }
    ]
    comp_file = tmp_path / "complaints.json"
    comp_file.write_text(json.dumps(corrupt_comp, ensure_ascii=False), encoding="utf-8")
    ok_db, errs_db, _ = validate_data.validate_database(
        str(comp_file), str(slang_file), min_per_category=1, min_total=1
    )
    assert not ok_db
    assert any("Field 'board_name' must be a string" in e for e in errs_db)
    assert any("Field 'raw_quote' must be a string" in e for e in errs_db)
    assert any("Field 'slang_terms' must be a list" in e for e in errs_db)
    assert any("Field 'collected_at' must be a string" in e for e in errs_db)
    assert any("Invalid severity" in e for e in errs_db)


def test_sync_defect_reports_isolates_custom_web_dir_under_repo_tree(tmp_path: Path) -> None:
    """Custom web_dir located under repo_root does not leak into repo production mirrors."""
    fake_repo = tmp_path / "repo"
    (fake_repo / "data").mkdir(parents=True)
    (fake_repo / "public" / "data").mkdir(parents=True)
    (fake_repo / "ev-stealth-web" / "src" / "data").mkdir(parents=True)
    (fake_repo / "ev-stealth-web" / "public" / "data").mkdir(parents=True)
    (fake_repo / "ev-stealth-web" / "data").mkdir(parents=True)

    for cand_custom in (
        fake_repo / "tmp_isolated_web",
        fake_repo / "ev-stealth-web" / "tmp_isolated_web",
    ):
        cand_custom.mkdir(parents=True, exist_ok=True)
        with patch.object(sdr, "REPO_ROOT", fake_repo):
            assert not sdr._is_repo_path(cand_custom, fake_repo)
            root_p, web_p, additional = sdr.get_default_known_paths(root_dir=None, web_dir=cand_custom)

        all_resolved = {p.resolve() for p in [root_p, web_p, *additional]}
        assert (fake_repo / "data" / "daily_reports.json").resolve() not in all_resolved
        assert (fake_repo / "public" / "data" / "daily_reports.json").resolve() not in all_resolved
        assert (fake_repo / "ev-stealth-web" / "data" / "daily_reports.json").resolve() not in all_resolved
        assert (fake_repo / "ev-stealth-web" / "public" / "data" / "daily_reports.json").resolve() not in all_resolved
        assert (fake_repo / "ev-stealth-web" / "src" / "data" / "daily_reports.json").resolve() not in all_resolved
        assert all_resolved == {(cand_custom / "daily_reports.json").resolve()}


def test_sync_defect_reports_rejects_null_byte_paths() -> None:
    """parse_cli_args, get_default_known_paths, sync_defect_reports, and _is_repo_path handle null bytes cleanly."""
    with pytest.raises(ValueError, match="root_dir path cannot contain null bytes"):
        sdr.get_default_known_paths(root_dir="/tmp/bad\x00dir")
    with pytest.raises(ValueError, match="web_dir path cannot contain null bytes"):
        sdr.get_default_known_paths(web_dir="/tmp/bad\x00web")
    with pytest.raises(ValueError, match="root_dir path cannot contain null bytes"):
        sdr.sync_defect_reports(root_dir="/tmp/bad\x00dir")
    with pytest.raises(ValueError, match="web_dir path cannot contain null bytes"):
        sdr.sync_defect_reports(web_dir="/tmp/bad\x00web")

    assert sdr._is_repo_path(Path("/tmp/bad\x00dir"), sdr.REPO_ROOT) is False

    with pytest.raises(SystemExit) as exc_root:
        sdr.parse_cli_args(["--root-dir", "/tmp/bad\x00dir"])
    assert exc_root.value.code == 2

    with pytest.raises(SystemExit) as exc_web:
        sdr.parse_cli_args(["--web-dir", "/tmp/bad\x00web"])
    assert exc_web.value.code == 2

    assert sdr.main(["--root-dir", "/tmp/bad\x00dir"]) == 2
    assert sdr.main(["--web-dir", "/tmp/bad\x00web"]) == 2
