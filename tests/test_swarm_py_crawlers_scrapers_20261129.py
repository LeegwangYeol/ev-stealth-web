"""
Regression tests for py-crawlers & py-scrapers swarm remediation (2026-11-29).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from unittest.mock import MagicMock, patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from crawlers.dcinside import DCInsideCrawler
from scrapers.blind_scraper import BlindScraper
from scrapers.bobaedream_scraper import BobaedreamScraper
import scrapers.bobaedream_scraper as bobae_mod
import scrapers.cafe_forum_miner as miner_mod
import scrapers.dcinside_scraper as dc_mod
from scrapers.cafe_forum_miner import CafeForumMiner
from scrapers.common_utils import (
    ComplaintRecord,
    SafeHttpClient,
    _sanitize_json_value,
    clean_html_text,
    extract_balanced_tag_content,
    load_complaints_json,
    save_complaints_json,
)
from scrapers.dcinside_scraper import DCInsideScraper


# ---------------------------------------------------------------------------
# 1. Crawlers O(N^2) ReDoS & Quadratic HTML Parsing Fixes
# ---------------------------------------------------------------------------


def test_dcinside_crawler_headtext_linear_time_and_correctness():
    crawler = DCInsideCrawler(client=MagicMock(spec=SafeHttpClient))
    try:
        # Pathological input that caused O(N^2) backtracking in headtext_re
        n = 6000
        evil_html = "<span " + (" class=x" * n) + ">foo</span>title_headtext"
        t0 = time.monotonic()
        res = crawler.parse_post_detail(
            evil_html, "https://gall.dcinside.com/board/view/?id=car_new1&no=10"
        )
        elapsed = time.monotonic() - t0
        assert elapsed < 0.5
        assert res["title"] == ""

        # Legitimate headtext + sibling title extraction still works
        good_html = (
            '<html><body>'
            '<span class="title_headtext">[정보]</span>'
            '<span>전기차 급속 충전 후기</span>'
            '<div class="write_div">충전 테스트 본문입니다.</div>'
            '</body></html>'
        )
        good_res = crawler.parse_post_detail(
            good_html, "https://gall.dcinside.com/board/view/?id=car_new1&no=11"
        )
        assert good_res["title"] == "전기차 급속 충전 후기"
    finally:
        crawler.close()


def test_dcinside_crawler_ub_content_tr_linear_time_and_nested_table():
    crawler = DCInsideCrawler(client=MagicMock(spec=SafeHttpClient))
    try:
        # Pathological deeply nested ub-content <tr> tags must parse in O(N) time
        n = 3000
        evil_html = '<tr class="ub-content">' * n + "</tr>" * n
        t0 = time.monotonic()
        items = crawler.parse_gallery_list(evil_html, "car_new1")
        elapsed = time.monotonic() - t0
        assert elapsed < 0.5
        assert items == []

        # Real list rows (including a nested table <tr> inside a row) still extract cleanly
        valid_html = """
        <table>
          <tr class="ub-content us-post" data-no="101">
            <td class="gall_num">101</td>
            <td class="gall_tit ub-word">
              <table><tr><td><a href="/board/view/?id=car_new1&no=101">중첩 테이블 포함 글</a></td></tr></table>
            </td>
            <td class="gall_date" title="2026-11-29 01:00:00">01:00</td>
          </tr>
          <tr class="ub-content us-post" data-no="102">
            <td class="gall_num">102</td>
            <td class="gall_tit ub-word"><a href="/board/view/?id=car_new1&no=102">두번째 정상 글</a></td>
            <td class="gall_date" title="2026-11-29 02:00:00">02:00</td>
          </tr>
        </table>
        """
        parsed = crawler.parse_gallery_list(valid_html, "car_new1")
        assert [it["post_id"] for it in parsed] == ["101", "102"]
        assert parsed[0]["title"] == "중첩 테이블 포함 글"
    finally:
        crawler.close()


def test_dcinside_crawler_fallback_href_linear_time_and_variants():
    crawler = DCInsideCrawler(client=MagicMock(spec=SafeHttpClient))
    try:
        # Pathological href with repeated view? and no= absent
        n = 6000
        evil_html = '<a href="' + ("view?" * n) + '">제목 테스트</a>'
        t0 = time.monotonic()
        items = crawler.parse_gallery_list(evil_html, "car_new1")
        elapsed = time.monotonic() - t0
        assert elapsed < 0.5
        assert items == []

        # Valid query and path URL formats still work in fallback mode
        valid_html = """
        <div>
          <a href="view?id=car_new1&no=201">상대경로 쿼리</a>
          <a href="/board/view/?no=202&id=car_new1">첫파라미터 no</a>
          <a href="/mgallery/board/tesla/203">마이너 경로형</a>
          <a href="/view/204">뷰 경로형</a>
          <a href="/board/view/?abcno=999">오매칭 방지</a>
        </div>
        """
        parsed = crawler.parse_gallery_list(valid_html, "car_new1")
        assert [it["post_id"] for it in parsed] == ["201", "202", "203", "204"]
    finally:
        crawler.close()


# ---------------------------------------------------------------------------
# 2. Lone UTF-16 Surrogate Sanitization in JSON / HTML / Disk Cache
# ---------------------------------------------------------------------------


def test_lone_surrogates_sanitized_in_clean_html_save_json_and_cache():
    assert "\ud800" not in clean_html_text("<p>충전\ud800에러 🚗</p>")
    assert "🚗" in clean_html_text("<p>충전\ud800에러 🚗</p>")

    sanitized = _sanitize_json_value({
        "k\ud800": ["val\udfff", float("nan"), -0.0, "정상🚗"],
    })
    assert "\ud800" not in next(iter(sanitized.keys()))
    assert sanitized[next(iter(sanitized.keys()))][1] is None
    assert sanitized[next(iter(sanitized.keys()))][3] == "정상🚗"

    with tempfile.TemporaryDirectory() as tmpdir:
        out_path = os.path.join(tmpdir, "complaints.json")
        # JSON decoded from \ud800 produces a lone surrogate string in Python
        decoded = json.loads(r'{"title": "아토3 \ud800 충전", "body": "본문 \udfff 테스트"}')
        rec = ComplaintRecord(
            id="DC_CHAR_00001",
            platform="dcinside",
            board_name="디시인사이드",
            post_url="https://gall.dcinside.com/board/view/?id=car_new1&no=1",
            post_title=decoded["title"],
            target_vehicle="BYD Atto 3",
            category="charging",
            defect_topic="급속 충전 오류",
            raw_quote=decoded["body"],
            platform_metadata={"bad\ud800key": "bad\ud800val"},
        )
        save_complaints_json([rec], out_path)
        assert os.path.isfile(out_path)
        loaded = load_complaints_json(out_path)
        assert len(loaded) == 1
        assert "아토3" in loaded[0]["post_title"]

        # Cache disk file without raw_hex containing lone surrogate must not raise UnicodeEncodeError
        client = SafeHttpClient(cache_dir=tmpdir, enable_cache=True, min_delay=0.0, max_delay=0.0)
        try:
            url = "https://www.teamblind.com/kr/post/surrogate-1"
            key = client._cache_key(url)
            cache_file = os.path.join(tmpdir, f"{key}.json")
            with open(cache_file, "w", encoding="utf-8") as f:
                f.write('{"status": 200, "text": "hello \\ud800 world", "raw_hex": ""}')
            cached = client.get_cached_response(url)
            assert cached is not None
            assert cached[0] == 200
            assert isinstance(cached[2], bytes)
        finally:
            client.close()


# ---------------------------------------------------------------------------
# 3. Empty / Deleted Post Filtering & Mobile Fallback / Cache Guard
# ---------------------------------------------------------------------------


def test_dcinside_scraper_empty_or_deleted_desktop_triggers_mobile_fallback_and_no_cache_poison():
    mock_client = MagicMock(spec=SafeHttpClient)
    scraper = DCInsideScraper(client=mock_client, cache_fallback=False)
    try:
        # Deleted HTML returns {} directly from parse_post_detail
        assert scraper.parse_post_detail(
            "<html><body>삭제된 게시물입니다.</body></html>",
            "https://gall.dcinside.com/mgallery/board/view/?id=electriccar&no=10",
            "electriccar",
            "10",
        ) == {}

        # Desktop returns HTTP 200 empty/changed layout, mobile returns real post
        empty_desktop = "<html><body><div class='changed_layout'></div></body></html>"
        valid_mobile = (
            "<html><body>"
            '<span class="title_subject">모바일 아토3 충전 오류</span>'
            '<div class="thum-txtin">모바일에서 본문이 정상적으로 추출되었습니다.</div>'
            "</body></html>"
        )
        mock_client.request.side_effect = [
            (200, empty_desktop, b""),
            (200, valid_mobile, b""),
        ]
        detail = scraper.fetch_post_detail("electriccar", "555")
        assert detail["title"] == "모바일 아토3 충전 오류"
        assert "모바일에서 본문" in detail["body"]
        assert mock_client.request.call_count == 2

        # When both desktop and mobile are empty/deleted, post_cache must NOT be poisoned
        mock_client.request.reset_mock()
        mock_client.request.side_effect = [
            (200, empty_desktop, b""),
            (200, "<html><body>삭제된 게시물입니다.</body></html>", b""),
        ]
        empty_res = scraper.fetch_post_detail("electriccar", "556")
        assert empty_res == {}
        assert "electriccar_556" not in scraper.post_cache
    finally:
        scraper.close()


def test_blind_and_bobaedream_empty_deleted_filtering_and_comment_slicing():
    mock_client = MagicMock(spec=SafeHttpClient)
    blind = BlindScraper(client=mock_client, cache_fallback=False)
    bobae = BobaedreamScraper(client=mock_client, cache_fallback=False)
    try:
        # Blind parse_topic_feed filters deleted and empty-title __NEXT_DATA__ entries
        next_feed = {
            "props": {
                "pageProps": {
                    "articles": [
                        {"id": "1", "title": "삭제된 글입니다", "slug": "del-1", "isDeleted": True},
                        {"id": "2", "title": "   ", "slug": "empty-2"},
                        {"id": "3", "title": "아토3 충전 후기", "slug": "atto3-3"},
                    ]
                }
            }
        }
        feed_html = f'<script id="__NEXT_DATA__">{json.dumps(next_feed)}</script>'
        feed_items = blind.parse_topic_feed(feed_html)
        assert [it["post_id"] for it in feed_items] == ["3"]

        # Deleted __NEXT_DATA__ post returns {}
        deleted_next = {
            "props": {"pageProps": {"article": {"title": "삭제 글", "body": "", "isDeleted": True}}}
        }
        assert blind.parse_post_detail(
            f'<script id="__NEXT_DATA__">{json.dumps(deleted_next)}</script>',
            "https://www.teamblind.com/kr/post/del-1",
        ) == {}

        # All-empty DOM returns {} for both Blind and Bobaedream and does not poison post_cache
        mock_client.request.return_value = (200, "<html><body><div>nothing</div></body></html>", b"")
        assert blind.fetch_post_detail("https://www.teamblind.com/kr/post/empty-9") == {}
        assert "https://www.teamblind.com/kr/post/empty-9" not in blind.post_cache

        assert bobae.fetch_post_detail("https://www.bobaedream.co.kr/view?code=electric&No=9") == {}
        assert "https://www.bobaedream.co.kr/view?code=electric&No=9" not in bobae.post_cache
        assert bobae.parse_post_detail(
            "<html><body><script>alert('삭제된 게시물입니다.');</script></body></html>",
            "https://www.bobaedream.co.kr/view?code=electric&No=10",
        ) == {}

        # extract_balanced_tag_content start_pos + Blind comment-item loop scales linearly
        comment_blocks = "".join(
            f'<div class="comment-item"><div>댓글 내용 번호 {i} 입니다.</div></div>'
            for i in range(400)
        )
        many_comments_html = (
            '<html><body><h1 class="article-title">제목</h1>'
            f'<div class="article-content">본문 내용입니다.</div>{comment_blocks}</body></html>'
        )
        t0 = time.monotonic()
        parsed_blind = blind.parse_post_detail(many_comments_html, "https://www.teamblind.com/kr/post/many-1")
        elapsed = time.monotonic() - t0
        assert elapsed < 0.5
        assert len(parsed_blind["comments"]) == 400
        assert extract_balanced_tag_content("<div>a</div><div class='x'>b</div>", r"<div\b[^>]*class='x'[^>]*>", start_pos=10) == "b"
    finally:
        blind.close()
        bobae.close()


# ---------------------------------------------------------------------------
# 4. ComplaintRecord Validation & Whitespace Guards in extract_complaint_records
# ---------------------------------------------------------------------------


def test_extract_complaint_records_validates_and_strips_whitespace():
    mock_client = MagicMock(spec=SafeHttpClient)
    scrapers = [
        BlindScraper(client=mock_client, cache_fallback=False),
        BobaedreamScraper(client=mock_client, cache_fallback=False),
        DCInsideScraper(client=mock_client, cache_fallback=False),
    ]
    try:
        for sc in scrapers:
            # Missing url or title must return []
            assert sc.extract_complaint_records({
                "url": "   ",
                "title": "아토3 충전 오류",
                "body": "급속 충전기에서 계속 튕김 현상이 발생합니다 정말 답답하네요.",
            }) == []
            assert sc.extract_complaint_records({
                "url": "https://example.com/post/1",
                "title": "   ",
                "body": "급속 충전기에서 계속 튕김 현상이 발생합니다 정말 답답하네요.",
            }) == []

            # Whitespace-padded short body (<20 stripped chars) and comment (<15 stripped chars) skipped
            assert sc.extract_complaint_records({
                "url": "https://example.com/post/2",
                "title": "아토3 충전",
                "body": "   아토3 충전 튕김   ",
                "comments": ["   아토3 충전   "],
            }) == []

            # Valid post passes ComplaintRecord.validate()
            recs = sc.extract_complaint_records({
                "url": "https://example.com/post/3",
                "title": "BYD 아토3 급속 충전 튕김",
                "body": "  아토3 급속 충전기 꽂으면 자꾸 튕김 현상이 발생해서 충전이 안 됩니다.  ",
                "comments": ["  저도 같은 아토3 급속 충전 튕김 겪었습니다.  "],
            })
            assert len(recs) == 2
            for rec in recs:
                ok, errs = rec.validate()
                assert ok, errs
    finally:
        for sc in scrapers:
            sc.close()


# ---------------------------------------------------------------------------
# 5. CLI main() Loops Do Not Abort on HTTP 200 Zero-Match Keywords
# ---------------------------------------------------------------------------


def test_cli_main_loops_distinguish_zero_match_from_transport_failure(tmp_path):
    # BobaedreamScraper.main(): 6 zero-match HTTP 200 searches should still reach the 7th keyword
    mock_client_b = MagicMock(spec=SafeHttpClient)
    mock_client_b.is_circuit_open.return_value = False
    empty_html = "<html><body><div>검색결과 없음</div></body></html>"
    hit_html = '<html><body><a href="/view?code=electric&No=777">아토3 급속 충전 튕김 심각합니다</a></body></html>'
    post_html = (
        '<html><body><strong class="title">아토3 급속 충전 튕김 심각합니다</strong>'
        '<div class="bodyCont">BYD 아토3 급속 충전기 꽂을 때마다 튕김 현상이 반복됩니다.</div></body></html>'
    )
    # 6 keywords return empty HTTP 200, 7th returns hit_html, then fetch_post_detail gets post_html
    mock_client_b.request.side_effect = [
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, hit_html, b""),
        (200, post_html, b""),
    ]
    bobae_out = str(tmp_path / "bobae.json")
    with patch.object(bobae_mod, "BobaedreamScraper", return_value=BobaedreamScraper(client=mock_client_b, cache_fallback=False)), \
         patch.object(sys, "argv", ["bobaedream_scraper.py", "--boards", "electric", "--keywords", "k1", "k2", "k3", "k4", "k5", "k6", "k7", "--output", bobae_out]):
        bobae_mod.main()
    assert len(load_complaints_json(bobae_out)) >= 1

    # DCInsideScraper.main(): 6 zero-match HTTP 200 searches still reach the 7th keyword
    mock_client_d = MagicMock(spec=SafeHttpClient)
    mock_client_d.is_circuit_open.return_value = False
    dc_hit = (
        '<table><tr class="ub-content" data-no="888">'
        '<td class="gall_tit"><a href="/mgallery/board/view/?id=electriccar&no=888">아토3 충전 튕김</a></td>'
        "</tr></table>"
    )
    dc_post = (
        '<html><body><span class="title_subject">아토3 충전 튕김</span>'
        '<div class="writing_view_box">BYD 아토3 급속 충전기에서 충전 튕김이 계속 발생합니다.</div></body></html>'
    )
    mock_client_d.request.side_effect = [
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, dc_hit, b""),
        (200, dc_post, b""),
    ]
    dc_out = str(tmp_path / "dc.json")
    with patch.object(dc_mod, "DCInsideScraper", return_value=DCInsideScraper(client=mock_client_d, cache_fallback=False)), \
         patch.object(sys, "argv", ["dcinside_scraper.py", "--galleries", "electriccar", "--keywords", "k1", "k2", "k3", "k4", "k5", "k6", "k7", "--output", dc_out]):
        dc_mod.main()
    assert len(load_complaints_json(dc_out)) >= 1

    # CafeForumMiner.main(): 6 zero-match HTTP 200 searches still reach the 7th keyword
    mock_client_c = MagicMock(spec=SafeHttpClient)
    mock_client_c.is_circuit_open.return_value = False
    pomppu_hit = '<a href="/zboard/view.php?id=car&no=999">아토3 충전 튕김 후기 공유합니다</a>'
    mock_client_c.request.side_effect = [
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, empty_html, b""),
        (200, pomppu_hit, b""),
    ]
    miner_inst = CafeForumMiner(client=mock_client_c, cache_fallback=False)
    cafe_out = str(tmp_path / "cafe_complaints.json")
    with patch.object(miner_mod, "CafeForumMiner", return_value=miner_inst), \
         patch.object(sys, "argv", ["cafe_forum_miner.py", "--keywords", "k1", "k2", "k3", "k4", "k5", "k6", "k7", "--output", cafe_out]):
        miner_mod.main()
    assert mock_client_c.request.call_count == 7
