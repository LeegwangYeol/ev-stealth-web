"""
Regression tests for be-scrapers-2 swarm fixes (2026-12-26).
Covers BlindScraper request exception resilience, post_cache fallback on request error,
empty <span class="company"> fallback to author-info, and extract_complaint_records
board_name / lone-surrogate sanitization.
"""

from __future__ import annotations

import json
import os
import sys
from unittest.mock import MagicMock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from scrapers.blind_scraper import BlindScraper
from scrapers.common_utils import SafeHttpClient


def test_blind_fetch_topic_posts_handles_request_exception() -> None:
    """fetch_topic_posts returns already-fetched pages if a subsequent request raises."""
    page1_html = (
        '<script id="__NEXT_DATA__">'
        + json.dumps({
            "props": {
                "pageProps": {
                    "articles": [
                        {"id": "101", "title": "BYD 아토3 충전 튕김 현상", "slug": "/kr/post/atto3-101"}
                    ]
                }
            }
        })
        + "</script>"
    )
    mock_client = MagicMock(spec=SafeHttpClient)
    mock_client.request.side_effect = [
        (200, page1_html, b""),
        RuntimeError("unexpected transport failure"),
    ]
    scraper = BlindScraper(client=mock_client, cache_fallback=False)
    try:
        items = scraper.fetch_topic_posts(topic_name="자동차", max_pages=2)
        assert len(items) == 1
        assert items[0]["post_id"] == "101"
    finally:
        scraper.close()

    mock_client_fail = MagicMock(spec=SafeHttpClient)
    mock_client_fail.request.side_effect = OSError("socket down")
    scraper_fail = BlindScraper(client=mock_client_fail, cache_fallback=False)
    try:
        assert scraper_fail.fetch_topic_posts(topic_name="자동차", max_pages=1) == []
    finally:
        scraper_fail.close()


def test_blind_fetch_post_detail_handles_request_exception_with_cache_fallback() -> None:
    """fetch_post_detail catches client.request exceptions and falls back to post_cache."""
    url = "https://www.teamblind.com/kr/post/atto3-999"
    cached = {"url": url, "title": "캐시 제목", "body": "캐시 본문 내용입니다", "comments": []}

    mock_client = MagicMock(spec=SafeHttpClient)
    mock_client.request.side_effect = ConnectionError("network reset")
    scraper = BlindScraper(client=mock_client, cache_fallback=False)
    try:
        assert scraper.fetch_post_detail(url) == {}
        scraper.post_cache[url] = cached
        assert scraper.fetch_post_detail(url) == cached
    finally:
        scraper.close()


def test_blind_parse_post_detail_empty_company_span_falls_back_to_author_info() -> None:
    """Whitespace/empty <span class='company'> must fall back to <div class='author-info'><span>."""
    html_doc = """
    <html><body>
      <h1 class="article-title">아토3 주차 센서 경고음 오류</h1>
      <span class="company">   <i></i> </span>
      <div class="author-info"><div class="avatar"></div><span>현대자동차</span></div>
      <div class="article-content">지하주차장 진입 시 초음파 센서가 계속 울립니다.</div>
    </body></html>
    """
    scraper = BlindScraper(client=MagicMock(spec=SafeHttpClient), cache_fallback=False)
    try:
        detail = scraper.parse_post_detail(html_doc, "https://www.teamblind.com/kr/post/p-55")
        assert detail["company"] == "현대자동차"
        assert detail["author_badge"] == "현대자동차"
    finally:
        scraper.close()


def test_blind_extract_complaint_records_normalizes_board_name_and_surrogates() -> None:
    """extract_complaint_records safely defaults empty/None board_name and strips lone surrogates."""
    scraper = BlindScraper(client=MagicMock(spec=SafeHttpClient), cache_fallback=False)
    try:
        post_data = {
            "url": "https://www.teamblind.com/kr/post/atto3-777",
            "title": "BYD 아토3 급속\ud800 충전 튕김",
            "body": "고속도로 휴게소 환경부 급속 충전기에서 자꾸 세션이 튕깁니다.\ud800",
            "company": "기아\ud800",
            "published_at": "2026-12-25\ud800",
            "comments": ["[삼성\ud800] 저도 완속 충전 중 커넥터 물림 현상 겪었습니다."],
        }
        recs = scraper.extract_complaint_records(post_data, board_name="")
        assert len(recs) == 2
        assert recs[0].board_name == "블라인드 자동차"
        assert recs[1].board_name == "블라인드 자동차"
        for rec in recs:
            json.dumps(rec.to_dict(), ensure_ascii=False).encode("utf-8")
    finally:
        scraper.close()
