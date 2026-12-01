"""Targeted unit tests for Phase 3 cross-fix regressions and security hardening."""

from __future__ import annotations

import json
import time
import urllib.request
from unittest.mock import MagicMock, patch

import crawlers.bobaedream as cb
import crawlers.dcinside as cd
from filters.spam_filter import (
    AFFILIATE_REGEXES,
    CONTACT_SPAM_REGEXES,
    DEALER_PROMO_REGEXES,
)
from scrapers.bobaedream_scraper import BobaedreamScraper
from scrapers.common_utils import SafeHttpClient as ScraperSafeHttpClient
from scrapers.dcinside_scraper import DCInsideScraper
from tracker.subsidy_tracker import SubsidyTracker
from utils.http_client import SafeHttpClient


def test_http_client_sleep_with_jitter_clock_skew_vs_concurrent_reservation() -> None:
    """Backward clock skew must clamp sleep, while active reservations remain honored."""
    client = SafeHttpClient(min_delay=0.1, max_delay=0.2, enable_cache=False)
    try:
        # 1. External/backward clock skew: last_request_time far in future without active reservation
        client.last_request_time = time.time() + 1000.0
        with patch("utils.http_client.time.sleep") as mock_sleep:
            client._sleep_with_jitter()
            mock_sleep.assert_called_once()
            slept = mock_sleep.call_args[0][0]
            assert 0.1 <= slept <= 0.2

        # 2. Active reservation from a 429 cooldown must be respected by a subsequent caller
        client.last_request_time = 0.0
        client._reserved_wall = 0.0
        client._reserved_mono = 0.0
        client._rate_limited_until = time.time() + 1.5
        with patch("utils.http_client.time.sleep") as mock_sleep:
            client._sleep_with_jitter()
            first_sleep = mock_sleep.call_args[0][0]
            assert first_sleep >= 1.5

            # Second caller arriving immediately sees the reserved future slot
            client._sleep_with_jitter()
            second_sleep = mock_sleep.call_args[0][0]
            assert second_sleep >= first_sleep + 0.09
    finally:
        client.close()


def test_redos_hardening_linear_time_and_semantic_equivalence() -> None:
    """Hardened regexes reject long whitespace runs in linear time while preserving valid matches."""
    spaces = " " * 10000

    # 1. Bobaedream scraper view/upvote patterns
    bd_scraper = BobaedreamScraper(client=ScraperSafeHttpClient(min_delay=0.0, max_delay=0.0))
    try:
        t0 = time.perf_counter()
        evil_bd_html = f'<div class="bodyCont">조회수{spaces}! 추천{spaces}!</div>'
        parsed_evil = bd_scraper.parse_post_detail(evil_bd_html, "https://www.bobaedream.co.kr/view?code=freeb&No=1")
        elapsed_bd = time.perf_counter() - t0
        assert elapsed_bd < 0.1
        assert parsed_evil["view_count"] == 0
        assert parsed_evil["upvote_count"] == 0

        good_bd_html = '<div class="bodyCont"><span class="count">조회수 : <span>1,234</span> 추천 <span>56</span></span></div>'
        parsed_good = bd_scraper.parse_post_detail(good_bd_html, "https://www.bobaedream.co.kr/view?code=freeb&No=2")
        assert parsed_good["view_count"] == 1234
        assert parsed_good["upvote_count"] == 56
    finally:
        bd_scraper.close(force=True)

    # 2. DCInside scraper view/upvote patterns
    dc_scraper = DCInsideScraper(client=ScraperSafeHttpClient(min_delay=0.0, max_delay=0.0))
    try:
        t0 = time.perf_counter()
        evil_dc_html = (
            f'<span class="gall_count">조회수{spaces}!</span>'
            f'<span class="gall_reply_num">추천{spaces}!</span>'
            '<div class="write_div">본문</div>'
        )
        parsed_dc_evil = dc_scraper.parse_post_detail(
            evil_dc_html,
            "https://gall.dcinside.com/board/view/?id=ev&no=1",
            "ev",
            "1",
        )
        elapsed_dc = time.perf_counter() - t0
        assert elapsed_dc < 0.1
        assert parsed_dc_evil["view_count"] == 0
        assert parsed_dc_evil["upvote_count"] == 0

        good_dc_html = (
            '<span class="gall_count">조회수 : 9,876</span>'
            '<span class="gall_reply_num">추천 : 42</span>'
            '<div class="write_div">본문</div>'
        )
        parsed_dc_good = dc_scraper.parse_post_detail(
            good_dc_html,
            "https://gall.dcinside.com/board/view/?id=ev&no=2",
            "ev",
            "2",
        )
        assert parsed_dc_good["view_count"] == 9876
        assert parsed_dc_good["upvote_count"] == 42
    finally:
        dc_scraper.close(force=True)

    # 3. Crawler _RESTRICTED_PATTERNS
    for mod in (cb, cd):
        evil_alert = f"alert('로그인{spaces}!"
        t0 = time.perf_counter()
        assert not any(pat.search(evil_alert) for _, pat in mod._RESTRICTED_PATTERNS)
        assert (time.perf_counter() - t0) < 0.1

        for sample in (
            "alert('로그인이 필요합니다')",
            "alert('로그인 후 이용하세요')",
            "alert('로그인 후 필요합니다')",
            "alert('로그인하십시오')",
        ):
            assert any(pat.search(sample) for _, pat in mod._RESTRICTED_PATTERNS), sample

    # 4. Spam filter regexes
    spam_cases = [
        (AFFILIATE_REGEXES, f"할인코드{spaces}!", "할인코드: ABCD1234", "할인 코드 ABCD1234"),
        (DEALER_PROMO_REGEXES, f"무료시승 신청{spaces}!", "무료 시승 신청: https://open.kakao.com/x", "견적 상담 예약 open.kakao.com/x"),
        (CONTACT_SPAM_REGEXES, f"카톡 문의{spaces}!", "카톡 문의: @ev_helper", "텔레 아이디 ev_helper"),
    ]
    for regex_list, evil_text, good_colon, good_space in spam_cases:
        t0 = time.perf_counter()
        assert not any(r.search(evil_text) for r in regex_list)
        assert (time.perf_counter() - t0) < 0.1
        assert any(r.search(good_colon) for r in regex_list), good_colon
        assert any(r.search(good_space) for r in regex_list), good_space


def test_subsidy_tracker_uses_ssrf_opener_even_when_urlopen_is_wrapped() -> None:
    """Non-mock urllib.request.urlopen wrappers must not bypass the SSRF-hardened custom opener."""
    tracker = SubsidyTracker(endpoint_url="https://example.com/subsidy.json", timeout_seconds=1.0)
    wrapper_called = False

    def non_mock_wrapper(*args, **kwargs):
        nonlocal wrapper_called
        wrapper_called = True
        raise AssertionError("Non-mock urlopen wrapper should not bypass SSRF opener")

    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.geturl.return_value = "https://example.com/subsidy.json"
    mock_resp.headers.get_content_charset.return_value = "utf-8"
    mock_resp.read.return_value = json.dumps({"ok": True}).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = None

    mock_opener = MagicMock()
    mock_opener.open.return_value = mock_resp

    orig_urlopen = urllib.request.urlopen
    try:
        urllib.request.urlopen = non_mock_wrapper
        with patch("urllib.request.build_opener", return_value=mock_opener) as mock_build:
            res = tracker.fetch_live_updates(max_retries=1)
            assert res == {"ok": True}
            mock_build.assert_called_once()
            mock_opener.open.assert_called_once()
            assert not wrapper_called
    finally:
        urllib.request.urlopen = orig_urlopen
