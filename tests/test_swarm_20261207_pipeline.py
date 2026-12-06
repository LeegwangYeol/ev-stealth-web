"""Regression tests for 2026-12-07 Backend-Pipeline audit remediations."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from crawlers.bobaedream import BobaeDreamCrawler
from crawlers.dcinside import DCInsideCrawler
from filters.defect_classifier import DefectClassifier
from filters.slang_lexicon import SLANG_CATALOG, find_matching_slang, matches_slang_entry
from filters.spam_filter import SpamFilter
from filters.vehicle_matcher import extract_vehicle_info
import scrapers.blind_scraper as blind_scraper_mod
from scrapers.blind_scraper import BlindScraper
import scrapers.bobaedream_scraper as bobaedream_scraper_mod
from scrapers.bobaedream_scraper import BobaedreamScraper
from scrapers.common_utils import SafeHttpClient as ScraperSafeHttpClient
from scrapers.dcinside_scraper import DCInsideScraper


def test_bobaedream_crawler_truncated_response_preserves_cache() -> None:
    """BobaeDreamCrawler.fetch_post captures truncation before AJAX comments and protects _post_cache."""
    client = MagicMock()
    client.is_circuit_open.return_value = False
    client.last_response_truncated = False

    html_truncated = (
        '<html><body><div id="print_area">부분 본문 내용입니다</div>'
        '<script>var url="/board/cmt_list.php?code=national&No=101";</script>'
        '<a href="/board/cmt_list.php?code=national&No=101">cmt</a>'
        "</body></html>"
    )
    url = "https://www.bobaedream.co.kr/view?code=national&No=101"

    def fake_get(req_url, **kwargs):
        if "cmt" in req_url:
            # Subsequent AJAX request resets last_response_truncated to False
            client.last_response_truncated = False
            return (200, "<div>댓글</div>")
        client.last_response_truncated = True
        return (200, html_truncated)

    client.get.side_effect = fake_get

    crawler = BobaeDreamCrawler(client=client, cache_fallback=True)
    crawler.extract_ajax_comment_url = MagicMock(return_value="https://www.bobaedream.co.kr/cmt?No=101")
    crawler.fetch_ajax_comments = MagicMock(
        side_effect=lambda *a, **kw: (setattr(client, "last_response_truncated", False) or ["댓글 하나"])
    )
    try:
        # 1. Truncated response with no cache returns parsed detail without caching it
        res1 = crawler.fetch_post(url)
        assert res1 is not None
        assert "부분 본문" in res1["content"]
        assert crawler.get_cached_post(url) is None

        # 2. Truncated response with existing complete cache returns cached post and does not overwrite it
        good_detail = {
            "platform": "bobaedream",
            "post_id": "101",
            "url": url,
            "title": "완전한 제목",
            "content": "완전한 본문 내용",
            "comments": [],
        }
        crawler._store_cached_post(url, good_detail)
        res2 = crawler.fetch_post(url)
        assert res2 == good_detail
        assert crawler.get_cached_post(url) == good_detail

        # 3. Complete response updates cache normally
        def fake_get_complete(req_url, **kwargs):
            client.last_response_truncated = False
            return (200, '<html><body><div id="print_area">새 완전 본문입니다</div></body></html>')

        client.get.side_effect = fake_get_complete
        res3 = crawler.fetch_post(url)
        assert res3 is not None
        assert "새 완전 본문" in res3["content"]
        assert crawler.get_cached_post(url) == res3
    finally:
        crawler.close()


def test_dcinside_crawler_truncated_response_desktop_and_mobile() -> None:
    """DCInsideCrawler.fetch_post preserves _post_cache on truncated desktop and mobile responses."""
    client = MagicMock()
    client.is_circuit_open.return_value = False
    client.last_response_truncated = False

    desktop_url = "https://gall.dcinside.com/board/view/?id=electriccar&no=555"
    desktop_html = (
        '<span class="title_subject">부분 데스크톱 제목</span>'
        '<div class="write_div">부분 데스크톱 본문</div>'
        '<input type="hidden" id="e_s_n_o" value="abc123">'
    )

    def ajax_reset(*args, **kwargs):
        client.last_response_truncated = False
        return ["테스트 댓글"]

    crawler = DCInsideCrawler(client=client, cache_fallback=True)
    crawler.fetch_ajax_comments = MagicMock(side_effect=ajax_reset)
    try:
        # Desktop truncated without cache -> returns detail, does not cache
        def fake_desktop_trunc(req_url, **kwargs):
            client.last_response_truncated = True
            return (200, desktop_html)

        client.get.side_effect = fake_desktop_trunc
        d1 = crawler.fetch_post(desktop_url)
        assert d1 is not None
        assert "부분 데스크톱 본문" in d1["content"]
        assert crawler.get_cached_post(desktop_url) is None

        # Desktop truncated with cache -> returns cached post
        good_desktop = {"url": desktop_url, "title": "완전 데스크톱", "content": "완전 본문", "comments": []}
        crawler._store_cached_post(desktop_url, good_desktop)
        d2 = crawler.fetch_post(desktop_url)
        assert d2 == good_desktop

        # Mobile fallback truncated with cache -> returns cached post; without cache -> does not store
        mobile_url_only = "https://gall.dcinside.com/board/view/?id=electriccar&no=777"
        mobile_html = (
            '<span class="tit">부분 모바일 제목</span>'
            '<div class="thum-txtin">부분 모바일 본문</div>'
            '<input type="hidden" id="e_s_n_o" value="mob123">'
        )

        def fake_mobile_trunc(req_url, **kwargs):
            if "m.dcinside.com" in req_url:
                client.last_response_truncated = True
                return (200, mobile_html)
            client.last_response_truncated = False
            return (404, "")

        client.get.side_effect = fake_mobile_trunc
        m1 = crawler.fetch_post(mobile_url_only)
        assert m1 is not None
        assert "부분 모바일 본문" in m1["content"]
        assert crawler.get_cached_post(mobile_url_only) is None

        good_mobile = {"url": mobile_url_only, "title": "완전 모바일", "content": "완전 모바일 본문", "comments": []}
        crawler._store_cached_post(mobile_url_only, good_mobile)
        m2 = crawler.fetch_post(mobile_url_only)
        assert m2 == good_mobile
    finally:
        crawler.close()


def test_blind_scraper_date_fallback_default_output_and_keywords(tmp_path: Path) -> None:
    """BlindScraper validates fallback dates on clean text, writes inside repo root, and applies --keywords."""
    blind = BlindScraper(client=MagicMock(spec=ScraperSafeHttpClient), cache_fallback=False)
    try:
        html_doc = (
            "<html><body>"
            '<h1 class="article-title">아토3 주행 후기</h1>'
            '<img src="https://static.teamblind.com/2024/03/15/banner.png" alt="banner">'
            "<span>해상도 1920.99.01 테스트</span>"
            "<span>작성일 2026.07.04 12:30</span>"
            '<div class="article-content">주행 중 충전 오류가 자주 발생합니다 본문 길이 확보용 텍스트입니다.</div>'
            "</body></html>"
        )
        detail = blind.parse_post_detail(html_doc, "https://www.teamblind.com/kr/post/test-1")
        assert detail["published_at"] == "2026-07-04 12:30"
    finally:
        blind.close()

    captured = {}

    class _FakeBlindScraper:
        def __init__(self, *args, **kwargs):
            self.cache_fallback = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def fetch_topic_posts(self, topic_name="자동차", max_pages=1):
            return [
                {"url": "https://www.teamblind.com/kr/post/other-1", "title": "일반 세차 후기"},
                {"url": "https://www.teamblind.com/kr/post/byd-1", "title": "아토3 충전 튕김"},
            ]

        def fetch_post_detail(self, url):
            if "byd-1" in url:
                return {
                    "url": url,
                    "title": "아토3 충전 튕김",
                    "body": "급속 충전기 연결하면 계속 튕깁니다 너무 불편하네요.",
                    "comments": [],
                    "company": "현대",
                    "published_at": "2026-08-01",
                }
            return {
                "url": url,
                "title": "일반 세차 후기",
                "body": "아이오닉5 자동세차 했는데 충전구 문제 생겼어요.",
                "comments": [],
                "company": "기아",
                "published_at": "2026-08-01",
            }

        def extract_complaint_records(self, post_data):
            return [post_data["title"]]

    def fake_save(records, out_path):
        captured["records"] = records
        captured["out_path"] = out_path

    with (
        patch.object(blind_scraper_mod, "BlindScraper", _FakeBlindScraper),
        patch.object(blind_scraper_mod, "save_complaints_json", side_effect=fake_save),
        patch.object(sys, "argv", ["blind_scraper.py", "--keywords", "아토3"]),
    ):
        blind_scraper_mod.main()

    expected_default = str(PROJECT_ROOT / "data" / "blind_complaints.json")
    assert captured["out_path"] == expected_default
    assert captured["records"] == ["아토3 충전 튕김"]


def test_bobaedream_scraper_date_extraction_and_default_output() -> None:
    """BobaedreamScraper cleans raw HTML before fallback date matching, skips invalid ranges, and uses repo data/."""
    bobae = BobaedreamScraper(client=MagicMock(spec=ScraperSafeHttpClient), cache_fallback=False)
    try:
        html_doc = (
            "<html><body>"
            '<strong class="title">EV6 충전기 오류</strong>'
            '<img src="/2024/03/15/icon.png" alt="icon">'
            '<div class="bodyCont">코드 2025.99.88 확인 후 2026.08.15 09:00 서비스센터 입고했습니다 본문입니다.</div>'
            "</body></html>"
        )
        detail = bobae.parse_post_detail(html_doc, "https://www.bobaedream.co.kr/view?code=electric&No=99")
        assert detail["published_at"] == "2026-08-15 09:00"
    finally:
        bobae.close()

    captured = {}

    class _FakeBobaeScraper:
        def __init__(self, *args, **kwargs):
            self.cache_fallback = False
            self.client = MagicMock()
            self.client.is_circuit_open.return_value = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def search_board(self, board, kw, max_pages=1):
            return []

    def fake_save(records, out_path):
        captured["out_path"] = out_path

    with (
        patch.object(bobaedream_scraper_mod, "BobaedreamScraper", _FakeBobaeScraper),
        patch.object(bobaedream_scraper_mod, "save_complaints_json", side_effect=fake_save),
        patch.object(sys, "argv", ["bobaedream_scraper.py", "--boards", "electric", "--keywords", "EV6"]),
    ):
        bobaedream_scraper_mod.main()

    expected_default = str(PROJECT_ROOT / "data" / "bobaedream_complaints.json")
    assert captured["out_path"] == expected_default


def test_dcinside_scraper_clean_html_date_and_partial_date_fallback() -> None:
    """DCInsideScraper ignores URL/ID numbers in raw HTML and prefers partial_date over body dates."""
    dc = DCInsideScraper(client=MagicMock(spec=ScraperSafeHttpClient), cache_fallback=False)
    try:
        # 1. Partial gall_date preserved instead of body date or img URL path /19/08/12/
        html_partial = (
            "<html><body>"
            '<span class="title_subject">충전 오류 문의</span>'
            '<img src="/19/08/12/icon.png" data-id="12024-01-02">'
            '<span class="gall_date">03.15</span>'
            '<div class="writing_view_box"><div class="write_div">작년 2023.01.02 에 구매했는데 문제 있습니다 길게 씁니다.</div></div>'
            "</body></html>"
        )
        d1 = dc.parse_post_detail(html_partial, "https://gall.dcinside.com/board/view/?id=ev&no=10", "ev", "10")
        assert d1["published_at"] == "03-15"

        # 2. Without gall_date, numeric ID 12024-01-02 and img URL /19/08/12/ are ignored; clean header text date wins
        html_header = (
            "<html><body>"
            '<span class="title_subject">단차 후기</span>'
            '<img src="/19/08/12/icon.png" data-id="12024-01-02">'
            "<div>ID 12024-01-02 작성일 2026.10.20 14:05</div>"
            '<div class="writing_view_box"><div class="write_div">도어 단차 확인 요청합니다 길게 작성합니다.</div></div>'
            "</body></html>"
        )
        d2 = dc.parse_post_detail(html_header, "https://gall.dcinside.com/board/view/?id=ev&no=11", "ev", "11")
        assert d2["published_at"] == "2026-10-20 14:05"
    finally:
        dc.close()


def test_defect_classifier_redos_and_malfunction_verb_inflections() -> None:
    """DefectClassifier avoids O(N^2) backtracking on Hangul runs and preserves unresolved '안 <verb>' complaints."""
    clf = DefectClassifier()

    # 1. ReDoS guard: 20k contiguous Hangul chars should finish rapidly (< 0.5s)
    t0 = time.monotonic()
    res = clf.evaluate_stage3_scoping("가" * 20000)
    elapsed = time.monotonic() - t0
    assert elapsed < 0.5, f"evaluate_stage3_scoping took too long: {elapsed:.3f}s"
    assert isinstance(res, dict)

    # 2. Persistent/unresolved '안 <verb>' defect complaints must NOT be negated
    unresolved_cases = (
        "내 차 출고 후 주행 중 잡소리가 안 없어지네요",
        "내 차 서비스센터 다녀왔는데 풍절음 소음이 안 잡혔어요",
        "내 차 출고 후 주행 중 잡소리가 안 사라졌어요",
        "내 차 서비스센터 다녀와도 경고등이 계속 안 풀렸어요",
        "내 차 출고 후 주행 중 고주파음 잡소리가 안 멈추네요",
    )
    for sent in unresolved_cases:
        s3 = clf.evaluate_stage3_scoping(sent)
        assert s3["negated_defects"] == [], f"False negation on unresolved complaint: {sent} -> {s3}"
        assert s3["polarity"] < 0.0, f"Expected negative polarity: {sent} -> {s3}"
        rec = clf.classify(sent)
        assert rec.is_authentic_defect is True, f"Rejected genuine complaint: {sent} -> {rec}"


def test_vehicle_matcher_boundaries_and_bounded_position_decay() -> None:
    """Model S/X rules enforce word boundaries and positional decay cannot invert ownership affinity."""
    # False positives on Model S / Model X substrings
    assert extract_vehicle_info("model spec 비교 분석") == ("Other", "전기차")
    assert extract_vehicle_info("model x1 리뷰") == ("Other", "전기차")
    assert extract_vehicle_info("테슬라 msi 노트북 거치대") == ("Tesla", "테슬라")
    assert extract_vehicle_info("모델 에스컬레이터 고장") == ("Other", "전기차")

    # Genuine Model S / Model X matches still work
    assert extract_vehicle_info("모델 s 단차 심하네요") == ("Tesla", "Model S")
    assert extract_vehicle_info("model s plaid 출고") == ("Tesla", "Model S")
    assert extract_vehicle_info("테슬라 ms 롱레인지 차주") == ("Tesla", "Model S")
    assert extract_vehicle_info("모델 x 팔콘윙 누수") == ("Tesla", "Model X")
    assert extract_vehicle_info("model x 롱레인지 후기") == ("Tesla", "Model X")
    assert extract_vehicle_info("테슬라 mx 오너입니다") == ("Tesla", "Model X")

    # Bounded positional decay on long posts (> 450 chars)
    padding = "충전 인프라와 주행 환경에 대한 일반적인 이야기를 길게 적어봅니다. " * 20
    assert len(padding) > 500
    long_body = f"아이오닉5 보다 {padding} 내 차 EV6 출고 후 주행 중 단차 결함 발생했어요"
    assert extract_vehicle_info("", long_body) == ("Kia", "EV6")


def test_spam_filter_case_insensitive_ownership_anchors() -> None:
    """SpamFilter recognizes uppercase/mixed-case KM ownership anchors."""
    sf = SpamFilter()

    discarded_q, reason_q = sf.evaluate_stage1_noise("5만KM 주행했는데 시트 관련 궁금한 점 질문드려요?")
    assert discarded_q is False, f"Unexpectedly discarded uppercase KM question: {reason_q}"

    discarded_news, reason_news = sf.evaluate_stage1_noise("3만Km 탔는데 급발진으로 브레이크 먹통 발생했다고 밝혔다")
    assert discarded_news is False, f"Unexpectedly discarded mixed-case Km complaint: {reason_news}"


def test_slang_lexicon_byd_seal_with_sealing_term() -> None:
    """'씰' matches BYD Seal posts even when '씰링' also appears, while pure '씰링' posts do not."""
    seal_entry = SLANG_CATALOG["씰"]

    matched_terms = [e.term for e in find_matching_slang("비야디 씰 도어 씰링 불량")]
    assert "씰" in matched_terms

    assert matches_slang_entry(seal_entry, "비야디 씰링 문제", "비야디 씰링 문제") is False
    assert matches_slang_entry(seal_entry, "방수 씰링 작업 완료했습니다", "방수 씰링 작업 완료했습니다") is False
