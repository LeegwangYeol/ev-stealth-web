"""Regression tests for be-crawlers-sites swarm audit fixes (2026-12-26)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from crawlers.bobaedream import BobaeDreamCrawler
from crawlers.dcinside import DCInsideCrawler
from utils.http_client import SafeHttpClient


def test_dcinside_crawl_posts_by_keyword_lsp_limit_and_pages_kwarg() -> None:
    """DCInsideCrawler.crawl_posts_by_keyword supports BaseCrawler positional limit, pages kwarg, and non-iterable fallback."""
    mock_client = MagicMock(spec=SafeHttpClient)
    crawler = DCInsideCrawler(client=mock_client)
    try:
        sample_posts = [
            {"post_id": "101", "gallery_id": "car_new1", "title": "게시글 1"},
            {"post_id": "102", "gallery_id": "car_new1", "title": "게시글 2"},
            {"post_id": "103", "gallery_id": "car_new1", "title": "게시글 3"},
        ]

        with patch.object(crawler, "search_gallery", return_value=sample_posts) as mock_search:
            res = crawler.crawl_posts_by_keyword("아이오닉", 2, pages=3)
            assert len(res) == 2
            assert [p["post_id"] for p in res] == ["101", "102"]
            mock_search.assert_called_once_with("car_new1", "아이오닉", pages=3, limit=2)

        with patch.object(crawler, "search_gallery", return_value=sample_posts[:1]) as mock_search:
            res_non_iter = crawler.crawl_posts_by_keyword("아이오닉", galleries=object())
            assert len(res_non_iter) == 1
            assert mock_search.call_count == 2

        with patch.object(crawler, "search_gallery", return_value=sample_posts) as mock_search:
            assert crawler.crawl_posts_by_keyword("아이오닉", float("nan")) == []
            mock_search.assert_not_called()
    finally:
        crawler.close()


def test_bobaedream_crawl_posts_by_keyword_non_finite_positional_limit() -> None:
    """BobaeDreamCrawler.crawl_posts_by_keyword handles nan/inf positional limit without ValueError/OverflowError."""
    mock_client = MagicMock(spec=SafeHttpClient)
    crawler = BobaeDreamCrawler(client=mock_client)
    try:
        with patch.object(crawler, "search_board", return_value=[]) as mock_search:
            assert crawler.crawl_posts_by_keyword("아이오닉", float("nan")) == []
            mock_search.assert_not_called()

            assert crawler.crawl_posts_by_keyword("아이오닉", -5.0) == []
            mock_search.assert_not_called()

            assert crawler.crawl_posts_by_keyword("아이오닉", float("inf")) == []
            assert mock_search.call_count == 3
    finally:
        crawler.close()


def test_dcinside_ginfo2_date_fallback_ignores_ipv4_and_truncated_numbers() -> None:
    """ginfo/ginfo2 date fallback must not misparse 4-part IPv4 or 3-digit segments as YY.MM.DD."""
    mock_client = MagicMock(spec=SafeHttpClient)
    crawler = DCInsideCrawler(client=mock_client)
    try:
        html_with_ip = """
        <html>
        <body>
          <span class="title_subject">모바일 날짜 파싱 테스트</span>
          <ul class="ginfo2">
            <li>ㅇㅇ(58.12.11.4)</li>
            <li>버전 26.09.123</li>
            <li>26.09.08 14:20</li>
          </ul>
          <div class="thum-txtin">정상적인 본문 내용입니다.</div>
        </body>
        </html>
        """
        detail = crawler.parse_post_detail(
            html_with_ip,
            "https://m.dcinside.com/board/electriccar/5555",
            gallery_id="electriccar",
            post_id="5555",
        )
        assert detail["created_at"].startswith("2026-09-08T14:20:00")

        html_trailing_dot = """
        <html>
        <body>
          <span class="title_subject">끝점 날짜 파싱 테스트</span>
          <ul class="ginfo2">
            <li>ㅇㅇ(58.12.11.4)</li>
            <li>26.09.08.</li>
          </ul>
          <div class="thum-txtin">정상적인 본문 내용입니다.</div>
        </body>
        </html>
        """
        detail_dot = crawler.parse_post_detail(
            html_trailing_dot,
            "https://m.dcinside.com/board/electriccar/5556",
            gallery_id="electriccar",
            post_id="5556",
        )
        assert detail_dot["created_at"].startswith("2026-09-08T12:00:00")
    finally:
        crawler.close()
