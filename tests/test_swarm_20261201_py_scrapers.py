"""
Regression tests for py-scrapers Infinite Evolution audit & fixes (2026-12-01).
"""

from __future__ import annotations

import os
import sys
import time
import unittest
from unittest.mock import MagicMock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import run_scraper
from scrapers.blind_scraper import BlindScraper
from scrapers.bobaedream_scraper import BobaedreamScraper
from scrapers.cafe_forum_miner import CafeForumMiner
from scrapers.common_utils import (
    SafeHttpClient,
    attrs_has_class,
    extract_all_balanced_tag_contents,
    extract_balanced_tag_content,
    extract_first_balanced_tag,
    extract_meta_content,
    extract_tag_attr,
    normalize_scraper_url,
    strip_non_body_html,
)
from scrapers.dcinside_scraper import DCInsideScraper


class TestLinearHtmlParsing20261201(unittest.TestCase):
    """Ensure all HTML helpers and scraper parsers run in O(N) time on adversarial inputs."""

    def test_common_utils_linear_time_on_unclosed_tags_and_comments(self) -> None:
        n = 5000
        t0 = time.perf_counter()
        res_strip_c = strip_non_body_html("<!-- " * n + "<div>ok</div>")
        res_strip_h = strip_non_body_html("<head " * n + "<div>ok</div>")
        res_meta = extract_meta_content("<meta " * n + '<meta property="og:title" content="정상">', "og:title")
        res_enc = SafeHttpClient._detect_encoding("text/html", b"<!-- " * 3000 + b'<meta charset="euc-kr">')
        res_bal_c = extract_balanced_tag_content(
            '<div class="bodyCont">' + ("<!-- " * n) + "</div>",
            r'<div\b[^>]*\bclass=["\'][^"\']*\bbodyCont\b[^"\']*["\'][^>]*>',
        )
        res_bal_s = extract_balanced_tag_content(
            '<div class="bodyCont">' + ("<script>" * n) + "</div>",
            r'<div\b[^>]*\bclass=["\'][^"\']*\bbodyCont\b[^"\']*["\'][^>]*>',
        )
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.35)
        self.assertIn("<div>ok</div>", res_strip_c)
        self.assertIn("<div>ok</div>", res_strip_h)
        self.assertEqual(res_meta, "정상")
        self.assertEqual(res_enc, "euc-kr")
        self.assertIn("<!--", res_bal_c)
        self.assertTrue(res_bal_s.startswith("<script>"))
        self.assertEqual(
            extract_balanced_tag_content(
                '<div class="bodyCont"><script>var s = "</div>";</script>실제본문</div>',
                r'<div\b[^>]*\bclass=["\'][^"\']*\bbodyCont\b[^"\']*["\'][^>]*>',
            ),
            '<script>var s = "</div>";</script>실제본문',
        )

    def test_scrapers_linear_time_on_adversarial_unclosed_tags(self) -> None:
        n = 5000
        blind = BlindScraper(client=MagicMock(spec=SafeHttpClient))
        bobae = BobaedreamScraper(client=MagicMock(spec=SafeHttpClient))
        miner = CafeForumMiner(client=MagicMock(spec=SafeHttpClient))
        dc = DCInsideScraper(client=MagicMock(spec=SafeHttpClient))
        try:
            t0 = time.perf_counter()
            self.assertEqual(blind.parse_topic_feed("<a " * n), [])
            blind.parse_post_detail("<span " * n + "<h1 " * n + "<p " * n, "https://www.teamblind.com/kr/post/1")
            self.assertEqual(bobae.parse_board_list("<a " * n, "electric"), [])
            self.assertEqual(bobae.parse_search_results("<dt " * n), [])
            bobae.parse_post_detail("<strong " * n + "<span " * n, "https://www.bobaedream.co.kr/view?code=electric&No=1")
            self.assertEqual(miner.parse_pomppu_list("<a " * n), [])
            self.assertEqual(miner.parse_clien_list("<a " * n), [])
            self.assertEqual(dc.parse_gallery_list('<tr data-no="1">' + "<td " * n + "</tr>", "ev"), [])
            dc.parse_post_detail("<span " * n + "<input " * n, "https://gall.dcinside.com/1", "ev", "1")
            elapsed = time.perf_counter() - t0
            self.assertLess(elapsed, 0.5)
        finally:
            blind.close()
            bobae.close()
            miner.close()
            dc.close()

    def test_tag_helpers_quote_aware_and_include_unclosed(self) -> None:
        self.assertEqual(extract_tag_attr('data-x="a > b" href="/kr/post/1"', "href"), "/kr/post/1")
        self.assertTrue(attrs_has_class('class="foo bar"', "bar"))
        self.assertFalse(attrs_has_class('data-class="bar"', "bar"))
        html_doc = '<a href="/1" title="1 > 2">첫번째</a><a href="/2">미닫힘'
        closed_only = extract_all_balanced_tag_contents(
            html_doc, "a", lambda _a: True, include_unclosed=False
        )
        self.assertEqual(closed_only, ["첫번째"])
        first_inner = extract_first_balanced_tag(html_doc, "a", lambda _a: True)
        self.assertEqual(first_inner, "첫번째")


class TestScraperEdgeCases20261201(unittest.TestCase):
    """Verify Blind, Bobae, Miner, DCInside, and run_scraper edge-case fixes."""

    def test_blind_whitespace_topic_slug_and_bracketed_company_badge(self) -> None:
        mock_client = MagicMock(spec=SafeHttpClient)
        mock_client.request.return_value = (200, "", b"")
        blind = BlindScraper(client=mock_client, cache_fallback=False)
        try:
            blind.fetch_topic_posts(topic_name="   ")
            called_url = mock_client.request.call_args[0][0]
            self.assertTrue(called_url.endswith("/topics/%EC%9E%90%EB%8F%99%EC%B0%A8"))

            next_feed = {
                "props": {
                    "pageProps": {
                        "articles": [
                            {"id": "101", "title": "아토3 충전 후기", "slug": "  /kr/post/atto3-101  "}
                        ]
                    }
                }
            }
            feed_items = blind.parse_topic_feed(f'<script id="__NEXT_DATA__">{__import__("json").dumps(next_feed)}</script>')
            self.assertEqual(len(feed_items), 1)
            self.assertEqual(feed_items[0]["url"], "https://www.teamblind.com/kr/post/atto3-101")

            next_detail = {
                "props": {
                    "pageProps": {
                        "article": {
                            "title": "아이오닉5 충전 후기",
                            "body": "급속 충전 중 튕김 현상이 매우 자주 발생합니다",
                            "user": {"companyName": "   "},
                            "comments": [
                                {"body": "저도 급속 충전 튕김 겪었습니다", "user": {"companyName": "현대[자동차]"}}
                            ],
                        }
                    }
                }
            }
            detail = blind.parse_post_detail(
                f'<script id="__NEXT_DATA__">{__import__("json").dumps(next_detail)}</script>',
                "https://www.teamblind.com/kr/post/atto3-101",
            )
            self.assertEqual(detail["company"], "블라인드 인증유저")
            recs = blind.extract_complaint_records(detail)
            self.assertEqual(len(recs), 2)
            self.assertEqual(recs[1].platform_metadata["author_badge"], "현대자동차")
        finally:
            blind.close()

    def test_bobaedream_whitespace_board_and_quote_aware_search_results(self) -> None:
        mock_client = MagicMock(spec=SafeHttpClient)
        mock_client.request.return_value = (200, "", b"")
        bobae = BobaedreamScraper(client=mock_client, cache_fallback=False)
        try:
            bobae.search_board("   ", "BYD", s_key="   ")
            called_url = mock_client.request.call_args[0][0]
            self.assertIn("code=national", called_url)
            self.assertIn("s_key=sub_bod", called_url)

            search_html = '<dl><dt data-x="1 > 2"><a title="a > b" href="/view?code=electric&No=55">보배드림 충전 후기</a></dt></dl>'
            items = bobae.parse_search_results(search_html)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["post_no"], "55")
            self.assertEqual(items[0]["title"], "보배드림 충전 후기")
        finally:
            bobae.close()

    def test_cafe_forum_miner_int_id_cross_page_dedup_and_bad_port(self) -> None:
        mock_client = MagicMock(spec=SafeHttpClient)
        miner = CafeForumMiner(client=mock_client, cache_fallback=False)
        try:
            miner.parse_pomppu_list = MagicMock(side_effect=[
                [{"post_no": 100, "url": "https://www.ppomppu.co.kr/zboard/view.php?id=car&no=100", "title": "제목1"}],
                [{"post_no": 100, "url": "https://www.ppomppu.co.kr/zboard/view.php?id=car&no=100", "title": "제목1"}],
            ])
            mock_client.request.return_value = (200, "<html></html>", b"")
            p_items = miner.mine_pomppu("아토3", max_pages=2)
            self.assertEqual(len(p_items), 1)

            miner.parse_clien_list = MagicMock(side_effect=[
                [{"post_id": 200, "url": "https://www.clien.net/service/board/cm_car/200", "title": "제목2"}],
                [{"post_id": 200, "url": "https://www.clien.net/service/board/cm_car/200", "title": "제목2"}],
            ])
            c_items = miner.mine_clien("아이오닉5", max_pages=2)
            self.assertEqual(len(c_items), 1)

            self.assertIsNone(
                miner.normalize_record({
                    "platform": "naver_cafe",
                    "post_url": "https://cafe.naver.com:badport/ev/1",
                    "raw_quote": "충전 중 튕김 현상이 반복적으로 발생합니다.",
                    "category": "charging",
                })
            )
            self.assertIsNone(normalize_scraper_url("https://www.teamblind.com:99999/kr/post/1", "https://www.teamblind.com"))
        finally:
            miner.close()

    def test_dcinside_nested_spans_headtext_sibling_and_esno(self) -> None:
        dc = DCInsideScraper(client=MagicMock(spec=SafeHttpClient))
        try:
            html_doc = (
                '<span class="title_headtext">[질문]</span> '
                '<span data-expr="a > b">아이오닉5 <span>충전</span> 후기</span>'
                '<td class="gall_writer"><span class="nickname">테스터</span><span class="ip">(1.2)</span></td>'
                '<span class="gall_date" title="2026.12.01 04:00:00">04:00</span>'
                '<span class="gall_count">조회 <em>88</em></span>'
                '<span class="gall_reply_num">추천 <span>4</span></span>'
                '<input data-x="1 > 2" value="tok_xyz" name="e_s_n_o" type="hidden">'
                '<div class="writing_view_box">충전 튕김 현상이 자주 발생합니다.</div>'
                '<p class="usertxt">저도 동일한 현상 겪었습니다.</p>'
            )
            detail = dc.parse_post_detail(
                html_doc,
                "https://gall.dcinside.com/mgallery/board/view/?id=electriccar&no=99",
                "electriccar",
                "99",
            )
            self.assertEqual(detail["title"], "아이오닉5 충전 후기")
            self.assertEqual(detail["author_badge"], "테스터 (1.2)")
            self.assertEqual(detail["published_at"], "2026-12-01 04:00:00")
            self.assertEqual(detail["view_count"], 88)
            self.assertEqual(detail["upvote_count"], 4)
            self.assertEqual(detail["e_s_n_o"], "tok_xyz")
            self.assertEqual(detail["comments"], ["저도 동일한 현상 겪었습니다."])
        finally:
            dc.close()

    def test_run_scraper_harvest_dedup_and_lowercase_z_date(self) -> None:
        self.assertEqual(run_scraper.parse_target_date("2026-12-01T04:00:00z"), "2026-12-01T04:00:00+00:00")

        bobae = MagicMock()
        bobae.crawl_board.side_effect = [
            [{"post_id": "1", "board_code": "national", "url": "https://www.bobaedream.co.kr/view?code=national&No=1"}],
            [],
            [],
        ]
        bobae.crawl_posts_by_keyword.return_value = [
            {"post_id": "1", "board_code": "national", "url": "https://www.bobaedream.co.kr/view?code=national&No=1"},
            {"post_id": "2", "board_code": "electric", "url": "https://www.bobaedream.co.kr/view?code=electric&No=2"},
        ]

        dc = MagicMock()
        dc.crawl_gallery.side_effect = [
            [{"post_id": "10", "gallery_id": "car_new1", "url": "https://gall.dcinside.com/board/view/?id=car_new1&no=10"}],
            [{"post_id": "10", "gallery_id": "electriccar", "url": "https://gall.dcinside.com/mgallery/board/view/?id=electriccar&no=10"}],
            [],
            [],
            [],
        ]
        dc.crawl_posts_by_keyword.return_value = [
            {"post_id": "10", "gallery_id": "car_new1", "url": "https://gall.dcinside.com/board/view/?id=car_new1&no=10"},
        ]

        pipeline = run_scraper.ScraperPipeline(
            bobae_crawler=bobae,
            dc_crawler=dc,
            defect_filter=MagicMock(),
            enable_cache=False,
        )
        try:
            b_posts = pipeline.harvest_bobaedream(limit=5)
            d_posts = pipeline.harvest_dcinside(limit=5)
            self.assertEqual([p["post_id"] for p in b_posts], ["1", "2"])
            self.assertEqual(len(d_posts), 2)
        finally:
            pipeline.close()


if __name__ == "__main__":
    unittest.main()
