"""
Regression tests for crawlers & scrapers swarm audit (2026-12-03).
Covers:
1. _find_tag_end strict O(N) time complexity on distant '>' with many quoted attributes.
2. SafeHttpClient HTTP 408 circuit breaker failure recording and cache fallback.
3. CafeForumMiner.main() writing mined and fallback records to --output.
4. BlindScraper.fetch_topic_posts() max_pages pagination and deduplication.
"""

from __future__ import annotations

import email.message
import io
import json
import sys
import time
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from crawlers.base_crawler import _find_tag_end as crawler_find_tag_end
from scrapers.blind_scraper import BlindScraper
import scrapers.cafe_forum_miner as miner_mod
from scrapers.cafe_forum_miner import CafeForumMiner
from scrapers.common_utils import (
    CircuitBreakerState,
    SafeHttpClient,
    _find_tag_end as scraper_find_tag_end,
    load_complaints_json,
)


def test_find_tag_end_linear_time_distant_gt_with_many_quotes() -> None:
    """_find_tag_end remains linear when an early quote contains '>' followed by thousands of attributes."""
    for fn in (crawler_find_tag_end, scraper_find_tag_end):
        k = 20000
        payload = '<div a=">" ' + ('b="" ' * k) + ">tail"
        t0 = time.perf_counter()
        end_idx = fn(payload, 4)
        elapsed = time.perf_counter() - t0
        assert payload[end_idx] == ">"
        assert payload[end_idx : end_idx + 5] == ">tail"
        assert elapsed < 0.2

        # Mixed quotes and '>' inside quotes still handled accurately
        mixed = "<div a=\">\" b='>' c=\"x'y>\" d='1\"2>'>"
        assert fn(mixed, 4) == len(mixed) - 1


def test_safe_http_client_408_trips_half_open_and_uses_cache_fallback(tmp_path: Path) -> None:
    """Exhausted HTTP 408 on HALF_OPEN must record failure (re-trip OPEN) and fall back to cache."""
    url = "https://example.com/ev-forum/page1"
    client = SafeHttpClient(
        min_delay=0.0,
        max_delay=0.0,
        max_retries=2,
        cache_dir=str(tmp_path / "http_cache"),
        enable_cache=True,
        cache_fallback=True,
    )
    try:
        client.set_cached_response(url, 200, "cached body", b"cached body")

        # Put host into HALF_OPEN state after a prior trip whose cooldown elapsed
        host = client.circuit_breaker._extract_host(url)
        client.circuit_breaker._hosts[host] = {
            "state": CircuitBreakerState.OPEN,
            "failure_count": 3,
            "tripped_until": time.time() - 1.0,
            "probe_count": 0,
        }
        assert client.circuit_breaker.get_state(url) == CircuitBreakerState.HALF_OPEN

        def raise_408(_req, timeout=None):
            raise urllib.error.HTTPError(
                url,
                408,
                "Request Timeout",
                email.message.Message(),
                io.BytesIO(b"timeout"),
            )

        mock_opener = MagicMock()
        mock_opener.open.side_effect = raise_408
        client.opener = mock_opener

        with patch("scrapers.common_utils.time.sleep"):
            status, text, raw = client.request(url, method="GET")

        assert status == 200
        assert text == "cached body"
        assert raw == b"cached body"
        assert client.last_response_from_cache is True
        assert client.circuit_breaker.get_state(url) == CircuitBreakerState.OPEN
    finally:
        client.close()


def test_safe_http_client_408_non_exception_response_records_failure(tmp_path: Path) -> None:
    """Direct HTTP 408 response status (without HTTPError) must record failure, not HALF_OPEN success."""
    url = "https://example.com/ev-forum/page2"
    client = SafeHttpClient(
        min_delay=0.0,
        max_delay=0.0,
        max_retries=1,
        cache_dir=str(tmp_path / "http_cache"),
        enable_cache=False,
        cache_fallback=False,
    )
    try:
        host = client.circuit_breaker._extract_host(url)
        client.circuit_breaker._hosts[host] = {
            "state": CircuitBreakerState.OPEN,
            "failure_count": 3,
            "tripped_until": time.time() - 1.0,
            "probe_count": 0,
        }

        resp = MagicMock()
        resp.getcode.return_value = 408
        resp.headers = {"Content-Type": "text/plain; charset=utf-8"}
        resp.read.side_effect = [b"Request Timeout", b""]

        mock_opener = MagicMock()
        mock_opener.open.return_value = resp
        client.opener = mock_opener

        status, text, _ = client.request(url, method="GET")
        assert status == 408
        assert text == "Request Timeout"
        assert client.circuit_breaker.get_state(url) == CircuitBreakerState.OPEN
    finally:
        client.close()


def test_cafe_forum_miner_main_writes_output_live_and_fallback(tmp_path: Path) -> None:
    """CafeForumMiner.main() writes normalized live items and seed fallback records to --output."""
    # 1. Live Pomppu mining branch
    mock_client_live = MagicMock(spec=SafeHttpClient)
    mock_client_live.is_circuit_open.return_value = False
    pomppu_html = (
        '<a href="/zboard/view.php?id=car&no=101">아토3 급속 충전 튕김 현상 문의</a>'
        '<a href="/zboard/view.php?id=car&no=102">단순 잡담글입니다</a>'
    )
    mock_client_live.request.return_value = (200, pomppu_html, b"")
    live_out = str(tmp_path / "live_forum.json")

    miner_live = CafeForumMiner(client=mock_client_live, cache_fallback=False)
    with patch.object(miner_mod, "CafeForumMiner", return_value=miner_live), patch.object(
        sys, "argv", ["cafe_forum_miner.py", "--keywords", "아토3", "--output", live_out]
    ):
        miner_mod.main()

    saved_live = load_complaints_json(live_out)
    assert len(saved_live) == 2
    assert saved_live[0]["platform"] == "pomppu"
    assert saved_live[0]["category"] == "charging"
    assert saved_live[1]["post_no"] == "102"

    # 2. Seed fallback branch
    mock_client_fb = MagicMock(spec=SafeHttpClient)
    mock_client_fb.is_circuit_open.return_value = False
    mock_client_fb.request.return_value = (200, "<html><body></body></html>", b"")
    fb_out = str(tmp_path / "fallback_forum.json")

    miner_fb = CafeForumMiner(client=mock_client_fb, cache_fallback=True)
    with patch.object(miner_mod, "CafeForumMiner", return_value=miner_fb), patch.object(
        sys, "argv", ["cafe_forum_miner.py", "--keywords", "아토3", "--output", fb_out]
    ):
        miner_mod.main()

    saved_fb = load_complaints_json(fb_out)
    assert len(saved_fb) >= 1


def test_blind_fetch_topic_posts_pagination_and_dedup() -> None:
    """BlindScraper.fetch_topic_posts paginates up to max_pages and halts on repeated pages."""
    def make_next_html(articles: list[dict]) -> str:
        payload = {"props": {"pageProps": {"articles": articles}}}
        return f'<script id="__NEXT_DATA__">{json.dumps(payload)}</script>'

    p1 = make_next_html([
        {"id": "1", "title": "아토3 충전 튕김", "slug": "/kr/post/atto3-1"},
        {"id": "2", "title": "씰 주행 후기", "slug": "/kr/post/seal-2"},
    ])
    p2 = make_next_html([
        {"id": "2", "title": "씰 주행 후기", "slug": "/kr/post/seal-2"},
        {"id": "3", "title": "BYD AS 센터 방문", "slug": "/kr/post/byd-3"},
    ])
    p3 = make_next_html([
        {"id": "4", "title": "주차 센서 왜곡", "slug": "/kr/post/park-4"},
    ])

    mock_client = MagicMock(spec=SafeHttpClient)
    mock_client.request.side_effect = [
        (200, p1, b""),
        (200, p2, b""),
        (200, p3, b""),
    ]
    scraper = BlindScraper(client=mock_client, cache_fallback=False)
    try:
        posts = scraper.fetch_topic_posts(topic_name="자동차", max_pages=3)
        assert [p["post_id"] for p in posts] == ["1", "2", "3", "4"]
        called_urls = [c[0][0] for c in mock_client.request.call_args_list]
        assert called_urls[0].endswith("/topics/%EC%9E%90%EB%8F%99%EC%B0%A8")
        assert called_urls[1].endswith("/topics/%EC%9E%90%EB%8F%99%EC%B0%A8?page=2")
        assert called_urls[2].endswith("/topics/%EC%9E%90%EB%8F%99%EC%B0%A8?page=3")
    finally:
        scraper.close()

    # Early halt when page 2 repeats page 1 items
    mock_client_dup = MagicMock(spec=SafeHttpClient)
    mock_client_dup.request.side_effect = [
        (200, p1, b""),
        (200, p1, b""),
        (200, p3, b""),
    ]
    scraper_dup = BlindScraper(client=mock_client_dup, cache_fallback=False)
    try:
        posts_dup = scraper_dup.fetch_topic_posts(topic_name="자동차", max_pages=3)
        assert [p["post_id"] for p in posts_dup] == ["1", "2"]
        assert mock_client_dup.request.call_count == 2
    finally:
        scraper_dup.close()
