"""Deterministic regression tests for backend_tracker domain fixes (2026-12-25)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import typing
from unittest.mock import MagicMock, patch

import pytest

_WEB_ROOT = Path(__file__).resolve().parent.parent
if str(_WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(_WEB_ROOT))

import run_tracker
import tracker.models as tracker_models
from scripts import cross_aggregator, mine_community_data, sentiment_engine, sync_defect_reports, validate_data
from tracker import defect_tracker, subsidy_baseline, subsidy_tracker


# ---------------------------------------------------------------------------
# 1. DefectTracker.sync_defect_reports: crawler directory isolation
# ---------------------------------------------------------------------------


def test_defect_tracker_sync_passes_root_and_web_dirs_to_pipeline(tmp_path: Path) -> None:
    root_dir = tmp_path / "custom_root"
    web_dir = tmp_path / "custom_web"
    root_dir.mkdir()
    web_dir.mkdir()

    mock_pipeline = MagicMock()
    mock_pipeline.run.return_value = {"written_paths": []}

    dt = defect_tracker.DefectTracker(
        root_data_dir=root_dir,
        web_data_dir=web_dir,
        pipeline=mock_pipeline,
    )
    dt.sync_defect_reports(run_crawler=True, dry_run=False)

    mock_pipeline.run.assert_called_once_with(
        sources="all",
        limit=10,
        output_path=str(root_dir / "daily_reports.json"),
        sync_web=True,
        web_dir=str(web_dir),
        dry_run=False,
    )


def test_defect_tracker_sync_respects_explicit_web_dir_and_instance_root(tmp_path: Path) -> None:
    root_dir = tmp_path / "root_data"
    default_web = tmp_path / "default_web"
    override_web = tmp_path / "override_web"
    for d in (root_dir, default_web, override_web):
        d.mkdir()

    mock_pipeline = MagicMock()
    mock_pipeline.run.return_value = {"written_paths": []}

    dt = defect_tracker.DefectTracker(
        root_data_dir=root_dir,
        web_data_dir=default_web,
        pipeline=mock_pipeline,
    )
    dt.sync_defect_reports(web_dir=override_web, run_crawler=True, dry_run=False)

    mock_pipeline.run.assert_called_once_with(
        sources="all",
        limit=10,
        output_path=str(root_dir / "daily_reports.json"),
        sync_web=True,
        web_dir=str(override_web),
        dry_run=False,
    )


# ---------------------------------------------------------------------------
# 2. Canonical tracker.models package (no shadowed tracker/models.py)
# ---------------------------------------------------------------------------


def test_tracker_models_package_canonical_and_unshadowed() -> None:
    import importlib.machinery

    shadowed_file = _WEB_ROOT / "tracker" / "models.py"
    canonical_init = _WEB_ROOT / "tracker" / "models" / "__init__.py"
    assert not shadowed_file.exists(), "Shadowed tracker/models.py should be removed"
    assert canonical_init.is_file()

    # Verify import resolution directly in _WEB_ROOT/tracker regardless of sys.modules order
    spec = importlib.machinery.PathFinder.find_spec("models", [str(_WEB_ROOT / "tracker")])
    assert spec is not None and spec.origin is not None
    assert Path(spec.origin).resolve() == canonical_init.resolve()

    # Also verify the loaded tracker.models module is a canonical models/__init__.py package
    loaded_path = Path(tracker_models.__file__).resolve()
    assert loaded_path.name == "__init__.py" and loaded_path.parent.name == "models"
    allowed_roots = {canonical_init.resolve()}
    if _WEB_ROOT.name == "ev-stealth-web":
        allowed_roots.add((_WEB_ROOT.parent / "tracker" / "models" / "__init__.py").resolve())
    assert loaded_path in allowed_roots


# ---------------------------------------------------------------------------
# 3. run_tracker.main --dry-run must not quarantine corrupted cache on disk
# ---------------------------------------------------------------------------


def test_run_tracker_dry_run_does_not_quarantine_corrupted_output(tmp_path: Path) -> None:
    corrupt_file = tmp_path / "ev_subsidy_data.json"
    original_bytes = b"{corrupt json content"
    corrupt_file.write_bytes(original_bytes)

    exit_code = run_tracker.main(
        ["--dry-run", "--mock-network", "--output", str(corrupt_file)]
    )

    assert exit_code == 0
    assert corrupt_file.exists(), "--dry-run must leave target file untouched on disk"
    assert corrupt_file.read_bytes() == original_bytes
    assert list(tmp_path.glob("ev_subsidy_data.corrupt_*")) == []


# ---------------------------------------------------------------------------
# 4. validate_all_datasets(strict=True) multi-day total_complaints_today bounds
# ---------------------------------------------------------------------------


def _build_strict_project_dir(root: Path, reports: list[dict], total_complaints_today: object) -> None:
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
            "collected_at": "2026-12-25T00:00:00Z",
        }
        for i in range(32)
    ]
    sub_bytes = json.dumps(subsidy_baseline.build_initial_baseline().to_dict(), ensure_ascii=False).encode("utf-8")
    matrix_bytes = json.dumps(subsidy_tracker.build_comprehensive_models_matrix(), ensure_ascii=False).encode("utf-8")

    rep_payload = sync_defect_reports.build_canonical_payload(reports)
    rep_payload["total_complaints_today"] = total_complaints_today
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


def test_validate_all_datasets_strict_allows_multiday_total_complaints_today(tmp_path: Path) -> None:
    reports = [
        {
            "id": "r1",
            "source": "bobaedream",
            "url": "https://www.bobaedream.co.kr/view?No=101",
            "title": "ICCU 결함",
            "date": "2026-12-25",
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
            "url": "https://gall.dcinside.com/board/view/?id=car_new1&no=102",
            "title": "어제 결함",
            "date": "2026-12-24",
            "vehicle_model": "EV6",
            "defect_category": "BUILD_QUALITY",
            "summary": "요약 2",
            "verbatim_quote": "인용 2",
            "sentiment_score": 0.5,
            "negativity_score": 0.5,
            "severity": "MEDIUM",
        },
    ]

    proj_multiday = tmp_path / "proj_multiday"
    _build_strict_project_dir(proj_multiday, reports, total_complaints_today=1)
    ok, errs, _ = validate_data.validate_all_datasets(proj_multiday, strict=True)
    assert ok, f"Expected multi-day total_complaints_today=1 (len=2) to pass, got: {errs}"

    for invalid_tct in (-1, 3, True):
        proj_bad = tmp_path / f"proj_bad_{type(invalid_tct).__name__}_{invalid_tct}"
        _build_strict_project_dir(proj_bad, reports, total_complaints_today=invalid_tct)
        ok_bad, errs_bad, _ = validate_data.validate_all_datasets(proj_bad, strict=True)
        assert not ok_bad
        assert any("total_complaints_today" in e for e in errs_bad)


# ---------------------------------------------------------------------------
# 5. mine_community_data: Tuple typing annotation resolution
# ---------------------------------------------------------------------------


def test_mine_community_data_dedup_helpers_resolve_type_hints() -> None:
    hints_bobae = typing.get_type_hints(mine_community_data._bobaedream_dedup_key)
    hints_cafe = typing.get_type_hints(mine_community_data._cafe_dedup_key)
    assert "return" in hints_bobae
    assert "return" in hints_cafe

    assert mine_community_data._bobaedream_dedup_key(
        {"post_no": "123", "board_code": "electric"},
        "https://www.bobaedream.co.kr/view?code=electric&No=123",
        "national",
    ) == ("bobae_post", "electric", "123")
    assert mine_community_data._cafe_dedup_key(
        "clien",
        "456",
        "https://www.clien.net/service/board/cm_car/456",
    ) == ("cafe_post", "clien", "456")


# ---------------------------------------------------------------------------
# 6. SentimentEngine: derogatory terms carry negative polarity, not intensifier-only
# ---------------------------------------------------------------------------


def test_sentiment_engine_derogatory_terms_score_negative_polarity() -> None:
    eng = sentiment_engine.SentimentEngine()

    res_all_neg = eng.classify("최악 쓰레기 노답")
    assert res_all_neg.polarity_score < -0.7
    assert res_all_neg.tier_label == "STRONGLY_NEGATIVE"

    for term in ("쓰레기", "최악", "노답", "개판", "폭망", "개빡", "시발", "미쳤"):
        res_single = eng.classify(term)
        assert res_single.polarity_score <= -0.80, f"Expected strong negative for {term!r}, got {res_single}"
        assert res_single.tier_label == "STRONGLY_NEGATIVE"

    # Mixed positive + derogatory must not score POSITIVE (+0.60 or +1.00)
    res_post = eng.classify("가성비 최악")
    res_pre = eng.classify("최악 가성비")
    assert res_post.polarity_score < 0.0
    assert res_pre.polarity_score < 0.0
    assert res_post.tier_label != "POSITIVE"
    assert res_pre.tier_label != "POSITIVE"
    assert res_post.polarity_score == pytest.approx(res_pre.polarity_score, abs=1e-6)

    # Pure degree modifiers still intensify positive tokens
    res_intensified = eng.classify("완전 최고")
    assert res_intensified.polarity_score == 1.0
    assert res_intensified.tier_label == "POSITIVE"


# ---------------------------------------------------------------------------
# 7. CrossAggregator: dof-aware chi-square p-value & dynamic interpretation
# ---------------------------------------------------------------------------


def test_cross_aggregator_chi_square_exact_p_value_and_interpretation() -> None:
    agg = cross_aggregator.CrossAggregator()

    # Uniform 2x2 table -> chi2 = 0, dof = 1, p = 1.0
    chi2_u, dof_u, p_u = agg.compute_chi_square([[10, 10], [10, 10]])
    assert chi2_u == 0.0
    assert dof_u == 1
    assert p_u == 1.0

    # Strongly dependent 2x2 table -> chi2 = 100, dof = 1, p << 0.001
    chi2_s, dof_s, p_s = agg.compute_chi_square([[50, 0], [0, 50]])
    assert chi2_s == 100.0
    assert dof_s == 1
    assert 0.0 <= p_s < 1e-6

    # Large-df non-significant table (df=15): chi2 ~ 17.53 would fail old df=2 thresholds,
    # true Q(15/2, chi2/2) is > 0.05 so interpretation must state not significant.
    # Build 6x4 matrix yielding chi2 around 13.5-18.0 with dof=15:
    matrix_df15 = [
        [10, 10, 10, 10],
        [12, 8, 10, 10],
        [8, 12, 10, 10],
        [11, 9, 12, 8],
        [9, 11, 8, 12],
        [13, 7, 10, 10],
    ]
    chi2_15, dof_15, p_15 = agg.compute_chi_square(matrix_df15)
    assert dof_15 == 15
    assert p_15 > 0.05

    # Verify against compiled_complaints.json if present
    data_file = _WEB_ROOT.parent / "data" / "compiled_complaints.json"
    if not data_file.is_file():
        data_file = _WEB_ROOT / "data" / "compiled_complaints.json"
    if data_file.is_file():
        records = json.loads(data_file.read_text(encoding="utf-8-sig"))
        contingency = agg.build_contingency_tables(records)
        for _name, block in contingency.items():
            p_val = block["p_value"]
            assert 0.0 <= p_val <= 1.0
            assert not math.isnan(p_val)
            if p_val > 0.05:
                assert "유의하지 않음" in block["interpretation"]
            else:
                assert "유의하지 않음" not in block["interpretation"]
