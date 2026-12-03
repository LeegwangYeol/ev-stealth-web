"""
Regression tests for crawlers, utils, and scrapers audit findings (2026-12-04).
"""

from __future__ import annotations

import http.client
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from crawlers.base_crawler import (
    _extract_balanced_elements_from_masked,
    _iter_tag_elements,
    _mask_comments_and_scripts,
    _strip_elements_by_class,
)
from crawlers.bobaedream import BobaeDreamCrawler
from crawlers.dcinside import DCInsideCrawler
import scrapers.bobaedream_scraper as bobae_scraper_mod
from scrapers.bobaedream_scraper import BobaedreamScraper
from scrapers.blind_scraper import BlindScraper
from scrapers.common_utils import (
    SafeHttpClient as ScraperSafeHttpClient,
    _ascii_encode_url,
    _sanitize_header_latin1,
    clean_html_text,
    extract_all_balanced_tag_contents,
    extract_balanced_tag_content,
    normalize_scraper_url,
    robust_decode,
)
from scrapers.dcinside_scraper import DCInsideScraper
from utils.http_client import (
    SafeHttpClient as CrawlerSafeHttpClient,
    encode_euc_kr_query,
    is_safe_url,
)


def test_utils_http_client_lone_surrogates_and_normalize_fetch_url(tmp_path: Path) -> None:
    """Lone UTF-16 surrogates are rejected in URL checks and safely handled in cache keys and EUC-KR query keys."""
    ok, reason = is_safe_url("https://example.com/\ud800", allow_private_ips=True)
    assert ok is False
    assert "surrogate" in reason.lower()

    client = CrawlerSafeHttpClient(
        min_delay=0.0,
        max_delay=0.0,
        enable_jitter=False,
        cache_dir=str(tmp_path / "cache"),
        cache_fallback=True,
    )
    try:
        status, text, raw = client.get("https://example.com/\ud800")
        assert (status, text, raw) == (0, "", b"")
        key = client._cache_key("https://example.com/\ud800")
        assert isinstance(key, str) and len(key) == 64
    finally:
        client.close()

    encoded = encode_euc_kr_query({"k\ud800": "v\ud800"})
    assert encoded == "k%3F=v%3F"

    bd = BobaeDreamCrawler(client=MagicMock(spec=CrawlerSafeHttpClient))
    try:
        assert bd._normalize_fetch_url("https://www.bobaedream.co.kr/\ud800") is None
        assert bd._normalize_fetch_url("/view?No=1", base_url="https://www.bobaedream.co.kr/\ud800") is None
    finally:
        bd.close()


def test_unquoted_trailing_slash_attributes_not_self_closing() -> None:
    """Unquoted URL attributes ending in '/' are not misclassified as self-closing tags."""
    bd_html = '<a href=/board/bbs_view/national/12345/>아토3 충전 오류 후기</a>'
    bd = BobaeDreamCrawler(client=MagicMock(spec=CrawlerSafeHttpClient))
    try:
        items = bd.parse_list_page(bd_html, board_code="national")
        assert len(items) == 1
        assert items[0]["post_id"] == "12345"
        assert items[0]["title"] == "아토3 충전 오류 후기"
    finally:
        bd.close()

    dc_html = (
        '<table><tr class="ub-content us-post" data-no="99999">'
        '<td class="gall_tit"><a href=/board/view/99999/>아이오닉5 회생제동 문의</a></td>'
        "</tr></table>"
    )
    dc = DCInsideCrawler(client=MagicMock(spec=CrawlerSafeHttpClient))
    try:
        dc_items = dc.parse_gallery_list(dc_html, gallery_id="car_new1")
        assert len(dc_items) == 1
        assert dc_items[0]["post_id"] == "99999"
    finally:
        dc.close()

    # Crawler base helpers preserve unquoted trailing-slash attrs while skipping true self-closing tags
    sample = '<div class="wrap"><a href=/board/view/1/>Link</a><br/><a class="skip"/></div>'
    masked = _mask_comments_and_scripts(sample)
    extracted = _extract_balanced_elements_from_masked(
        sample, masked, "a", lambda _a: True, find_all=True
    )
    assert len(extracted) == 1
    assert extracted[0][1] == "Link"
    iter_tags = list(_iter_tag_elements(sample, masked, "a"))
    assert len(iter_tags) == 1 and iter_tags[0][2] == "Link"
    stripped = _strip_elements_by_class('<a class="rm" href=/a/b/>bye</a><p>keep</p>', ("a",), "rm")
    assert stripped == "<p>keep</p>"

    # Scraper helpers also preserve unquoted trailing-slash attrs
    scraper_html = '<a href=/kr/post/slug-123/>My Title</a><a class="x"/>'
    assert extract_all_balanced_tag_contents(scraper_html, "a", lambda _a: True) == ["My Title"]
    assert extract_balanced_tag_content(scraper_html, r"<a\b[^>]*>", tag_name="a") == "My Title"


def test_crawler_parse_post_detail_lone_surrogates_json_serializable() -> None:
    """BobaeDreamCrawler and DCInsideCrawler strip lone surrogates on all parse_post_detail paths."""
    bd = BobaeDreamCrawler(client=MagicMock(spec=CrawlerSafeHttpClient))
    dc = DCInsideCrawler(client=MagicMock(spec=CrawlerSafeHttpClient))
    try:
        bd_cases = [
            ("", "https://www.bobaedream.co.kr/view?No=1&\ud800", "national\ud800", "1\ud800"),
            ("<html><body>삭제된 게시물입니다.</body></html>", "https://www.bobaedream.co.kr/view?No=2&\ud800", "elec\ud800", "2\ud800"),
            (
                '<html><body><strong class="title">제목</strong><div class="bodyCont">본문</div></body></html>',
                "https://www.bobaedream.co.kr/view?No=3&\ud800",
                "national\ud800",
                "3\ud800",
            ),
        ]
        for html_doc, url, bcode, pid in bd_cases:
            res = bd.parse_post_detail(html_doc, url, board_code=bcode, post_id=pid)
            encoded = json.dumps(res, ensure_ascii=False).encode("utf-8")
            assert b"\xef\xbf\xbd" in encoded

        dc_cases = [
            ("", "https://gall.dcinside.com/board/view/?id=ev&no=1&\ud800", "ev\ud800", "1\ud800"),
            ("<html><body>삭제된 게시물입니다.</body></html>", "https://gall.dcinside.com/board/view/?id=ev&no=2&\ud800", "ev\ud800", "2\ud800"),
        ]
        for html_doc, url, gid, pid in dc_cases:
            res = dc.parse_post_detail(html_doc, url, gallery_id=gid, post_id=pid)
            encoded = json.dumps(res, ensure_ascii=False).encode("utf-8")
            assert b"\xef\xbf\xbd" in encoded
    finally:
        bd.close()
        dc.close()


def test_strip_comments_and_scripts_custom_elements_and_self_closing() -> None:
    """Custom elements like <style-wrapper>/<script-loader> and self-closing <script/> do not truncate to EOF."""
    custom_html = "<style-wrapper><p>Important text</p></style-wrapper><script-loader>Still here</script-loader>"
    cleaned = clean_html_text(custom_html)
    assert "Important text" in cleaned
    assert "Still here" in cleaned

    self_closing_html = '<script src="/app.js" /><style data-id="1" /><p>Body preserved</p><script>bad()</script>'
    cleaned_sc = clean_html_text(self_closing_html)
    assert "Body preserved" in cleaned_sc
    assert "bad()" not in cleaned_sc


def test_truncated_response_does_not_poison_scraper_post_cache(tmp_path: Path) -> None:
    """Final-attempt IncompleteRead flags last_response_truncated and never overwrites scraper post_cache."""
    resp_mock = MagicMock()
    resp_mock.getcode.return_value = 200
    resp_mock.headers = {"Content-Type": "text/html; charset=utf-8"}
    partial_html = (
        b'<html><body><strong class="title">\xec\xa0\x9c\xeb\xaa\xa9</strong>'
        b'<div class="bodyCont">\xeb\xb6\x80\xeb\xb6\x84 \xeb\xb3\xb8\xeb\xac\xb8'
    )
    resp_mock.read.side_effect = http.client.IncompleteRead(partial_html, 4096)

    opener = MagicMock()
    opener.open.return_value = resp_mock

    client = ScraperSafeHttpClient(
        min_delay=0.0,
        max_delay=0.0,
        max_retries=1,
        cache_dir=str(tmp_path / "cache"),
        opener=opener,
    )
    try:
        bobae = BobaedreamScraper(client=client, cache_fallback=False)
        bobae_url = "https://www.bobaedream.co.kr/view?code=electric&No=77"
        detail = bobae.fetch_post_detail(bobae_url)
        assert client.last_response_truncated is True
        assert detail["title"] == "제목"
        assert bobae_url not in bobae.post_cache

        # Existing cached complete entry is preferred over truncated live response
        good_cached = {"url": bobae_url, "title": "완전한 제목", "body": "완전한 본문", "comments": []}
        bobae.post_cache[bobae_url] = good_cached
        resp_mock.read.side_effect = http.client.IncompleteRead(partial_html, 4096)
        assert bobae.fetch_post_detail(bobae_url) == good_cached

        # BlindScraper also avoids caching truncated responses
        blind_partial = (
            b'<html><body><h1 class="article-title">\xec\xa0\x9c\xeb\xaa\xa9</h1>'
            b'<div class="article-content">\xeb\xb6\x80\xeb\xb6\x84'
        )
        resp_mock.read.side_effect = http.client.IncompleteRead(blind_partial, 4096)
        blind = BlindScraper(client=client, cache_fallback=False)
        blind_url = "https://www.teamblind.com/kr/post/trunc-1"
        b_detail = blind.fetch_post_detail(blind_url)
        assert b_detail["title"] == "제목"
        assert blind_url not in blind.post_cache

        # DCInsideScraper also avoids caching truncated responses
        dc_partial = (
            b'<html><body><span class="title_subject">\xec\xa0\x9c\xeb\xaa\xa9</span>'
            b'<div class="writing_view_box">\xeb\xb6\x80\xeb\xb6\x84'
        )
        resp_mock.read.side_effect = [
            http.client.IncompleteRead(dc_partial, 4096),
            http.client.IncompleteRead(b"", 4096),
        ]
        dc = DCInsideScraper(client=client, cache_fallback=False)
        dc._warmed_up = True
        dc_detail = dc.fetch_post_detail("electriccar", "888")
        assert dc_detail["title"] == "제목"
        assert "electriccar_888" not in dc.post_cache
    finally:
        client.close()


def test_dcinside_scraper_og_title_shell_falls_back_to_mobile_and_avoids_cache_poison() -> None:
    """Bodyless og:title-only DCInside desktop shell triggers mobile fallback and does not poison post_cache."""
    og_shell = '<html><head><meta property="og:title" content="디시인사이드"></head><body></body></html>'
    valid_mobile = (
        "<html><body>"
        '<span class="title_subject">모바일 실제 제목</span>'
        '<div class="thum-txtin">모바일 실제 본문 내용입니다.</div>'
        "</body></html>"
    )
    mock_client = MagicMock(spec=ScraperSafeHttpClient)
    mock_client.request.side_effect = [
        (200, og_shell, b""),
        (200, valid_mobile, b""),
    ]
    dc = DCInsideScraper(client=mock_client, cache_fallback=False)
    try:
        res = dc.fetch_post_detail("electriccar", "101")
        assert mock_client.request.call_count == 2
        assert res["title"] == "모바일 실제 제목"
        assert "모바일 실제 본문" in res["body"]
        assert "electriccar_101" in dc.post_cache

        # Both desktop and mobile yield only og:title shell -> returns {} and does not cache
        mock_client.request.reset_mock()
        mock_client.request.side_effect = [
            (200, og_shell, b""),
            (200, og_shell, b""),
        ]
        empty_res = dc.fetch_post_detail("electriccar", "102")
        assert empty_res == {}
        assert "electriccar_102" not in dc.post_cache
    finally:
        dc.close()


def test_scraper_header_and_warmup_lone_surrogates(tmp_path: Path) -> None:
    """Lone surrogates in referer, custom headers, and warm_up_session base_url do not raise UnicodeEncodeError."""
    sanitized = _sanitize_header_latin1("https://example.com/\ud800")
    assert "\ud800" not in sanitized
    sanitized.encode("latin-1")

    resp_mock = MagicMock()
    resp_mock.getcode.return_value = 200
    resp_mock.headers = {"Content-Type": "text/html; charset=utf-8"}
    resp_mock.read.side_effect = [b"<html>ok</html>", b""]

    opener = MagicMock()
    opener.open.return_value = resp_mock

    client = ScraperSafeHttpClient(
        min_delay=0.0,
        max_delay=0.0,
        max_retries=1,
        cache_dir=str(tmp_path / "cache"),
        opener=opener,
    )
    try:
        with patch("scrapers.common_utils.socket.getaddrinfo", side_effect=OSError("offline")):
            assert client.warm_up_session("https://example.com/\ud800", referer="https://example.com/\ud800") is True
            resp_mock.read.side_effect = [b"<html>ok</html>", b""]
            status, text, _ = client.request(
                "https://example.com/test",
                referer="https://example.com/\ud800",
                headers={"X-Custom": "val\ud800"},
            )
            assert status == 200
            assert text == "<html>ok</html>"
            assert client.is_circuit_open("https://example.com") is False
    finally:
        client.close()


def test_robust_decode_iso8859_1_prefers_utf8_and_cp949() -> None:
    """ISO-8859-1 / latin-1 declarations try UTF-8/CP949/EUC-KR before falling back to latin-1."""
    sample = "아토3 충전 후기"
    assert robust_decode(sample.encode("utf-8"), declared_encoding="iso-8859-1") == sample
    assert robust_decode(sample.encode("cp949"), declared_encoding="ISO-8859-1") == sample
    assert robust_decode(b"caf\xe9", declared_encoding="latin-1") == "café"


def test_ascii_encode_url_spaces_and_normalize_scraper_url(tmp_path: Path) -> None:
    """_ascii_encode_url encodes ASCII spaces and normalize_scraper_url canonicalizes URLs for dedup."""
    encoded = _ascii_encode_url("https://www.teamblind.com/kr/post/my post?q=a b")
    assert " " not in encoded
    assert encoded == "https://www.teamblind.com/kr/post/my%20post?q=a%20b"

    assert (
        normalize_scraper_url(
            "HTTPS://WWW.BOBAEDREAM.CO.KR/a/../view?code=national&No=123#comment1",
            "https://www.bobaedream.co.kr",
        )
        == "https://www.bobaedream.co.kr/view?code=national&No=123"
    )
    assert (
        normalize_scraper_url("view.php?id=car&no=101#top", "https://www.ppomppu.co.kr/zboard")
        == "https://www.ppomppu.co.kr/zboard/view.php?id=car&no=101"
    )

    # BobaedreamScraper.main deduplicates same board+post_no across URL variants
    mock_client = MagicMock(spec=ScraperSafeHttpClient)
    mock_client.is_circuit_open.return_value = False
    bobae = BobaedreamScraper(client=mock_client, cache_fallback=False)
    list_html_1 = '<a class="bsubject" href="/view?code=national&No=555#c1">아토3 충전 오류</a>'
    list_html_2 = '<a class="bsubject" href="HTTPS://WWW.BOBAEDREAM.CO.KR/view?code=national&No=555">아토3 충전 오류</a>'
    detail_html = (
        '<html><body><strong class="title">아토3 충전 오류</strong>'
        '<div class="bodyCont">아토3 급속 충전 중 오류가 발생했습니다.</div></body></html>'
    )
    mock_client.request.side_effect = [
        (200, list_html_1, b""),
        (200, detail_html, b""),
        (200, list_html_2, b""),
    ]
    out_file = str(tmp_path / "bobae_out.json")
    with patch.object(bobae_scraper_mod, "BobaedreamScraper", return_value=bobae), patch.object(
        sys,
        "argv",
        ["bobaedream_scraper.py", "--boards", "national", "--keywords", "아토3", "충전", "--output", out_file],
    ):
        bobae_scraper_mod.main()

    # Only 3 HTTP calls: list 1, detail 1, list 2 (detail 2 deduplicated)
    assert mock_client.request.call_count == 3
