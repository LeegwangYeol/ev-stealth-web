"""Regression and adversarial tests for crawler, scraper, and filter pipeline fixes (2026-11-30)."""

import json
import math
import time
import unittest
from unittest.mock import MagicMock

from crawlers.base_crawler import _find_tag_end
from crawlers.bobaedream import BobaeDreamCrawler, clean_title_text
from crawlers.dcinside import DCInsideCrawler
import crawlers.bobaedream as bd_crawler_mod
import crawlers.dcinside as dc_crawler_mod
from filters.defect_classifier import DefectClassifier
from filters.spam_filter import SpamFilter
from filters.vehicle_matcher import BRAND_BYD, BRAND_HYUNDAI, extract_vehicle_info
from scrapers.blind_scraper import BlindScraper, _is_deleted_next_post
from scrapers.bobaedream_scraper import BobaedreamScraper
from scrapers.cafe_forum_miner import CafeForumMiner
from scrapers.common_utils import (
    ComplaintRecord,
    SafeHttpClient,
    clean_html_text,
    encode_euc_kr_query,
    robust_decode,
)
from scrapers.dcinside_scraper import DCInsideScraper


class TestCrawlerFixes20261130(unittest.TestCase):
    """Verify crawler ReDoS, quote-aware tag end, surrogate, esno masking, and circuit-breaker fixes."""

    def test_dcinside_title_suffix_regex_linear_on_adversarial_input(self) -> None:
        crawler = DCInsideCrawler(client=MagicMock(spec=SafeHttpClient))
        adv_title = "- " + ("갤러리" * 5000) + "-"
        html_doc = f"<html><head><title>{adv_title}</title></head><body><div class='write_div'>본문 테스트</div></body></html>"
        t0 = time.perf_counter()
        detail = crawler.parse_post_detail(html_doc, "https://gall.dcinside.com/board/view/?id=car_new1&no=101")
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.25)
        self.assertIsInstance(detail["title"], str)

        sub_html = "<html><head><title>아이오닉5 - 주행 후기 - 전기차 갤러리</title></head><body><div class='write_div'>본문</div></body></html>"
        sub_detail = crawler.parse_post_detail(sub_html, "https://gall.dcinside.com/board/view/?id=electriccar&no=102")
        self.assertEqual(sub_detail["title"], "아이오닉5 - 주행 후기")

    def test_quote_aware_tag_end_handles_gt_in_attributes(self) -> None:
        self.assertEqual(_find_tag_end('<div data-expr="a > b" class="bodyCont">', 4), 39)
        self.assertEqual(_find_tag_end('<div class="unclosed>text', 4), 20)

        bd = BobaeDreamCrawler(client=MagicMock(spec=SafeHttpClient))
        detail = bd.parse_post_detail(
            '<html><body><div data-expr="a > b" class="bodyCont">실제 본문입니다</div></body></html>',
            "https://www.bobaedream.co.kr/view?code=electric&No=101",
            board_code="electric",
            post_id="101",
        )
        self.assertEqual(detail["content"], "실제 본문입니다")

        items = bd.parse_list_page(
            '<a title="EV6 > IONIQ5" href="/view?code=electric&No=101">전기차 비교 글</a>',
            "electric",
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["post_id"], "101")

        dc = DCInsideCrawler(client=MagicMock(spec=SafeHttpClient))
        dc_items = dc.parse_gallery_list(
            '<table><tr data-expr="x > y" class="ub-content us-post" data-no="555">'
            '<td data-info="1 > 2" class="gall_tit"><a href="/board/view/?id=car_new1&no=555">실제 제목입니다</a></td>'
            "</tr></table>",
            "car_new1",
        )
        self.assertEqual(len(dc_items), 1)
        self.assertEqual(dc_items[0]["post_id"], "555")

    def test_crawler_lone_surrogate_sanitization(self) -> None:
        dc = DCInsideCrawler(client=MagicMock(spec=SafeHttpClient))
        comments = dc.parse_comment_json('{"comments":[{"memo":"테스트\\ud800댓글"}]}')
        self.assertEqual(len(comments), 1)
        serialized = json.dumps(comments, ensure_ascii=False)
        serialized.encode("utf-8")

        cleaned_title = clean_title_text("제목\ud800테스트")
        cleaned_title.encode("utf-8")

        bd = BobaeDreamCrawler(client=MagicMock(spec=SafeHttpClient))
        bd_detail = bd.parse_post_detail(
            '<div class="bodyCont">본문\ud800내용</div>',
            "https://www.bobaedream.co.kr/view?code=electric&No=102",
        )
        json.dumps(bd_detail, ensure_ascii=False).encode("utf-8")

        dc_detail = dc.parse_post_detail(
            '<span class="title_subject">제목\ud800테스트</span><div class="write_div">본문\ud800내용</div>',
            "https://gall.dcinside.com/board/view/?id=car_new1&no=102",
        )
        json.dumps(dc_detail, ensure_ascii=False).encode("utf-8")

    def test_extract_esno_token_ignores_commented_input(self) -> None:
        dc = DCInsideCrawler(client=MagicMock(spec=SafeHttpClient))
        html_doc = (
            '<!-- <input type="hidden" id="e_s_n_o" value="stale_comment_token"> -->'
            '<input type="hidden" id="e_s_n_o" value="real_active_token">'
        )
        self.assertEqual(dc.extract_esno_token(html_doc), "real_active_token")

        js_only = '<!-- <input id="e_s_n_o" value="stale"> --><script>var e_s_n_o = "js_token";</script>'
        self.assertEqual(dc.extract_esno_token(js_only), "js_token")

    def test_dcinside_fetch_post_short_circuits_on_503_circuit_open(self) -> None:
        mock_client = MagicMock(spec=SafeHttpClient)
        mock_client.get.return_value = (503, "", b"")
        mock_client.is_circuit_open.return_value = True
        dc = DCInsideCrawler(client=mock_client)
        res = dc.fetch_post("https://gall.dcinside.com/board/view/?id=car_new1&no=12345", post_id="12345")
        self.assertIsNone(res)
        self.assertEqual(mock_client.get.call_count, 1)

    def test_legacy_dotall_regex_constants_removed(self) -> None:
        for name in (
            "RE_HTML_COMMENTS",
            "RE_SCRIPT_STYLE",
            "RE_COMMENT_OR_SCRIPT",
            "RE_UB_CONTENT_ROW",
            "RE_ALL_TR",
            "RE_GALL_TIT_CELL",
            "RE_ANCHOR_TAG",
            "RE_REPLY_NUM",
        ):
            self.assertFalse(hasattr(dc_crawler_mod, name), f"Unexpected legacy regex {name}")
        for name in ("RE_HTML_COMMENTS", "RE_SCRIPT_STYLE", "RE_COMMENT_OR_SCRIPT"):
            self.assertFalse(hasattr(bd_crawler_mod, name), f"Unexpected legacy regex {name}")


class TestScraperFixes20261130(unittest.TestCase):
    """Verify scraper HTML cleaning, validation, seed normalization, and ReDoS fixes."""

    def test_clean_html_text_handles_long_attributes_and_unclosed_tags_in_linear_time(self) -> None:
        long_attr_html = '<div data-big="' + ("a" * 2500) + '">hello</div>'
        self.assertEqual(clean_html_text(long_attr_html), "hello")

        t0 = time.perf_counter()
        self.assertEqual(clean_html_text("<a " * 4000), "")
        self.assertEqual(clean_html_text("<!-- " * 4000 + "<div>ok</div>"), "")
        self.assertEqual(clean_html_text("<!-- " * 4000 + "--><div>ok</div>"), "ok")
        self.assertLess(time.perf_counter() - t0, 0.35)

    def test_blind_scraper_linear_comments_og_deleted_guard_and_next_data_edges(self) -> None:
        scraper = BlindScraper(client=MagicMock(spec=SafeHttpClient))

        unclosed_divs = '<div class="comment-item">댓글 내용입니다 꽤 길어요' * 1500
        t0 = time.perf_counter()
        res_divs = scraper.parse_post_detail(
            f'<h1 class="article-title">제목</h1>{unclosed_divs}',
            "https://www.teamblind.com/kr/post/test-1",
        )
        self.assertLess(time.perf_counter() - t0, 0.5)
        self.assertEqual(len(res_divs["comments"]), 1500)

        unclosed_ps = '<p class="comment-text">짧은 테스트 댓글' * 2000
        t0 = time.perf_counter()
        scraper.parse_post_detail(
            f'<h1 class="article-title">제목</h1>{unclosed_ps}',
            "https://www.teamblind.com/kr/post/test-2",
        )
        self.assertLess(time.perf_counter() - t0, 0.5)

        deleted_with_og = (
            '<html><head><meta property="og:description" content="직장인들의 솔직한 익명 커뮤니티 블라인드에서 다양한 이야기를 확인해보세요.">'
            "</head><body><p>삭제된 게시물입니다.</p></body></html>"
        )
        self.assertEqual(scraper.parse_post_detail(deleted_with_og, "https://www.teamblind.com/kr/post/del-1"), {})

        unquoted_next = (
            '<script id=__NEXT_DATA__ type="application/json">'
            '{"props":{"pageProps":{"article":{"title":"아이오닉5 후기","body":"충전 튕김 발생했습니다"}}}}'
            "</script>"
        )
        parsed = scraper.parse_post_detail(unquoted_next, "https://www.teamblind.com/kr/post/next-1")
        self.assertEqual(parsed["title"], "아이오닉5 후기")

        self.assertFalse(_is_deleted_next_post({"isDeleted": float("nan")}))

    def test_blind_scraper_strips_company_badge_before_vehicle_classification(self) -> None:
        scraper = BlindScraper(client=MagicMock(spec=SafeHttpClient))
        recs = scraper.extract_complaint_records({
            "url": "https://www.teamblind.com/kr/post/ev-99",
            "title": "아이오닉5 충전 문의",
            "body": "짧음",
            "comments": ["[테슬라] 아이오닉5 충전 튕김 현상 겪어보셨나요? 저도 걱정됩니다"],
        })
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].target_vehicle, "Hyundai Ioniq 5")
        self.assertEqual(recs[0].platform_metadata.get("author_badge"), "테슬라")

    def test_complaint_record_and_seed_and_miner_validation(self) -> None:
        ws_rec = ComplaintRecord(
            id="   ",
            platform="blind",
            board_name="   ",
            post_url="javascript:alert(1)",
            post_title="   ",
            target_vehicle="   ",
            category="charging",
            defect_topic="   ",
            raw_quote="충전 튕김 현상 발생",
            slang_terms=["  ", 123],  # type: ignore[list-item]
        )
        ok, errs = ws_rec.validate()
        self.assertFalse(ok)
        self.assertGreaterEqual(len(errs), 7)

        miner = CafeForumMiner(client=MagicMock(spec=SafeHttpClient))
        rec = miner.normalize_record({
            "id": "   ",
            "board_name": "   ",
            "post_url": "https://cafe.naver.com/ev/123",
            "post_title": "   ",
            "target_vehicle": "   ",
            "category": "charging",
            "defect_topic": "   ",
            "raw_quote": "급속 충전 중 충전 튕김 에러가 발생했습니다",
        })
        self.assertIsNotNone(rec)
        assert rec is not None
        self.assertTrue(rec.validate()[0])
        self.assertTrue(rec.id.strip())
        self.assertEqual(rec.board_name, "전기차 커뮤니티")

        blind_seeds = BlindScraper().load_seed_records(50)
        bobae_seeds = BobaedreamScraper().load_seed_records(50)
        self.assertGreater(len(blind_seeds), 0)
        self.assertGreater(len(bobae_seeds), 0)
        self.assertTrue(all(r.validate()[0] for r in blind_seeds))
        self.assertTrue(all(r.validate()[0] for r in bobae_seeds))

    def test_dcinside_scraper_nested_tr_deleted_notices_and_comment_stubs(self) -> None:
        scraper = DCInsideScraper(client=MagicMock(spec=SafeHttpClient))
        nested_list = (
            '<table><tr class="ub-content us-post" data-no="777">'
            '<td><table><tr><td>배지</td></tr></table></td>'
            '<td class="gall_tit ub-word"><a href="/mgallery/board/view/?id=tesla&no=777">모델Y 단차 후기</a></td>'
            "</tr></table>"
        )
        items = scraper.parse_gallery_list(nested_list, "tesla")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["post_id"], "777")

        for msg in ("삭제된 게시글입니다.", "삭제된 글입니다.", "존재하지 않는 게시글입니다."):
            self.assertEqual(
                scraper.parse_post_detail(f"<html><body><p>{msg}</p></body></html>", "https://gall.dcinside.com/1", "tesla", "1"),
                {},
            )

        dom_with_deleted_cmt = (
            '<span class="title_subject">충전 후기</span>'
            '<div class="write_div">충전 튕김 현상 겪으신 분 있나요? 꽤 자주 그러네요.</div>'
            '<p class="usertxt">삭제된 댓글입니다.</p>'
            '<p class="usertxt">저도 어제 동일한 현상 겪었습니다.</p>'
        )
        detail = scraper.parse_post_detail(dom_with_deleted_cmt, "https://gall.dcinside.com/1", "tesla", "1")
        self.assertEqual(detail["comments"], ["저도 어제 동일한 현상 겪었습니다."])

    def test_bobaedream_scraper_nested_dd_and_linear_regexes(self) -> None:
        scraper = BobaedreamScraper(client=MagicMock(spec=SafeHttpClient))
        html_doc = (
            '<strong class="title">아이오닉5 후기</strong>'
            '<div class="bodyCont">본문 내용이 충분히 길게 들어갑니다.</div>'
            '<dd class="comment">원댓글 내용입니다.<dd class="reply">대댓글 내용입니다.</dd></dd>'
        )
        detail = scraper.parse_post_detail(html_doc, "https://www.bobaedream.co.kr/view?code=electric&No=10")
        self.assertEqual(len(detail["comments"]), 1)
        self.assertIn("원댓글 내용입니다.", detail["comments"][0])

        t0 = time.perf_counter()
        scraper.parse_board_list('<a href="/view?code=electric&No=1">제목' * 2000, "electric")
        scraper.parse_search_results('<dt><a href="/view?code=electric&No=1">제목' * 2000)
        CafeForumMiner(client=MagicMock(spec=SafeHttpClient)).parse_pomppu_list(
            '<a href="/zboard/view.php?id=car&no=1">제목' * 2000
        )
        self.assertLess(time.perf_counter() - t0, 0.5)

    def test_scraper_surrogate_encoding_safety(self) -> None:
        encoded = encode_euc_kr_query({"k\ud800": "v\ud800"})
        self.assertIsInstance(encoded, bytes)
        self.assertNotIn("\ud800", robust_decode("abc\ud800def"))


class TestFilterFixes20261130(unittest.TestCase):
    """Verify defect classifier, vehicle matcher, and spam filter fixes."""

    def test_defect_classifier_negation_and_appliance_fixes(self) -> None:
        clf = DefectClassifier()

        r1 = clf.classify("원페달 먹통 해결안함 센터 최악 내 차 운전 중 식겁")
        self.assertTrue(r1.is_authentic_defect)
        self.assertLess(r1.sentiment_polarity, 0.0)

        r2 = clf.classify("내 차 아이오닉5 히터 먹통 21도 설정해도 찬바람만 나옴")
        self.assertTrue(r2.is_authentic_defect)
        self.assertLess(r2.sentiment_polarity, 0.0)

        r3 = clf.classify("내 차 모델3 단차뿐만 아니라 승차감도 별로네요")
        s3 = clf.evaluate_stage3_scoping("내 차 모델3 단차뿐만 아니라 승차감도 별로네요")
        self.assertNotIn("단차", s3["negated_defects"])
        self.assertLess(r3.sentiment_polarity, 0.0)

        r4 = clf.classify("내 차 아이오닉5 누수 안 되고 아주 양품입니다")
        self.assertFalse(r4.is_authentic_defect)
        self.assertGreater(r4.sentiment_polarity, 0.0)

        r5 = clf.classify("캠핑용 전기밥솥을 내 차 트렁크에 실었어요")
        self.assertFalse(r5.is_authentic_defect)

        r6 = clf.classify("내 차 주행 중 모터에서 밥솥 소리 올라오고 잡소리 심해요")
        self.assertTrue(r6.is_authentic_defect)

    def test_vehicle_matcher_comparative_affinity_and_byd_han(self) -> None:
        self.assertEqual(
            extract_vehicle_info("모델3보다 아이오닉5가 단차 심하네요"),
            (BRAND_HYUNDAI, "아이오닉5"),
        )
        self.assertEqual(
            extract_vehicle_info("모델3랑 비교하다가 결국 아이오닉5 출고했는데 ICCU 터졌어요"),
            (BRAND_HYUNDAI, "아이오닉5"),
        )

        self.assertNotEqual(extract_vehicle_info("비야디 한 3천만원대 출시 전망"), (BRAND_BYD, "한"))
        self.assertNotEqual(extract_vehicle_info("BYD 한도 초과로 구매 못함"), (BRAND_BYD, "한"))
        self.assertEqual(extract_vehicle_info("비야디 한은 세단입니다"), (BRAND_BYD, "한"))
        self.assertEqual(extract_vehicle_info("비야디 한 플래그십"), (BRAND_BYD, "한"))

    def test_spam_filter_owner_questions_slang_flaming_and_mechanic_quotes(self) -> None:
        sf = SpamFilter()

        self.assertFalse(sf.is_spam("내 차 충전이 안 돼서 사업소 입고했는데 원인이 뭔지 궁금해요"))
        self.assertFalse(sf.is_spam("내 차 아이오닉5 주행 중 가속이 안 되는데 원래 이런 건지 궁금합니다"))
        self.assertTrue(sf.is_spam("아이오닉5 살까요? 충전 속도 어떤지 궁금해요"))

        self.assertFalse(sf.is_spam("내 차 테슬라 또 벽돌됐네 ㅋㅋ 개슬라 진짜"))

        self.assertFalse(sf.is_spam("블루핸즈 정비사 말에 따르면 내 차 ICCU 고장이라는데 부품이 없대요"))
        self.assertTrue(sf.is_spam("[단독] 국토교통부에 따르면 현대차 아이오닉5 리콜 발표를 전했다."))


if __name__ == "__main__":
    unittest.main()
