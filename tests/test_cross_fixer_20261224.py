"""Regression tests for Phase 3 backend cross-file fixes (2026-12-24)."""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crawlers.base_crawler import _strip_elements_by_class
from filters.spam_filter import _RE_DEFECT_HAJA
from scrapers.bobaedream_scraper import BobaedreamScraper
from scrapers.common_utils import SafeHttpClient, normalize_max_pages
from scrapers.dcinside_scraper import DCInsideScraper
from scripts import mine_community_data
from tracker import atomic_writer
from tracker.subsidy_tracker import SubsidyTracker
from utils.json_writer import format_daily_report_payload


def test_strip_elements_by_class_ignores_comments_and_scripts() -> None:
    html = (
        '<a href="/view?no=1">'
        '<!-- <span class="reply_num">[99]</span> -->'
        '<script>var x = "<span class=\\"reply_num\\">";</script>'
        '아이오닉5 주행거리 리뷰'
        '<span class="reply_num">[3]</span>'
        '</a>'
    )
    cleaned = _strip_elements_by_class(html, ("span",), "reply_num")
    assert "아이오닉5 주행거리 리뷰" in cleaned
    assert "[3]" not in cleaned
    # Comment and script content outside the matched <span> remain intact
    assert "<!--" in cleaned and "<script>" in cleaned


def test_scraper_safe_http_client_bounds_thread_local_and_cache_hardening(tmp_path: Path) -> None:
    client = SafeHttpClient(
        min_delay=float("inf"),
        max_delay=99999.0,
        max_retries=9999,
        cooldown_interval=-5,
        cooldown_time=float("nan"),
        cache_dir=str(tmp_path / "cache"),
    )
    assert client.min_delay == 1.5
    assert client.max_delay == 300.0
    assert client.max_retries == 20
    assert client.cooldown_interval == 0
    assert client.cooldown_time == 6.0

    # Thread-local isolation for last_response_from_cache / last_response_truncated
    client.last_response_from_cache = True
    client.last_response_truncated = True
    worker_seen: dict[str, bool] = {}

    def _worker() -> None:
        worker_seen["from_cache"] = client.last_response_from_cache
        worker_seen["truncated"] = client.last_response_truncated
        client.last_response_from_cache = False

    t = threading.Thread(target=_worker)
    t.start()
    t.join()
    assert worker_seen == {"from_cache": False, "truncated": False}
    assert client.last_response_from_cache is True

    # Reject JSON NaN constant in disk cache
    url = "https://example.com/post/1"
    key = client._cache_key(url)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    (cache_dir / f"{key}.json").write_text('{"status": 200, "text": "ok", "time": NaN}', encoding="utf-8")
    assert client.get_cached_response(url) is None

    # Refuse symlinked disk cache file
    real_target = tmp_path / "real.json"
    real_target.write_text('{"status": 200, "text": "real"}', encoding="utf-8")
    url2 = "https://example.com/post/2"
    link_file = cache_dir / f"{client._cache_key(url2)}.json"
    link_file.symlink_to(real_target)
    assert client.get_cached_response(url2) is None

    # Refuse symlinked cache_dir on write/read
    link_dir = tmp_path / "link_cache"
    link_dir.symlink_to(cache_dir)
    sym_client = SafeHttpClient(cache_dir=str(link_dir))
    sym_client.set_cached_response("https://example.com/post/3", 200, "hello", b"hello")
    assert not (cache_dir / f"{sym_client._cache_key('https://example.com/post/3')}.json").exists()


def test_normalize_max_pages_bounds_and_invalid_inputs() -> None:
    assert normalize_max_pages(None) == 1
    assert normalize_max_pages(True) == 1
    assert normalize_max_pages(float("nan")) == 1
    assert normalize_max_pages(float("inf")) == 1
    assert normalize_max_pages(0) == 1
    assert normalize_max_pages(-5) == 1
    assert normalize_max_pages(10**400) == 1000
    assert normalize_max_pages(2500) == 1000
    assert normalize_max_pages("7") == 7


def test_scrapers_respect_enable_cache_false_for_post_cache(tmp_path: Path) -> None:
    b_client = SafeHttpClient(min_delay=0.0, max_delay=0.0, enable_cache=False, cache_dir=str(tmp_path / "b_cache"))
    bobae = BobaedreamScraper(
        client=b_client,
        enable_cache=False,
    )
    bobae._warmed_up = True
    bobae_html = (
        '<html><head><title>아이오닉6 ICCU 결함 후기</title></head>'
        '<body><div class="writerName">오너</div>'
        '<div class="bodyCont">주행 중 충전 불가 증상 발생했습니다.</div>'
        '</body></html>'
    )
    with patch.object(bobae.client, "request", return_value=(200, bobae_html, bobae_html.encode("utf-8"))):
        detail = bobae.fetch_post_detail("https://www.bobaedream.co.kr/view?code=national&No=12345")
    assert detail.get("title")
    assert bobae.post_cache == {}

    d_client = SafeHttpClient(min_delay=0.0, max_delay=0.0, enable_cache=False, cache_dir=str(tmp_path / "d_cache"))
    dc = DCInsideScraper(
        client=d_client,
        enable_cache=False,
    )
    dc._warmed_up = True
    dc_html = (
        '<html><body><span class="title_subject">BYD 아토3 단차 심함</span>'
        '<span class="nickname">차주</span>'
        '<div class="write_div">출고하자마자 단차가 심해서 입고했습니다.</div>'
        '</body></html>'
    )
    with patch.object(dc.client, "request", return_value=(200, dc_html, dc_html.encode("utf-8"))):
        dc_detail = dc.fetch_post_detail("electriccar", "99999")
    assert dc_detail.get("title")
    assert dc.post_cache == {}


def test_mine_community_data_canonical_dedup_bobaedream_and_cafe(tmp_path: Path) -> None:
    out_file = tmp_path / "compiled.json"
    orch = mine_community_data.CommunityDataMiningOrchestrator(
        min_delay=0.0,
        max_delay=0.0,
        output_path=str(out_file),
    )
    orch.sleep_polite = lambda: None  # type: ignore[method-assign]

    fetched_urls: list[str] = []
    orch.bobae_scraper.search_board = lambda *a, **kw: [  # type: ignore[method-assign]
        {"url": "https://www.bobaedream.co.kr/view?code=national&No=777&page=1", "post_no": "777", "board_code": "national"},
        {"url": "https://www.bobaedream.co.kr/view?code=national&No=777&page=2", "post_no": "777", "board_code": "national"},
    ]
    orch.bobae_scraper.fetch_post_detail = lambda url: (fetched_urls.append(url) or {})  # type: ignore[method-assign]
    orch.bobae_scraper.extract_complaint_records = lambda *a, **kw: []  # type: ignore[method-assign]

    orch.cafe_miner.mine_pomppu = lambda *a, **kw: [  # type: ignore[method-assign]
        {
            "platform": "pomppu",
            "post_no": "555",
            "url": "https://www.ppomppu.co.kr/zboard/view.php?id=car&no=555&page=1",
            "post_title": "아토3 충전 튕김",
            "target_vehicle": "BYD Atto 3",
            "raw_quote": "환경부 급속 충전기 꽂으면 세션이 자꾸 튕겨서 불편합니다",
        },
        {
            "platform": "pomppu",
            "post_no": "555",
            "url": "https://www.ppomppu.co.kr/zboard/view.php?id=car&no=555&page=2",
            "post_title": "아토3 충전 튕김",
            "target_vehicle": "BYD Atto 3",
            "raw_quote": "환경부 급속 충전기 꽂으면 세션이 자꾸 튕겨서 불편합니다",
        },
    ]
    orch.cafe_miner.mine_clien = lambda *a, **kw: []  # type: ignore[method-assign]

    with patch.object(mine_community_data, "BOBAE_BOARDS", {"national": "국산차"}), patch.object(
        mine_community_data, "compile_database", return_value=[]
    ):
        res = orch.run_mining_pipeline(
            platforms=["bobaedream", "cafe_portal"],
            keywords=["BYD"],
            limit_per_target=5,
            dry_run=False,
        )

    assert len(fetched_urls) == 1
    assert len(res) == 1


def test_spam_filter_haja_excludes_spaced_verb_quotatives() -> None:
    assert _RE_DEFECT_HAJA.search("점검 하자는데 시간이 걸리네요") is None
    assert _RE_DEFECT_HAJA.search("예약 하자니까 자리가 없대요") is None
    assert _RE_DEFECT_HAJA.search("같이 하자며 연락왔어요") is None
    assert _RE_DEFECT_HAJA.search("점검 하자니 너무 멀어요") is None
    assert _RE_DEFECT_HAJA.search("초기 하자가 너무 심각합니다") is not None
    assert _RE_DEFECT_HAJA.search("분명한 차량 하자입니다") is not None


def test_atomic_writer_lock_acquisition_and_multi_target_locking(tmp_path: Path) -> None:
    class _UnacquiredLock:
        def __init__(self, *args, **kwargs):
            self.acquired = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return False

    with patch("tracker.atomic_writer.FileLock", _UnacquiredLock):
        with pytest.raises(TimeoutError):
            atomic_writer.atomic_write_json({"k": 1}, tmp_path / "a.json")
        with pytest.raises(TimeoutError):
            atomic_writer.atomic_write_text("hello", tmp_path / "a.txt")
        with pytest.raises(TimeoutError):
            atomic_writer.atomic_write_json_multiple({"k": 1}, [tmp_path / "m1.json", tmp_path / "m2.json"])

    # Verify atomic_write_json_multiple holds both destination locks simultaneously across writes
    events: list[tuple[str, str]] = []
    orig_lock = atomic_writer.FileLock

    class _RecordingLock(orig_lock):
        def __init__(self, lock_path, *args, **kwargs):
            self._lp = str(lock_path)
            super().__init__(lock_path, *args, **kwargs)

        def __enter__(self):
            res = super().__enter__()
            events.append(("enter", self._lp))
            return res

        def __exit__(self, exc_type, exc_val, exc_tb):
            events.append(("exit", self._lp))
            return super().__exit__(exc_type, exc_val, exc_tb)

    p1 = tmp_path / "z_target.json"
    p2 = tmp_path / "a_target.json"
    with patch("tracker.atomic_writer.FileLock", _RecordingLock):
        written = atomic_writer.atomic_write_json_multiple({"ok": True}, [p1, p2])
    assert len(written) == 2
    # Outer sorted locks enter before any outer exit occurs
    assert events[0][0] == "enter" and events[1][0] == "enter"
    assert events[0][1] < events[1][1]
    assert events[-1][0] == "exit" and events[-2][0] == "exit"


def test_format_daily_report_payload_sanitizes_category_newlines() -> None:
    payload = format_daily_report_payload(
        [
            {
                "id": "cat_nl_1",
                "source": "bobaedream",
                "title": "테스트 결함",
                "vehicle_model": "EV3",
                "defect_category": "CUSTOM\nINJECTED\r\x00CAT",
                "defect_category_ko": "기타\n결함",
                "verbatim_quote": "테스트 인용문입니다.",
            }
        ],
        generated_at="2026-12-24T00:00:00Z",
    )
    rep = payload["reports"][0]
    assert "\n" not in rep["defect_category"] and "\r" not in rep["defect_category"] and "\x00" not in rep["defect_category"]
    assert "\n" not in rep["defect_category_ko"] and "\r" not in rep["defect_category_ko"]


def test_discard_corrupted_cache_skips_unlink_on_concurrent_inode_change(tmp_path: Path) -> None:
    tracker = SubsidyTracker(cache_fallback_path=str(tmp_path / "fallback.json"))
    target = tmp_path / "cache.json"
    target.write_text("{corrupt", encoding="utf-8")

    orig_lock = atomic_writer.FileLock

    class _ReplacingLock(orig_lock):
        def __enter__(self):
            res = super().__enter__()
            # Simulate concurrent process atomically replacing target with a fresh valid file
            fresh = tmp_path / "fresh.tmp"
            fresh.write_text('{"valid": true}', encoding="utf-8")
            os.replace(fresh, target)
            return res

    with patch("tracker.subsidy_tracker.FileLock", _ReplacingLock):
        discarded = tracker.discard_corrupted_cache(target)

    assert discarded is False
    assert json.loads(target.read_text(encoding="utf-8")) == {"valid": True}
