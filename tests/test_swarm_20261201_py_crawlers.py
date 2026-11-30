"""
Regression tests for py-crawlers swarm audit (2026-12-01).
Covers:
1. _find_tag_end / _iter_open_tags O(N) linear time on interleaved unclosed quotes + '<tag'.
2. _extract_attr_value quote-aware attribute scanning (ignoring 'href='/'class=' inside earlier quoted values).
3. _normalize_iso_timestamp ReDoS prevention on overlapping whitespace quantifiers (BobaeDream & DCInside).
4. _extract_td_inner_by_class balanced nested <td> support and quote-aware class matching.
5. DCInsideCrawler.parse_gallery_list '&amp;no=' fallback and nested table handling.
6. build_list_url / build_search_url lone UTF-16 surrogate sanitization.
7. Compatibility module re-exports (__all__).
"""

from __future__ import annotations

import importlib
import time
from unittest.mock import MagicMock

from crawlers.base_crawler import _extract_attr_value, _find_tag_end, _iter_open_tags
from crawlers.bobaedream import BobaeDreamCrawler, _normalize_iso_timestamp as bd_ts
from crawlers.dcinside import (
    DCInsideCrawler,
    _extract_td_inner_by_class,
    _normalize_iso_timestamp as dc_ts,
)
from utils.http_client import SafeHttpClient


def test_find_tag_end_interleaved_unclosed_quotes_linear_time() -> None:
    payload = '<div a="x> b="' * 5001
    t0 = time.perf_counter()
    tags = list(_iter_open_tags(payload, "div"))
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.25
    assert len(tags) == 5001

    # Valid '>' inside quoted attributes still preserved
    assert _find_tag_end('<div data-expr="a > b" data-lt="1 < 2" class="bodyCont">', 4) == 55
    assert _find_tag_end('<div class="unclosed>text', 4) == 20


def test_extract_attr_value_quote_aware_scanning() -> None:
    attrs_href = ' onclick="location.href=\'https://evil.com\'" href="/board/view/?no=1"'
    assert _extract_attr_value(attrs_href, "href") == "/board/view/?no=1"

    attrs_cls = ' title="a class=wrong" data-class="ignored" class="gall_date"'
    assert _extract_attr_value(attrs_cls, "class") == "gall_date"

    attrs_misc = " disabled id = 'my_id' data-num=42 empty=\"\""
    assert _extract_attr_value(attrs_misc, "id") == "my_id"
    assert _extract_attr_value(attrs_misc, "data-num") == "42"
    assert _extract_attr_value(attrs_misc, "empty") == ""
    assert _extract_attr_value(attrs_misc, "disabled") is None


def test_normalize_iso_timestamp_redos_linear_time() -> None:
    pad = " " * 5000 + "x"
    t0 = time.perf_counter()
    for fn in (bd_ts, dc_ts):
        res_full = fn("2026-09-08" + pad)
        assert res_full.startswith("2026-09-08T12:00:00")
        res_kr = fn("2026년 9월 8일" + pad)
        assert res_kr.startswith("2026-09-08T12:00:00")
        res_yy = fn("26.09.08" + pad)
        assert "T" in res_yy
        assert fn("26.09.08").startswith("2026-09-08T12:00:00")
        res_md = fn("09.08" + pad)
        assert "T" in res_md
        res_md_valid = fn("09.08 10:15")
        assert "-09-08T10:15:00" in res_md_valid
    assert bd_ts("26.09.08" + pad).startswith("2026-09-08T12:00:00")
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.15

    # Weekday + meridiem formats still parse cleanly
    assert bd_ts("2026.09.08 (화) 오후 02:15").startswith("2026-09-08T14:15:00")
    assert dc_ts("2026.09.08 (화) 오후 02:15").startswith("2026-09-08T14:15:00")


def test_dcinside_extract_td_inner_by_class_nested_td_and_quoted_class() -> None:
    row_html = (
        '<td title="class=gall_tit" class="other">skip</td>'
        '<td class="gall_tit" />'
        '<td class="gall_tit ub-word">'
        '<table><tr><td>[배지]</td></tr></table>'
        '<a href="/board/view/?id=car_new1&no=777">실제 제목입니다</a>'
        "</td>"
    )
    inner = _extract_td_inner_by_class(row_html, "gall_tit")
    assert inner is not None
    assert "실제 제목입니다" in inner
    assert _extract_td_inner_by_class('<td class="gall_tit">unclosed', "gall_tit") is None


def test_dcinside_parse_gallery_list_entity_encoded_no_and_nested_table() -> None:
    dc = DCInsideCrawler(client=MagicMock(spec=SafeHttpClient))
    try:
        html = """
        <table>
          <tr class="ub-content us-post">
            <td class="gall_num">-</td>
            <td class="gall_tit ub-word">
              <table><tr><td>아이콘</td></tr></table>
              <a href="/board/view/?id=car_new1&amp;no=888111">엔티티 링크 제목</a>
            </td>
            <td class="gall_date" title="2026-12-01 03:00:00">03:00</td>
          </tr>
        </table>
        """
        items = dc.parse_gallery_list(html, "car_new1")
        assert len(items) == 1
        assert items[0]["post_id"] == "888111"
        assert items[0]["title"] == "엔티티 링크 제목"
    finally:
        dc.close()


def test_build_url_strips_lone_surrogates() -> None:
    bd = BobaeDreamCrawler(client=MagicMock(spec=SafeHttpClient))
    dc = DCInsideCrawler(client=MagicMock(spec=SafeHttpClient))
    try:
        u1 = bd.build_list_url("electric\ud800", page=1)
        u2 = bd.build_search_url("electric\ud800", "아토3\ud800", page=1, s_key="sub_bod\udfff")
        u3 = dc.build_list_url("car_new1\ud800", page=1)
        for u in (u1, u2, u3):
            u.encode("utf-8")
    finally:
        bd.close()
        dc.close()


def test_compat_reexports_importable() -> None:
    for mod_name in (
        "crawlers.bobaedream_crawler",
        "crawlers.dcinside_crawler",
        "crawlers.safe_http",
        "crawlers.safe_http_client",
    ):
        mod = importlib.import_module(mod_name)
        for sym in mod.__all__:
            assert hasattr(mod, sym), f"{mod_name} missing {sym}"
