"""Regression tests for 2026-12-23 Backend Pipeline remediation (crawlers, scrapers, filters, models, utils)."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import sys
import time
from unittest.mock import MagicMock

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from crawlers.base_crawler import BaseCrawler
from crawlers.bobaedream import BobaeDreamCrawler
from crawlers.dcinside import DCInsideCrawler
from filters.defect_classifier import DefectClassifier
from filters.spam_filter import SpamFilter
from filters.vehicle_matcher import BRAND_KIA, BRAND_TESLA, extract_vehicle_info
from models.complaint import (
    ComplaintRecord,
    DSIBreakdown,
    DailyReportPayload,
    RawPost,
    validate_report_entry,
)
from scrapers.blind_scraper import BlindScraper
from scrapers.bobaedream_scraper import BobaedreamScraper
from scrapers.common_utils import (
    SafeHttpClient as ScraperHttpClient,
    clean_html_text as scraper_clean_html_text,
    extract_balanced_tag_content,
    strip_non_body_html,
)
from scrapers.dcinside_scraper import DCInsideScraper
from utils.http_client import SafeHttpClient, clean_html_text as utils_clean_html_text
from utils.json_writer import read_daily_reports, write_daily_reports


# ---------------------------------------------------------------------------
# 1. Crawlers
# ---------------------------------------------------------------------------


def test_bobaedream_crawler_parse_comments_unclosed_html4_dd_and_footer_isolation() -> None:
    """BobaeDreamCrawler.parse_comments_html must separate unclosed <dd> comments and exclude footer text."""
    crawler = BobaeDreamCrawler(client=MagicMock(spec=SafeHttpClient))

    unclosed_html = """
    <html><body>
      <div id="cmt_list">
        <dl>
          <dd class="comment">첫 번째 미닫힘 댓글 본문입니다.
          <dd class="comment">두 번째 미닫힘 댓글 본문입니다.
        </dl>
      </div>
      <footer>보배드림 하단 푸터 저작권 안내</footer>
    </body></html>
    """
    comments = crawler.parse_comments_html(unclosed_html)
    assert len(comments) == 2
    assert "첫 번째 미닫힘 댓글 본문입니다." in comments[0]
    assert "두 번째" not in comments[0]
    assert "두 번째 미닫힘 댓글 본문입니다." in comments[1]
    assert "하단 푸터" not in comments[1]

    # Without #cmt_list wrapper, still scopes to <dl> and stops at </dl>/<footer>
    bare_html = """
    <html><body>
      <dl>
        <dd id="cmt_101">아이디 기반 미닫힘 댓글 1입니다.
        <dd id="cmt_102">아이디 기반 미닫힘 댓글 2입니다.
      </dl>
      <footer>푸터 텍스트 제외</footer>
    </body></html>
    """
    bare_comments = crawler.parse_comments_html(bare_html)
    assert len(bare_comments) == 2
    assert "댓글 2" not in bare_comments[0]
    assert "푸터" not in bare_comments[1]

    # Closed nested <dd> remains intact
    closed_html = '<dd class="comment">원댓글 내용<dd class="reply">대댓글 내용</dd></dd>'
    closed_comments = crawler.parse_comments_html(closed_html)
    assert len(closed_comments) == 1
    assert "원댓글 내용" in closed_comments[0]


def test_crawlers_whitespace_only_200_falls_back_to_cache() -> None:
    """Whitespace-only HTTP 200 responses must fall back to cached post across Base/Bobae/DCInside."""
    cached_post = {"platform": "test", "post_id": "1", "title": "Cached", "content": "Cached body"}

    # BaseCrawler
    class DummyBase(BaseCrawler):
        def parse_post_detail(self, html_content: str, post_url: str, **kwargs):
            return {"title": html_content}

    base_client = MagicMock(spec=SafeHttpClient)
    base_client.last_response_truncated = False
    base_client.get.return_value = (200, "   \t\n  ", b"   \t\n  ")
    base = DummyBase(client=base_client)
    base._store_cached_post("https://example.com/post/1", cached_post)
    assert base.fetch_post("https://example.com/post/1") == cached_post

    # BobaeDreamCrawler
    bobae_client = MagicMock(spec=SafeHttpClient)
    bobae_client.last_response_truncated = False
    bobae_client.get.return_value = (200, "  \n\t ", b"  \n\t ")
    bobae = BobaeDreamCrawler(client=bobae_client)
    bobae_url = "https://www.bobaedream.co.kr/view?code=electric&No=1234"
    bobae._store_cached_post(bobae_url, cached_post)
    assert bobae.fetch_post(bobae_url) == cached_post

    # DCInsideCrawler (both desktop and mobile fallback returning whitespace-only)
    dc_client = MagicMock(spec=SafeHttpClient)
    dc_client.last_response_truncated = False
    dc_client.get.side_effect = [
        (200, "   \n  ", b"   \n  "),
        (200, "\t  \n", b"\t  \n"),
    ]
    dc = DCInsideCrawler(client=dc_client)
    dc_url = "https://gall.dcinside.com/board/view/?id=car_new1&no=5678"
    dc._store_cached_post(dc_url, cached_post)
    assert dc.fetch_post(dc_url) == cached_post


# ---------------------------------------------------------------------------
# 2. Scrapers
# ---------------------------------------------------------------------------


def test_scraper_title_suffix_stripping_linear_time_on_unicode_spaces() -> None:
    """Fallback <title> suffix stripping must run in linear O(N) time on Unicode whitespace."""
    ws_pad = "\u2003" * 8000
    bobae = BobaedreamScraper(client=ScraperHttpClient(min_delay=0.0, max_delay=0.0))
    dc = DCInsideScraper(client=ScraperHttpClient(min_delay=0.0, max_delay=0.0))
    try:
        bobae_html = f"<html><head><title>{ws_pad}EV6 주행 후기</title></head><body></body></html>"
        t0 = time.monotonic()
        b_res = bobae.parse_post_detail(bobae_html, "https://www.bobaedream.co.kr/view?code=electric&No=1")
        assert time.monotonic() - t0 < 0.5
        assert b_res == {} or "EV6 주행 후기" in b_res.get("title", "")

        dc_html = f"<html><head><title>{ws_pad}아이오닉5 질문</title></head><body></body></html>"
        t1 = time.monotonic()
        d_res = dc.parse_post_detail(dc_html, "https://gall.dcinside.com/board/view/?id=car_new1&no=1", "car_new1", "1")
        assert time.monotonic() - t1 < 0.5
        assert d_res == {} or "아이오닉5 질문" in d_res.get("title", "")

        # Verify valid suffix stripping still works
        b_suff = "<html><head><title>아이오닉5 ICCU 후기 - 보배드림</title></head><body><div class='bodyCont'>충전 중 경고등이 계속 떠서 사업소에 입고했습니다. 점검 결과를 공유합니다.</div></body></html>"
        assert bobae.parse_post_detail(b_suff, "https://www.bobaedream.co.kr/view?code=electric&No=2")["title"] == "아이오닉5 ICCU 후기"

        d_suff = "<html><head><title>EV6 진동 문의 - 전기차 갤러리</title></head><body><div class='write_div'>고속 주행 시 핸들 진동이 너무 심해서 서비스센터 방문 예정입니다.</div></body></html>"
        assert dc.parse_post_detail(d_suff, "https://gall.dcinside.com/board/view/?id=electric&no=2", "electric", "2")["title"] == "EV6 진동 문의"
    finally:
        bobae.close(force=True)
        dc.close(force=True)


def test_html5_abrupt_comments_handled_across_scrapers() -> None:
    """HTML5 abrupt comments (<!--> and <!--->) must not swallow subsequent HTML or __NEXT_DATA__."""
    abrupt_html = "<!--><p>실제 본문</p><!-- other -->"
    assert scraper_clean_html_text(abrupt_html) == "실제 본문"
    assert "<p>실제 본문</p>" in strip_non_body_html(abrupt_html)

    abrupt_dash = "<!---><p>두번째 본문</p><!-- tail -->"
    assert scraper_clean_html_text(abrupt_dash) == "두번째 본문"

    balanced_html = '<div class="box"><!--><span>내용</span></div><!-- end -->'
    inner = extract_balanced_tag_content(balanced_html, '<div class="box">')
    assert "<span>내용</span>" in inner

    blind = BlindScraper(client=ScraperHttpClient(min_delay=0.0, max_delay=0.0))
    try:
        next_html = (
            '<html><body><!--><script id="__NEXT_DATA__" type="application/json">'
            '{"props": {"pageProps": {"ok": true}}}</script><!-- trailing --></body></html>'
        )
        extracted = blind._extract_next_data(next_html)
        assert extracted == {"props": {"pageProps": {"ok": True}}}
    finally:
        blind.close(force=True)


def test_bobaedream_scraper_parse_board_list_numeric_hex_entity_href() -> None:
    """parse_board_list must decode numeric/hex HTML entities (&#38;, &#x26;) before matching query params."""
    scraper = BobaedreamScraper(client=ScraperHttpClient(min_delay=0.0, max_delay=0.0))
    try:
        html_doc = """
        <html><body>
          <a href="/view?code=electric&#38;No=12345">아이오닉5 ICCU 리콜 후기</a>
          <a href="/view?code=electric&#x26;No=67890">EV6 충전 오류 문의</a>
        </body></html>
        """
        items = scraper.parse_board_list(html_doc, "electric")
        assert [it["post_no"] for it in items] == ["12345", "67890"]
        assert items[0]["url"] == "https://www.bobaedream.co.kr/view?code=electric&No=12345"
        assert items[1]["url"] == "https://www.bobaedream.co.kr/view?code=electric&No=67890"
    finally:
        scraper.close(force=True)


# ---------------------------------------------------------------------------
# 3. Filters
# ---------------------------------------------------------------------------


def test_defect_classifier_eopsi_and_service_refusal_negation() -> None:
    """'없이 잘 됨' must negate defect; service refusal ('수리 안 해줘요') must not negate defect."""
    clf = DefectClassifier()

    for praise in (
        "내 차 출고했는데 단차 없이 잘 됨",
        "내 차 아이오닉5 출고했는데 단차 없이 잘 됐어요",
    ):
        rec = clf.classify(praise)
        assert rec.is_authentic_defect is False, f"Expected praise to be rejected: {praise}"
        assert "단차" in clf.evaluate_stage3_scoping(praise)["negated_defects"]

    for complaint in (
        "내 차 아이오닉5 출고했는데 단차 수리 안 해줘요",
        "내 차 모델3 누수 AS 안 해줍니다",
        "내 차 아이오닉5 ICCU 대차 안 해줘서 미치겠네",
    ):
        rec = clf.classify(complaint)
        assert rec.is_authentic_defect is True, f"Expected service refusal complaint to pass: {complaint}"
        assert rec.sentiment_polarity < 0.0


def test_vehicle_matcher_hangul_kia_ev_no_drive_collision() -> None:
    """'드라이브 3/4' must not collide with Kia EV3/EV4 Hangul colloquialisms."""
    assert extract_vehicle_info("원페달 드라이브 3단계 먹통됨", "") != (BRAND_KIA, "EV3")
    assert extract_vehicle_info("테슬라 풀 셀프 드라이브 3 오류", "")[0] == BRAND_TESLA
    assert extract_vehicle_info("에코 드라이브 4로 주행 중", "") != (BRAND_KIA, "EV4")
    # Valid Kia Hangul colloquialisms still match
    assert extract_vehicle_info("기아이브이6 충전 오류", "") == (BRAND_KIA, "EV6")
    assert extract_vehicle_info("이븨3 주행거리 후기", "") == (BRAND_KIA, "EV3")


def test_defect_classifier_double_negation_hearsay_ji_stem_and_compounds() -> None:
    """Verify pyeoni double-negation, double-negated -지 않-, hearsay, passive -지 않-, and compound negation."""
    clf = DefectClassifier()

    # 1. '편이' / '편도' negation
    assert clf.classify("내 차 아이오닉5 주행 중 진동이 심한 편이 아니에요").is_authentic_defect is False
    assert clf.classify("내 차 아이오닉5 주행 중 진동이 심한 편도 아니에요").is_authentic_defect is False

    # 2. Double negation '안 <verb>지/지는 않*'
    rec_dn = clf.classify("내 차 아이오닉5 주행 중 소음이 안 들리지는 않네요")
    assert "소음" not in clf.evaluate_stage3_scoping("내 차 아이오닉5 주행 중 소음이 안 들리지는 않네요")["negated_defects"]
    assert rec_dn.sentiment_polarity < 0.0

    # 3. Hearsay quotatives (-다더라, -다잖아, -댔는데)
    for hearsay_complaint in (
        "내 차 단차 없다더라 진짜 심하네요",
        "내 차 잡소리 없다잖아요 개심함",
        "내 차 단차 없댔는데 진짜 심함",
        "내 차 단차 안 난다잖아요 진짜 심함",
    ):
        s3 = clf.evaluate_stage3_scoping(hearsay_complaint)
        assert s3["negated_defects"] == [], f"Hearsay should not negate: {hearsay_complaint}"
        assert clf.classify(hearsay_complaint).is_authentic_defect is True

    # 4. Passive/degree/emission -지 않*
    for negated_post in (
        "내 차 아이오닉5 주행 중 배터리 결함이 발견되지 않았어요",
        "내 차 아이오닉5 출고 후 1년째 배터리 방전이나 고장이 확인되지 않았어요",
        "내 차 아이오닉5 주행 중 소음이 크지 않아요",
        "내 차 아이오닉5 주행 중 잡소리 나오지 않아요",
    ):
        rec = clf.classify(negated_post)
        assert rec.is_authentic_defect is False, f"Negated defect should not pass: {negated_post}"

    # 5. Compound defect negation ('브레이크 밀림')
    rec_comp = clf.classify("내 차 EV6 주행하는데 브레이크 밀림은 전혀 없어요")
    assert rec_comp.is_authentic_defect is False
    assert "브레이크 밀림" in clf.evaluate_stage3_scoping("내 차 EV6 주행하는데 브레이크 밀림은 전혀 없어요")["negated_defects"]


def test_spam_filter_declarative_nayo_gayo_and_water_leak_inflections() -> None:
    """Declarative '-나요/-가요' complaints with smell/sound and inflected water leaks must pass Stage 1 & 2."""
    sf = SpamFilter()
    clf = DefectClassifier()

    assert sf.is_spam("내 차 주행 중 이상한 냄새가 자꾸 나요") is False
    assert sf.is_spam("내 차 단차 때문에 서비스센터 수리하러 가요") is False
    # True buyer inquiry still discarded
    assert sf.is_spam("전기차 보조금 올해 얼마 나오나요") is True

    # Stage 1 & Stage 2 accept declarative smell complaint
    smell_post = "내 차 주행 중 이상한 냄새가 자꾸 나요"
    assert clf.evaluate_stage1_noise(smell_post)[0] is False
    assert clf.evaluate_stage2_ownership(smell_post)[0] is True

    for leak_post in (
        "내 차 세차하고 트렁크 바닥에 물 고여서 썩음",
        "내 차 비 오는 날 트렁크에 물 샌다",
    ):
        rec = clf.classify(leak_post)
        assert rec.is_authentic_defect is True, f"Expected water leak complaint to pass: {leak_post}"


# ---------------------------------------------------------------------------
# 4. Models & Utils
# ---------------------------------------------------------------------------


def test_utils_clean_html_text_quoted_gt_literal_lt_and_bytearray() -> None:
    """utils.http_client.clean_html_text must handle '>' inside attributes, literal '<', and bytearray."""
    attr_gt = '<div title="a > b"><img src="x.png" alt="1 > 2">실제 본문</div>'
    assert utils_clean_html_text(attr_gt) == "실제 본문"

    cmp_html = "<p>주행거리 < 300 그리고 속도 > 100</p><span>확인</span>"
    assert utils_clean_html_text(cmp_html) == "주행거리 < 300 그리고 속도 > 100\n확인"

    assert utils_clean_html_text(bytearray(b"<p>\xec\x95\x88\xeb\x85\x95</p>")) == "안녕"


def test_http_client_disk_cache_rejects_symlinks_and_nan_json(tmp_path: Path) -> None:
    """SafeHttpClient.get_cached_response must ignore symlinked cache files and non-RFC-8259 NaN JSON."""
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    client = SafeHttpClient(cache_dir=str(cache_dir), min_delay=0.0, max_delay=0.0)
    url = "https://example.com/item/1"
    key = client._cache_key(url)

    # 1. Symlinked cache file must not be read
    secret_target = tmp_path / "secret.json"
    secret_target.write_text(json.dumps({"status": 200, "text": "LEAKED"}), encoding="utf-8")
    symlink_cache = cache_dir / f"{key}.json"
    os.symlink(secret_target, symlink_cache)
    assert client.get_cached_response(url) is None
    symlink_cache.unlink()

    # 2. Non-standard NaN constant in cache JSON must be rejected
    symlink_cache.write_text('{"status": 200, "text": "ok", "time": NaN}', encoding="utf-8")
    assert client.get_cached_response(url) is None


def test_models_reject_nan_json_and_validate_strict_category_and_dsi() -> None:
    """from_dict/from_json must reject NaN JSON; validate_report_entry strict catches blank category & DSIBreakdown."""
    nan_payload = '{"generated_at": "2026-12-23T00:00:00Z", "reports": [{"id": "1", "title": "x", "severity_index": NaN}]}'
    parsed = DailyReportPayload.from_json(nan_payload)
    assert parsed.reports == []
    assert parsed.quarantined_count == 1
    assert "Corrupt JSON" in parsed.quarantined_reports[0]["reason"]

    with pytest.raises(ValueError, match="Failed to parse JSON"):
        ComplaintRecord.from_dict('{"id": "1", "title": "x", "severity_index": NaN}', strict=True)

    raw_nan = RawPost.from_dict('{"post_id": "1", "title": NaN}')
    assert raw_nan.post_id == ""

    # strict=True catches blank alias 'category' when 'defect_category' is absent
    ok_cat, _ = validate_report_entry({"id": "1", "title": "제목", "category": ""}, strict=True)
    assert ok_cat is False

    # strict=True catches mutated DSIBreakdown with NaN or out-of-bounds dimension
    dsi = DSIBreakdown(safety=5.0)
    dsi.safety = float("nan")
    ok_dsi_nan, _ = validate_report_entry({"id": "1", "title": "제목", "dsi_breakdown": dsi}, strict=True)
    assert ok_dsi_nan is False

    dsi2 = DSIBreakdown(safety=5.0)
    dsi2.functional = 15.0
    ok_dsi_oob, _ = validate_report_entry({"id": "1", "title": "제목", "dsi_breakdown": dsi2}, strict=True)
    assert ok_dsi_oob is False


def test_json_writer_lock_timeout_protection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """write_daily_reports must fail on lock timeout; read_daily_reports must not quarantine without lock."""
    import tracker.atomic_writer as atomic_writer

    dest = tmp_path / "daily_reports.json"
    dest.write_text("{corrupt json", encoding="utf-8")

    class TimedOutLock:
        def __init__(self, *args, **kwargs):
            self.fail_on_timeout = kwargs.get("fail_on_timeout", False)
            self.acquired = False

        def __enter__(self):
            if self.fail_on_timeout:
                raise TimeoutError("Simulated lock timeout")
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(atomic_writer, "FileLock", TimedOutLock)

    with pytest.raises(TimeoutError):
        write_daily_reports([], output_path=str(dest))

    # read_daily_reports must NOT quarantine the file when lock.acquired is False
    res = read_daily_reports(str(dest), quarantine_corrupted=True)
    assert res == {"reports": [], "statistics": {}}
    assert dest.exists()
