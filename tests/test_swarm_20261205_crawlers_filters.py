"""Regression tests for 2026-12-05 crawlers, scrapers, utils, and filters audit fixes."""

from __future__ import annotations

import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import threading
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from crawlers.base_crawler import BaseCrawler, _mask_comments_and_scripts, _sanitize_referer
from crawlers.bobaedream import BobaeDreamCrawler
import crawlers.safe_http as crawler_safe_http
from filters.defect_classifier import DefectClassifier
from scrapers.blind_scraper import BlindScraper
from scrapers.bobaedream_scraper import BobaedreamScraper
from scrapers.cafe_forum_miner import CafeForumMiner
from scrapers.common_utils import (
    SafeHttpClient as ScraperSafeHttpClient,
    extract_all_balanced_tag_contents,
    extract_first_balanced_tag,
    robust_decode,
    safe_extract_html_text,
)
from scrapers.dcinside_scraper import DCInsideScraper
from utils.http_client import SafeHttpClient as CrawlerSafeHttpClient


class _EchoHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = json.dumps(
            {
                "path": self.path,
                "referer": self.headers.get("Referer", ""),
                "custom": self.headers.get("X-Korean", ""),
            },
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):  # noqa: A002
        return


def test_crawler_http_client_non_ascii_url_and_headers_live_server(tmp_path: Path, monkeypatch) -> None:
    """SafeHttpClient and BaseCrawler handle non-ASCII URLs, non-Latin-1 Referers/headers, and lone surrogates."""
    for env_key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(env_key, raising=False)
    server = HTTPServer(("127.0.0.1", 0), _EchoHandler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = CrawlerSafeHttpClient(
        min_delay=0.0,
        max_delay=0.0,
        enable_jitter=False,
        max_retries=1,
        allow_private_ips=True,
        allowed_ports={port},
        cache_dir=str(tmp_path / "cache"),
    )
    try:
        url = f"http://127.0.0.1:{port}/검색?q=아이오닉5"
        status, text, _ = client.request(
            url,
            referer="https://example.com/검색?k=\ud800",
            headers={"X-Korean": "한글헤더\ud800"},
        )
        assert status == 200
        payload = json.loads(text)
        assert "%EA%B2%80%EC%83%89" in payload["path"]
        assert "%EC%95%84%EC%9D%B4%EC%98%A4%EB%8B%895" in payload["path"]
        assert payload["referer"].isascii()
        assert client.is_circuit_open(url) is False

        san_ref = _sanitize_referer("https://example.com/검색\ud800\r\n")
        assert san_ref is not None
        san_ref.encode("latin-1")

        bc = BobaeDreamCrawler(client=client)
        try:
            norm = bc._normalize_fetch_url("http://한국.kr/게시판?q=전기차")
            assert norm is not None
            assert norm.isascii()
            assert "xn--" in norm
        finally:
            bc.close()
    finally:
        client.close()
        server.shutdown()
        server.server_close()


def test_utils_clean_html_text_tag_boundaries_self_closing_and_masking() -> None:
    """clean_html_text respects tag boundaries/self-closing tags and _mask_comments_and_scripts handles '<!-->'."""
    custom_html = "<style-wrapper><p>Important text</p></style-wrapper><script-loader>Still here</script-loader>"
    cleaned = crawler_safe_http.clean_html_text(custom_html)
    assert "Important text" in cleaned
    assert "Still here" in cleaned

    sc_html = '<script src="/app.js" /><p>Body preserved</p><style id="x" /><pre>inline pre</pre><track src="a">'
    cleaned_sc = crawler_safe_http.clean_html_text(sc_html)
    assert "Body preserved" in cleaned_sc
    assert "inline pre" in cleaned_sc

    assert crawler_safe_http.clean_html_text("<p>a</p><pre>b</pre>") == "a b" or crawler_safe_http.clean_html_text("<pre>a</pre><span>b</span>") == "a b"

    masked_abrupt = _mask_comments_and_scripts("<!--><div>real</div><!-- c -->")
    assert "<div>real</div>" in masked_abrupt
    masked_triple = _mask_comments_and_scripts("<!---><div>real2</div>")
    assert "<div>real2</div>" in masked_triple


def test_crawler_truncated_response_sets_flag_and_protects_post_cache(tmp_path: Path) -> None:
    """SafeHttpClient exposes last_response_truncated and BaseCrawler avoids overwriting _post_cache."""
    class _DummyCrawler(BaseCrawler):
        def parse_post_detail(self, html_content: str, post_url: str, **kwargs):
            return {"url": post_url, "title": "부분" if "부분" in html_content else "완전", "body": html_content}

    resp_mock = MagicMock()
    resp_mock.getcode.return_value = 200
    resp_mock.headers = {"Content-Type": "text/html; charset=utf-8"}
    resp_mock.read.side_effect = http.client.IncompleteRead(b"<div>\xeb\xb6\x80\xeb\xb6\x84", 4096)

    opener = MagicMock()
    opener.open.return_value = resp_mock

    client = CrawlerSafeHttpClient(
        min_delay=0.0,
        max_delay=0.0,
        enable_jitter=False,
        max_retries=1,
        allow_private_ips=True,
        cache_dir=str(tmp_path / "cache"),
        opener=opener,
    )
    crawler = _DummyCrawler(client=client, cache_fallback=True)
    try:
        url = "https://example.com/post/1"
        res1 = crawler.fetch_post(url)
        assert client.last_response_truncated is True
        assert res1 is not None and res1["title"] == "부분"
        assert crawler.get_cached_post(url) is None

        good_post = {"url": url, "title": "완전", "body": "완전 본문"}
        crawler._store_cached_post(url, good_post)
        resp_mock.read.side_effect = http.client.IncompleteRead(b"<div>\xeb\xb6\x80\xeb\xb6\x84", 4096)
        res2 = crawler.fetch_post(url)
        assert res2 == good_post

        # Flag resets on subsequent complete response
        resp_mock.read.side_effect = [b"<div>\xec\x99\x84\xec\xa0\x84</div>", b""]
        res3 = crawler.fetch_post(url)
        assert client.last_response_truncated is False
        assert res3 is not None and res3["title"] == "완전"
    finally:
        crawler.close()


def test_scraper_common_utils_balanced_tags_encoding_surrogates_and_pomppu() -> None:
    """Balanced tag extraction, encoding detection, surrogate stripping, and Pomppu entity unescaping."""
    script_html = (
        '<!-- <div class="post">fake</div> -->'
        '<div class="post"><script>var s = "</div>";</script><p>Real</p></div>'
    )
    matches = extract_all_balanced_tag_contents(
        script_html, "div", lambda attrs: 'class="post"' in attrs
    )
    assert len(matches) == 1
    assert "<p>Real</p>" in matches[0]
    first = extract_first_balanced_tag(script_html, "div", lambda attrs: 'class="post"' in attrs)
    assert "<p>Real</p>" in first

    dt_html = "<dt>first<dt>second</dt><dt>third</dt>"
    first_dt = extract_all_balanced_tag_contents(
        dt_html, "dt", lambda _a: True, close_unclosed_at_next=True, first_only=True
    )
    assert first_dt == ["first"]
    closed_pair = extract_all_balanced_tag_contents(
        "<dt>one</dt><dt>two</dt>", "dt", lambda _a: True, close_unclosed_at_next=True, first_only=True
    )
    assert closed_pair == ["one"]

    # Quoted charset in meta http-equiv and UTF-16 BOM precedence
    euckr_meta = b'<meta http-equiv="Content-Type" content="text/html; charset=\'euc-kr\'">'
    assert ScraperSafeHttpClient._detect_encoding("", euckr_meta) == "euc-kr"

    utf16_payload = '<meta charset="utf-8"><p>아이오닉5</p>'.encode("utf-16")
    assert ScraperSafeHttpClient._detect_encoding("", utf16_payload) == "utf-16"
    assert "아이오닉5" in robust_decode(utf16_payload, declared_encoding="utf-8")

    extracted = safe_extract_html_text("<p>충전\ud800오류</p>")
    assert "\ud800" not in extracted
    extracted.encode("utf-8")

    miner = CafeForumMiner(client=MagicMock(spec=ScraperSafeHttpClient))
    try:
        pomppu_html = (
            '<a href="view.php?id=car&#38;no=12345">아이오닉5 충전기 오류 후기입니다</a>'
            '<a href="view.php?id=car&#x26;no=12346">기아 EV6 회생제동 관련 질문</a>'
        )
        p_items = miner.parse_pomppu_list(pomppu_html)
        assert [it["post_no"] for it in p_items] == ["12345", "12346"]
    finally:
        miner.close()


def test_site_scrapers_fixtures_dates_shells_and_next_data() -> None:
    """BobaeDream, DCInside, and Blind scrapers handle fixtures, dates, bodyless shells, and __NEXT_DATA__."""
    bobae = BobaedreamScraper(client=MagicMock(spec=ScraperSafeHttpClient), cache_fallback=False)
    try:
        bobae_fixture = (PROJECT_ROOT / "tests/fixtures/bobaedream_post_sample.html").read_text(encoding="utf-8")
        b_detail = bobae.parse_post_detail(bobae_fixture, "https://www.bobaedream.co.kr/view?code=national&No=2415510")
        assert b_detail["title"].startswith("기아 EV6 비 오는 날")
        assert b_detail["published_at"] == "2026-09-08 10:15:00"
        assert len(bobae.extract_complaint_records(b_detail)) >= 1

        # Date container precedence & 2-digit/ISO dates
        b_date_html = (
            '<strong class="title">테스트 제목</strong>'
            '<span class="countGroup">조회 10 | 추천 2</span>'
            '<div class="regdate">26.9.8T10:15</div>'
            '<div class="bodyCont">2020.01.01 옛날 얘기 본문입니다 꽤 깁니다.</div>'
        )
        b_date = bobae.parse_post_detail(b_date_html, "https://www.bobaedream.co.kr/view?code=national&No=2")
        assert b_date["published_at"] == "2026-09-08 10:15"

        # Leading badge in search results <dt>
        search_html = '<dl><dt><span class="badge">[국산차]</span><a href="/view?code=national&No=99">EV6 후기</a></dt></dl>'
        s_items = bobae.parse_search_results(search_html)
        assert len(s_items) == 1 and s_items[0]["post_no"] == "99"

        # Bodyless og:title shell fallback & rejection
        shell_html = '<html><head><meta property="og:title" content="차단된 페이지"></head><body></body></html>'
        bobae.client.request.return_value = (200, shell_html, b"")
        url = "https://www.bobaedream.co.kr/view?code=electric&No=333"
        assert bobae.fetch_post_detail(url) == {}
        cached = {"url": url, "title": "정상", "body": "정상 본문", "comments": []}
        bobae.post_cache[url] = cached
        assert bobae.fetch_post_detail(url) == cached
    finally:
        bobae.close()

    dc = DCInsideScraper(client=MagicMock(spec=ScraperSafeHttpClient), cache_fallback=False)
    try:
        dc_fixture = (PROJECT_ROOT / "tests/fixtures/dcinside_post_sample.html").read_text(encoding="utf-8")
        d_detail = dc.parse_post_detail(
            dc_fixture, "https://gall.dcinside.com/mgallery/board/view/?id=electriccar&no=10", "electriccar", "10"
        )
        assert "ICCU 터져서 벽돌차" in d_detail["title"]
        assert d_detail["published_at"] == "2026-09-08 10:11:21"
        assert len(dc.extract_complaint_records(d_detail)) >= 1

        # Whitespace title attr, partial gall_date falling back to ginfo2 YY.MM.DD
        dc_mobile_html = (
            '<html><head><title>모바일 제목 - 전기차 마이너 갤러리</title></head><body>'
            '<ul class="ginfo2"><li>ㅇㅇ</li><li>26.11.22 04:00</li></ul>'
            '<span class="gall_date" title="   ">11.22</span>'
            '<div class="thum-txtin">모바일 본문 내용입니다 길게 작성합니다.</div>'
            "</body></html>"
        )
        d_mob = dc.parse_post_detail(dc_mobile_html, "https://gall.dcinside.com/board/view/?id=ev&no=2", "ev", "2")
        assert d_mob["title"] == "모바일 제목"
        assert d_mob["published_at"] == "2026-11-22 04:00"
    finally:
        dc.close()

    blind = BlindScraper(client=MagicMock(spec=ScraperSafeHttpClient), cache_fallback=False)
    try:
        # __NEXT_DATA__ empty user dict falls back to author; empty post falls through to DOM
        next_empty_user = {
            "props": {
                "pageProps": {
                    "article": {
                        "title": "제목",
                        "body": "본문 내용입니다 길게 작성합니다.",
                        "user": {},
                        "author": {"companyName": "현대자동차"},
                        "comments": [{"body": "댓글 내용입니다 길게 작성", "user": {}, "author": {"company": "기아"}}],
                    }
                }
            }
        }
        b_next = blind.parse_post_detail(
            f'<script id="__NEXT_DATA__">{json.dumps(next_empty_user)}</script>',
            "https://www.teamblind.com/kr/post/p-1",
        )
        assert b_next["company"] == "현대자동차"
        assert b_next["comments"][0].startswith("[기아] ")

        next_empty_post_with_dom = (
            '<script id="__NEXT_DATA__">{"props":{"pageProps":{"article":{"id":"1"}}}}</script>'
            '<meta property="article:published_time" content="2026-12-01T09:00:00Z">'
            '<h1 class="article-title">DOM 폴백 제목</h1>'
            '<div class="article-content">DOM 폴백 본문 내용입니다.</div>'
        )
        b_dom = blind.parse_post_detail(next_empty_post_with_dom, "https://www.teamblind.com/kr/post/p-2")
        assert b_dom["title"] == "DOM 폴백 제목"
        assert b_dom["published_at"] == "2026-12-01T09:00:00Z"

        # Bodyless og:title shell fallback & rejection
        blind.client.request.return_value = (
            200,
            '<html><head><meta property="og:title" content="로그인 필요"></head><body></body></html>',
            b"",
        )
        b_url = "https://www.teamblind.com/kr/post/p-3"
        assert blind.fetch_post_detail(b_url) == {}
        b_cached = {"url": b_url, "title": "정상", "body": "정상 본문", "comments": []}
        blind.post_cache[b_url] = b_cached
        assert blind.fetch_post_detail(b_url) == b_cached
    finally:
        blind.close()


def test_defect_classifier_negation_hearsay_compound_long_text_and_homographs() -> None:
    """Verify all DefectClassifier Stage 3/4, DSI, hearsay, perception, compound, and long-text fixes."""
    clf = DefectClassifier()

    # 1. Positive-polarity bypass & negated DSI exclusion
    pos_neg_case = "내 차 출고 후 ICCU 리콜 없는데 승차감 좋음 다만 단차 약간"
    rec_pn = clf.classify(pos_neg_case)
    assert rec_pn.is_authentic_defect is False
    assert rec_pn.defect_category == "BUILD_QUALITY"
    assert rec_pn.severity_index < 3.5

    dsi_neg_fire, _ = clf.compute_dsi(
        "내 차 출고 후 화재 전혀 없음",
        "BATTERY_CHARGING",
        negated_defects=["화재"],
    )
    assert dsi_neg_fire == 0.0

    # 2. Hearsay affirmative & quotative negators
    rec_h1 = clf.classify("사람들이 단차 심하다던데 내 차는 단차 전혀 없어요")
    assert rec_h1.is_authentic_defect is False
    assert "단차" in clf.evaluate_stage3_scoping("사람들이 단차 심하다던데 내 차는 단차 전혀 없어요")["negated_defects"]

    rec_h2 = clf.classify("내 차 단차 없다면서 샀는데 문짝이 안 닫혀요")
    assert rec_h2.is_authentic_defect is True
    assert rec_h2.sentiment_polarity < 0.0

    rec_h3 = clf.classify("내 차 잡소리 안들린다던데요 주행 중 잡소리 들림")
    assert rec_h3.is_authentic_defect is True

    # 3. Unspaced Korean perception-verb negations
    for neg_sent in (
        "내 차 출고 후 주행 중 잡소리 전혀 안들립니다",
        "내 차 출고 후 주행 중 잡소리 한 번도 안났어요",
        "내 차 출고 후 주행 중 잡소리 안느낍니다",
    ):
        s3 = clf.evaluate_stage3_scoping(neg_sent)
        assert "잡소리" in s3["negated_defects"], f"Failed unspaced perception negation: {neg_sent} -> {s3}"
        assert s3["polarity"] > 0.0
        assert clf.classify(neg_sent).is_authentic_defect is False

    # 4. Spaced '안' consequence / positive-predicate / malfunction-verb guards
    for real_complaint in (
        "내 차 잡소리 때문에 통화가 안 됨",
        "내 차 단차 때문에 승차감이 안 좋아요",
        "내 차 도어 단차 때문에 창문이 안 내려가요",
    ):
        s3 = clf.evaluate_stage3_scoping(real_complaint)
        assert s3["negated_defects"] == [], f"False negation on consequence: {real_complaint} -> {s3}"
        assert s3["polarity"] < 0.0
        assert clf.classify(real_complaint).is_authentic_defect is True

    # 5. Compound rule span-subsumption & negation awareness
    rec_brake = clf.classify("내 차 전자식 도어캐치는 아무 문제 없는데 고속도로에서 브레이크 먹통 됐어요")
    assert rec_brake.defect_category == "DRIVING_POWERTRAIN"
    assert rec_brake.severity_index >= 5.0
    assert rec_brake.is_authentic_defect is True

    cat_blackout = clf.classify_defect_category(
        "내 차 ICCU 리콜 없는데 계기판 블랙아웃 됐어요",
        negated_defects=["ICCU"],
    )
    assert cat_blackout == "SOFTWARE_ELECTRONICS"

    # 6. Long-text clause/token parity (>500 tokens, >100 clauses, and >5000 unique tokens)
    long_500_tok = ("내 차 승차감 좋고 조용하고 만족합니다 " * 150) + "내 차 단차 전혀 없고 잡소리도 1도 안 납니다."
    assert len(long_500_tok) > 3000
    assert clf.classify(long_500_tok).is_authentic_defect is False

    long_100_cls = ("내 차 출고 후 주행 중 잘 타고 있습니다. " * 105) + "내 차 단차 전혀 없고 잡소리도 1도 안 납니다."
    assert clf.classify(long_100_cls).is_authentic_defect is False

    long_unique_trunc = (
        "".join(f"주행{i} 만족 좋고 쾌적합니다. " for i in range(550))
        + "내 차 단차 전혀 없고 잡소리도 1도 안 납니다."
    )
    assert clf.classify(long_unique_trunc).is_authentic_defect is False

    # 7. '-지만'/'-으나' concessive splitting, '사고' homograph, and NEGATIVE_LEXICON negation
    rec_wind = clf.classify("내 차 출고 후 잡소리 없지만 풍절음은 심해요")
    assert rec_wind.is_authentic_defect is True
    assert rec_wind.sentiment_polarity <= -0.30

    for clean_praise in (
        "내 차 출고 후 사고 없이 안전하게 잘 타고 있습니다",
        "내 차 출고했는데 단차 전혀 없고 후회 없습니다",
        "내 차 사고 나서 단차 전혀 없고 만족합니다",
    ):
        s3 = clf.evaluate_stage3_scoping(clean_praise)
        assert s3["polarity"] > 0.0, f"Expected positive polarity: {clean_praise} -> {s3}"
        assert clf.classify(clean_praise).is_authentic_defect is False
