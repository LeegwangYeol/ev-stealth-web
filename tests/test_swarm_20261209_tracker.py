"""Targeted unit tests for 2026-12-09 Backend Tracker & Scripts swarm fixes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from models.complaint import ComplaintRecord, validate_report_entry
from models.defect_report import DefectReport
import run_scraper
from scripts.domain_tokenizer import DomainTokenizer
from scripts.mine_community_data import CommunityDataMiningOrchestrator
from scripts.sentiment_engine import SentimentEngine
from scripts.validate_data import (
    validate_data_parity,
    validate_daily_reports,
    validate_database,
    validate_models_matrix,
    validate_subsidy_data,
)
from tracker.report_generator import ReportGenerator
from tracker.subsidy_baseline import build_initial_baseline
from tracker.subsidy_models import CategoryMetrics
from tracker.subsidy_tracker import SubsidyTracker, _SafeEndpointRedirectHandler


# ---------------------------------------------------------------------------
# 1. models/complaint.py: strict blank defect_category validation on records
# ---------------------------------------------------------------------------


def test_validate_report_entry_rejects_blank_defect_category_on_record_objects() -> None:
    """ComplaintRecord / DefectReport with blank defect_category fails strict validation like dict."""
    rec = ComplaintRecord(
        id="rec-blank-cat-1",
        source="bobaedream",
        url="https://example.com/1",
        title="고속도로 주행 중 ICCU 경고등 점등",
        author="tester",
        created_at="2026-12-09",
        vehicle_brand="Hyundai",
        vehicle_model="Ioniq 5",
        defect_category="",
        summary="ICCU 경고등",
        verbatim_quote="ICCU 경고등 점등",
    )
    ok_dict, reason_dict = validate_report_entry(rec.to_dict(), strict=True)
    ok_rec, reason_rec = rec.validate(strict=True)
    assert ok_dict is False
    assert ok_rec is False
    assert "defect_category" in reason_dict
    assert "defect_category" in reason_rec

    with pytest.raises(ValueError, match="defect_category"):
        ComplaintRecord.from_dict(rec, strict=True)

    rep = DefectReport(
        id="rep-ws-cat-1",
        source="dcinside",
        url="https://example.com/2",
        title="충전 중 세션 튕김",
        author="tester",
        created_at="2026-12-09",
        vehicle_brand="Kia",
        vehicle_model="EV6",
        defect_category="   ",
        summary="충전 튕김",
        verbatim_quote="충전 튕김",
    )
    ok_rep, reason_rep = rep.validate(strict=True)
    assert ok_rep is False
    assert "defect_category" in reason_rep
    with pytest.raises(ValueError, match="defect_category"):
        DefectReport.from_dict(rep, strict=True)

    # Record-like plain object with defect_category attribute is also checked
    obj = SimpleNamespace(id="obj-1", title="단차 누수", defect_category="")
    ok_obj, _ = validate_report_entry(obj, strict=True)
    assert ok_obj is False

    # Valid non-empty defect_category continues to pass
    valid_rec = ComplaintRecord(
        id="rec-valid-cat-1",
        source="bobaedream",
        url="https://example.com/3",
        title="ICCU 결함",
        author="tester",
        created_at="2026-12-09",
        vehicle_brand="Hyundai",
        vehicle_model="Ioniq 5",
        defect_category="BATTERY_CHARGING",
        summary="ICCU 결함",
        verbatim_quote="ICCU 결함",
    )
    assert valid_rec.validate(strict=True) == (True, "")


# ---------------------------------------------------------------------------
# 2. tracker/subsidy_tracker.py: symlink / TOCTOU defense on cache loading
# ---------------------------------------------------------------------------


def test_subsidy_tracker_rejects_symlink_cache_and_bounds_read(tmp_path: Path) -> None:
    """load_cached_payload and execute_tracking_cycle refuse symlinks without quarantining them."""
    external_payload = build_initial_baseline().to_dict()
    external_file = tmp_path / "external_secret.json"
    external_file.write_text(json.dumps(external_payload, ensure_ascii=False), encoding="utf-8")

    cache_link = tmp_path / "cache_link.json"
    os.symlink(external_file, cache_link)

    tracker = SubsidyTracker(
        cache_fallback_path=cache_link,
        allow_private_ips=False,
        quarantine_corrupted=True,
    )
    assert tracker.load_cached_payload(cache_path=cache_link, validate=True, quarantine=True) is None
    assert os.path.islink(cache_link)
    assert external_file.exists()

    payload, used_fallback = tracker.execute_tracking_cycle(mock_network_failure=True)
    assert used_fallback is True
    assert len(payload.regions) == 17
    assert os.path.islink(cache_link)

    # Valid regular file cache still loads cleanly
    real_cache = tmp_path / "real_cache.json"
    real_cache.write_text(json.dumps(external_payload, ensure_ascii=False), encoding="utf-8")
    loaded = tracker.load_cached_payload(cache_path=real_cache, validate=True)
    assert loaded is not None
    assert len(loaded.regions) == 17

    # Oversized cache checked via fd fstat / bounded read fails cleanly
    with patch("tracker.subsidy_tracker.MAX_CACHE_BYTES", 64):
        assert tracker.load_cached_payload(cache_path=real_cache, validate=False, quarantine=False) is None


# ---------------------------------------------------------------------------
# 3. tracker/subsidy_tracker.py: non-ASCII URL encoding on live fetch & redirect
# ---------------------------------------------------------------------------


def test_subsidy_tracker_percent_encodes_non_ascii_url_and_redirect() -> None:
    """fetch_live_updates and _SafeEndpointRedirectHandler ASCII-encode non-ASCII paths/queries."""
    captured_urls: list[str] = []
    payload_bytes = json.dumps(build_initial_baseline().to_dict()).encode("utf-8")

    class _FakeResp:
        status = 200
        headers = {}

        def geturl(self) -> str:
            return captured_urls[-1]

        def read(self, n: int = -1) -> bytes:
            return payload_bytes

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

    def _fake_urlopen(req, timeout=None):
        full = req.full_url
        full.encode("ascii")  # Would raise UnicodeEncodeError if not percent-encoded
        captured_urls.append(full)
        return _FakeResp()

    tracker = SubsidyTracker(
        endpoint_url="https://example.com/보조금/현황?지역=서울",
        allow_private_ips=True,
    )
    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        result = tracker.fetch_live_updates(max_retries=1, backoff_base=0.0)

    assert isinstance(result, dict)
    assert len(captured_urls) == 1
    assert "%EB%B3%B4%EC%A1%B0%EA%B8%88" in captured_urls[0]
    assert "%EC%84%9C%EC%9A%B8" in captured_urls[0]

    handler = _SafeEndpointRedirectHandler(allow_private_ips=True)
    orig_req = urllib.request.Request("https://example.com/start")
    redir_req = handler.redirect_request(
        orig_req,
        None,
        302,
        "Found",
        {},
        "/보조금?시도=부산",
    )
    assert redir_req is not None
    redir_req.full_url.encode("ascii")
    assert "%EB%B3%B4%EC%A1%B0%EA%B8%88" in redir_req.full_url
    assert "%EB%B6%80%EC%82%B0" in redir_req.full_url


# ---------------------------------------------------------------------------
# 4. tracker/report_generator.py: severity_index tier string / fallback
# ---------------------------------------------------------------------------


def test_report_generator_statistical_report_severity_index_tier_and_fallback() -> None:
    """generate_statistical_report maps tier strings in severity_index and falls back to severity."""
    rg = ReportGenerator()
    md = rg.generate_statistical_report(
        [
            {"vehicle_brand": "Hyundai", "source": "bobaedream", "defect_category": "BATTERY", "severity_index": "CRITICAL"},
            {
                "vehicle_brand": "Kia",
                "source": "dcinside",
                "defect_category": "CHARGING",
                "severity_index": "unparseable",
                "severity": "HIGH",
            },
            {
                "vehicle_brand": "Tesla",
                "source": "clien",
                "defect_category": "SAFETY",
                "severity_index": float("nan"),
                "severity": "8.0",
            },
        ]
    )
    # (10.0 + 7.0 + 8.0) / 3 = 8.33
    assert "8.33 / 10.00" in md


# ---------------------------------------------------------------------------
# 5. tracker/subsidy_models.py: CategoryMetrics.from_dict declared aliases
# ---------------------------------------------------------------------------


def test_category_metrics_from_dict_honors_declared_subsidy_aliases() -> None:
    """CategoryMetrics.from_dict accepts local_subsidy, max_local_subsidy, total_subsidy, max_total_subsidy."""
    cm1 = CategoryMetrics.from_dict(
        {
            "announced_units": 100,
            "applied_units": 40,
            "local_subsidy": 2_500_000,
            "total_subsidy": 8_300_000,
        }
    )
    assert cm1.max_local_subsidy_krw == 2_500_000
    assert cm1.max_total_subsidy_krw == 8_300_000

    cm2 = CategoryMetrics.from_dict(
        {
            "announced_units": 50,
            "applied_units": 10,
            "max_local_subsidy": 3_000_000,
            "max_total_subsidy": 9_000_000,
        }
    )
    assert cm2.max_local_subsidy_krw == 3_000_000
    assert cm2.max_total_subsidy_krw == 9_000_000


# ---------------------------------------------------------------------------
# 6. run_scraper.py: symlink-safe cache & seed I/O
# ---------------------------------------------------------------------------


def test_run_scraper_harvest_cache_and_seed_reject_symlinks(tmp_path: Path) -> None:
    """_save_harvest_cache uses NamedTemporaryFile and _load_harvest_cache/_load_seed_fallback refuse symlinks."""
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    pipeline = run_scraper.ScraperPipeline(
        enable_cache=True,
        cache_fallback=False,
        cache_dir=str(cache_dir),
    )

    sample_posts = [{"id": "p1", "title": "ICCU 결함", "content": "충전 불가"}]
    pipeline._save_harvest_cache(sample_posts)
    cache_file = cache_dir / "harvest_posts_cache.json"
    assert cache_file.is_file()
    assert not any(p.name.startswith(".tmp.") for p in cache_dir.iterdir())
    assert pipeline._load_harvest_cache() == sample_posts

    # Replace cache file with a symlink -> _load_harvest_cache and _save_harvest_cache refuse it
    target = tmp_path / "external.json"
    target.write_text(json.dumps([{"id": "evil"}]), encoding="utf-8")
    cache_file.unlink()
    os.symlink(target, cache_file)

    assert pipeline._load_harvest_cache() == []
    pipeline._save_harvest_cache([{"id": "new"}])
    assert os.path.islink(cache_file)
    assert json.loads(target.read_text(encoding="utf-8")) == [{"id": "evil"}]

    # Seed fallback refuses symlinked seed files
    seed_dir = tmp_path / "seed_data"
    seed_dir.mkdir()
    os.symlink(target, seed_dir / "compiled_complaints.json")
    with patch.object(run_scraper, "REPO_ROOT", tmp_path / "repo_missing"), patch.object(
        run_scraper, "CURRENT_DIR", tmp_path / "cur_missing"
    ):
        # Point REPO_ROOT to tmp_path/seed_parent where data/ is seed_dir
        seed_parent = tmp_path / "seed_parent"
        seed_parent.mkdir()
        (seed_parent / "data").mkdir()
        os.symlink(target, seed_parent / "data" / "compiled_complaints.json")
        with patch.object(run_scraper, "REPO_ROOT", seed_parent):
            assert pipeline._load_seed_fallback() == []


# ---------------------------------------------------------------------------
# 7 & 8. scripts/validate_data.py: symlink rejection & per-target FileLock
# ---------------------------------------------------------------------------


def _make_valid_daily_reports(count: int = 1) -> dict:
    return {
        "generated_at": "2026-12-09T00:00:00Z",
        "pipeline_version": "2.0",
        "statistics": {
            "total_scraped": count,
            "total_filtered_defects": count,
            "avg_negativity_score": 0.7,
            "critical_defect_count": 0,
        },
        "reports": [
            {
                "id": f"r-{i}",
                "source": "bobaedream",
                "title": "ICCU 경고등",
                "defect_category": "BATTERY_CHARGING",
                "severity": "MEDIUM",
                "slang_tags": ["ICCU폭탄"],
                "negativity_score": 0.7,
                "severity_index": 5.0,
            }
            for i in range(count)
        ],
    }


def test_validate_data_rejects_symlinks_and_uses_per_target_locks(tmp_path: Path) -> None:
    """Validators & parity repair reject leaf symlinks and acquire per-target FileLocks."""
    root_dir = tmp_path / "data"
    web_src = tmp_path / "web_src"
    web_pub = tmp_path / "web_pub"
    for d in (root_dir, web_src, web_pub):
        d.mkdir(parents=True)

    # Plant external file and symlink it into web_src for parity & standalone validators
    external = tmp_path / "external_reports.json"
    external.write_text(json.dumps(_make_valid_daily_reports(5)), encoding="utf-8")

    # Standalone validators reject symlink paths
    sym_reports = tmp_path / "sym_reports.json"
    os.symlink(external, sym_reports)
    ok_rep, errs_rep, _ = validate_daily_reports(sym_reports)
    assert ok_rep is False
    assert any("symlink" in e.lower() for e in errs_rep)

    sym_sub = tmp_path / "sym_subsidy.json"
    os.symlink(external, sym_sub)
    ok_sub, errs_sub, _ = validate_subsidy_data(sym_sub)
    assert ok_sub is False
    assert any("symlink" in e.lower() for e in errs_sub)

    sym_mod = tmp_path / "sym_models.json"
    os.symlink(external, sym_mod)
    ok_mod, errs_mod, _ = validate_models_matrix(sym_mod)
    assert ok_mod is False
    assert any("symlink" in e.lower() for e in errs_mod)

    sym_db = tmp_path / "sym_db.json"
    os.symlink(external, sym_db)
    ok_db, errs_db, _ = validate_database(str(sym_db), str(sym_db))
    assert ok_db is False
    assert any("symlink" in e.lower() for e in errs_db)

    # Parity check refuses symlinked mirror candidate and does not replicate it
    (root_dir / "daily_reports.json").write_text(json.dumps(_make_valid_daily_reports(1)), encoding="utf-8")
    os.symlink(external, web_src / "daily_reports.json")

    ok_par, errs_par, _ = validate_data_parity(
        root_dir=root_dir,
        web_src_dir=web_src,
        web_public_dir=web_pub,
        target_files=["daily_reports.json"],
        repair=True,
    )
    assert ok_par is False
    assert any("symlink" in e.lower() for e in errs_par)
    # web_pub got repaired from real root_dir (1 report), NOT from symlinked external (5 reports)
    repaired_pub = json.loads((web_pub / "daily_reports.json").read_text(encoding="utf-8"))
    assert len(repaired_pub["reports"]) == 1
    assert os.path.islink(web_src / "daily_reports.json")

    # Verify per-target FileLock is acquired for each mirror path when repair=True
    from tracker import atomic_writer

    locked_paths: list[str] = []
    orig_file_lock = atomic_writer.FileLock

    class _SpyFileLock(orig_file_lock):
        def __init__(self, lock_path, *args, **kwargs):
            locked_paths.append(str(lock_path))
            super().__init__(lock_path, *args, **kwargs)

    (web_src / "daily_reports.json").unlink()
    with patch.object(atomic_writer, "FileLock", _SpyFileLock):
        ok_repaired, errs_repaired, _ = validate_data_parity(
            root_dir=root_dir,
            web_src_dir=web_src,
            web_public_dir=web_pub,
            target_files=["daily_reports.json"],
            repair=True,
        )
    assert ok_repaired is True, errs_repaired
    expected_target_locks = {
        str(atomic_writer.get_lock_path(d / "daily_reports.json"))
        for d in (root_dir, web_src, web_pub)
    }
    assert expected_target_locks.issubset(set(locked_paths))


# ---------------------------------------------------------------------------
# 9, 10, 11. scripts/sentiment_engine.py & scripts/domain_tokenizer.py
# ---------------------------------------------------------------------------


def test_sentiment_engine_hwangcheongil_and_spaced_phrases() -> None:
    """'황천길' scores strongly negative + safety DSI, and spaced polarity phrases are reachable."""
    eng = SentimentEngine()

    res_alone = eng.classify("황천길")
    assert res_alone.polarity_score == -1.0
    assert res_alone.tier_label == "STRONGLY_NEGATIVE"
    assert res_alone.dsi_breakdown["safety"] >= 9.5

    res_combo = eng.classify("황천길 가성비")
    assert res_combo.polarity_score < 0.0
    assert res_combo.tier_label != "POSITIVE"

    spaced_cases = [
        ("하부 부식", -0.65),
        ("서브프레임 부식", -0.65),
        ("통신 에러", -0.65),
        ("출력 저하", -0.70),
        ("3D 어라운드뷰 왜곡", -0.65),
        ("어라운드뷰 왜곡", -0.65),
        ("어안렌즈 굴절", -0.65),
        ("프레임 드랍", -0.60),
        ("어지럼증 뷰", -0.60),
        ("와이퍼 채터링", -0.50),
        ("채터링 소음", -0.50),
        ("바퀴달린 알리", -0.85),
        ("연석 충돌", -0.75),
    ]
    for phrase, expected_pol in spaced_cases:
        res = eng.classify(phrase)
        assert res.polarity_score == pytest.approx(expected_pol, abs=0.01), (
            f"Unexpected polarity for {phrase!r}: {res}"
        )


def test_domain_tokenizer_eomi_bieup_nominal_and_punctuation_trimming() -> None:
    """DomainTokenizer handles precomposed -ㅂ니다, -됨/-함, and trailing punctuation."""
    tok = DomainTokenizer()
    eng = SentimentEngine(tok)

    assert tok.strip_affixes("추천합니다") == "추천"
    assert tok.strip_affixes("만족합니다") == "만족"
    assert tok.strip_affixes("벽돌됩니다") == "벽돌"
    assert tok.strip_affixes("벽돌됨") == "벽돌"
    assert tok.strip_affixes("죽을뻔함") == "죽을뻔"
    # Short/legitimate nouns must not be over-stripped
    assert tok.strip_affixes("결함") == "결함"
    assert tok.strip_affixes("프레임") == "프레임"

    tokens_punct = tok.tokenize("배트맨 타이어가. 단차가.")
    domain_stems = [t["stem"] for t in tokens_punct if t["is_domain"]]
    assert any("배트맨" in s for s in domain_stems)
    assert any("단차" in s for s in domain_stems)

    res_punct = eng.classify("배트맨 타이어가.")
    assert res_punct.dsi_breakdown["safety"] >= 9.0
    assert res_punct.polarity_score <= -0.7

    res_brick = eng.classify("고속도로 달리다가 BMS 20%에서 0%로 급락하며 차 셧다운되고 벽돌됨 진짜 죽을뻔함")
    assert res_brick.polarity_score < -0.3
    assert res_brick.tier_label in ("NEGATIVE", "STRONGLY_NEGATIVE")
    assert res_brick.dsi_breakdown["safety"] >= 8.5


# ---------------------------------------------------------------------------
# 12. scripts/mine_community_data.py: DC Inside dedup and non-dict guard
# ---------------------------------------------------------------------------


def test_mine_community_data_dcinside_dedup_and_non_dict_guard(tmp_path: Path) -> None:
    """DC Inside mining skips non-dict search items and deduplicates (gallery_id, post_id)."""
    orch = CommunityDataMiningOrchestrator(min_delay=0.0, max_delay=0.0, output_path=str(tmp_path / "out.json"))
    orch.sleep_polite = lambda: None  # type: ignore[method-assign]

    fetched_calls: list[tuple[str, str]] = []

    def _fake_search(gall_id: str, kw: str, max_pages: int = 1):
        # Include a non-dict item and duplicate post_id across keywords
        return [
            "malformed-entry",
            {"gallery_id": gall_id, "post_id": "101"},
            {"gallery_id": gall_id, "post_id": "101"},
        ]

    def _fake_fetch(gall_id: str, post_id: str):
        fetched_calls.append((gall_id, str(post_id)))
        return {"gallery_id": gall_id, "post_id": post_id, "title": "ICCU 결함", "content": "고장남"}

    orch.dc_scraper = MagicMock()
    orch.dc_scraper.search_gallery.side_effect = _fake_search
    orch.dc_scraper.fetch_post_detail.side_effect = _fake_fetch
    orch.dc_scraper.extract_complaint_records.return_value = [{"id": "dc-101"}]

    with patch("scripts.mine_community_data.GALLERIES", {"electriccar": {"name": "전기차"}}), patch(
        "scripts.mine_community_data.compile_database", return_value=[]
    ):
        recs = orch.run_mining_pipeline(
            platforms=["dcinside"],
            keywords=["ICCU", "벽돌"],
            limit_per_target=10,
            dry_run=False,
        )

    # Searched twice (2 keywords), but fetch_post_detail called only ONCE for ("electriccar", "101")
    assert fetched_calls == [("electriccar", "101")]
    assert orch.dc_scraper.extract_complaint_records.call_count == 1
    assert len(recs) == 1
