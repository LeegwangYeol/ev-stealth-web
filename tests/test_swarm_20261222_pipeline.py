"""Regression tests for 2026-12-22 Backend Crawler/Scraper/Filter fixes."""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from crawlers.bobaedream import BobaeDreamCrawler, is_deleted_or_restricted as bd_blocked
from crawlers.dcinside import DCInsideCrawler, is_deleted_or_restricted as dc_blocked
from filters.defect_classifier import DefectClassifier
from filters.spam_filter import SpamFilter
from scrapers.bobaedream_scraper import BobaedreamScraper
from scrapers.common_utils import SafeHttpClient as ScraperHttpClient
from scrapers.dcinside_scraper import DCInsideScraper
from utils.http_client import SafeHttpClient


def test_bobaedream_list_page_and_pagination_ignore_block_phrases_in_titles() -> None:
    """List-page titles containing anti-bot phrases must not trigger false WAF blocks."""
    list_html = """
    <html><body>
      <table class="bbslist">
        <tr><td><a href="/view?code=electric&No=1001">비정상적인 접근입니다 자꾸 뜨네요 해결법</a></td></tr>
        <tr><td><a href="/view?code=electric&No=1002">접근이 차단되었습니다 오류 문의</a></td></tr>
        <tr><td><a href="/view?code=electric&No=1003">reCAPTCHA 자꾸 뜨는데 어떻게 하나요</a></td></tr>
      </table>
    </body></html>
    """
    post_html = """
    <html><body>
      <strong class="title">비정상적인 접근입니다 자꾸 뜨네요 해결법</strong>
      <div class="bodyCont">웹사이트 로그인 시 비정상적인 접근 안내가 계속 표시되어 문의합니다. 캐시 삭제 후 정상화되었습니다.</div>
    </body></html>
    """
    client = MagicMock(spec=SafeHttpClient)
    client.warm_up_session.return_value = True
    client.get.side_effect = [
        (200, list_html, list_html.encode("utf-8")),
        (200, post_html, post_html.encode("utf-8")),
        (200, post_html, post_html.encode("utf-8")),
        (200, post_html, post_html.encode("utf-8")),
    ]
    crawler = BobaeDreamCrawler(client=client)

    items = crawler.parse_list_page(list_html, "electric")
    assert [it["post_id"] for it in items] == ["1001", "1002", "1003"]

    posts = crawler.crawl_board("electric", pages=1, limit=5)
    assert len(posts) == 3

    # Genuine empty block pages & unconditional blocks still return []
    assert crawler.parse_list_page("<html><body>비정상적인 접근입니다.</body></html>", "electric") == []
    assert crawler.parse_list_page(
        "<html><head><title>Just a moment...</title></head><body><a href='/view?code=electric&No=1'>x</a></body></html>",
        "electric",
    ) == []
    assert crawler.parse_list_page(
        "<html><head><title>403 Forbidden</title></head><body><a href='/view?code=electric&No=1'>x</a></body></html>",
        "electric",
    ) == []
    assert bd_blocked("<html><body>비정상적인 접근입니다.</body></html>") == (True, "abnormal_access_blocked")


def test_dcinside_list_page_and_pagination_ignore_block_phrases_in_titles() -> None:
    """DCInside gallery list titles containing block/CAPTCHA phrases must not abort crawling."""
    list_html = """
    <html><body>
      <table>
        <tr class="ub-content us-post" data-no="2001">
          <td class="gall_tit ub-word"><a href="/board/view/?id=car_new1&no=2001">reCAPTCHA 인증 무한루프 걸리네요</a></td>
          <td class="gall_date" title="2026-12-22 03:00:00">03:00</td>
        </tr>
        <tr class="ub-content us-post" data-no="2002">
          <td class="gall_tit ub-word"><a href="/board/view/?id=car_new1&no=2002">매니저가 차단 해제 기준이 뭔가요</a></td>
          <td class="gall_date" title="2026-12-22 03:05:00">03:05</td>
        </tr>
        <tr class="ub-content us-post" data-no="2003">
          <td class="gall_tit ub-word"><a href="/board/view/?id=car_new1&no=2003">비정상적인 접근입니다 계속 떠요</a></td>
          <td class="gall_date" title="2026-12-22 03:10:00">03:10</td>
        </tr>
      </table>
    </body></html>
    """
    post_html = """
    <html><body>
      <span class="title_subject">reCAPTCHA 인증 무한루프 걸리네요</span>
      <div class="write_div">모바일 데이터에서 계속 인증 화면이 떠서 와이파이로 바꾸니 정상적으로 글쓰기가 되었습니다. 다른 분들도 참고하세요.</div>
    </body></html>
    """
    client = MagicMock(spec=SafeHttpClient)
    client.warm_up_session.return_value = True
    client.get.side_effect = [
        (200, list_html, list_html.encode("utf-8")),
        (200, post_html, post_html.encode("utf-8")),
        (200, post_html, post_html.encode("utf-8")),
        (200, post_html, post_html.encode("utf-8")),
    ]
    crawler = DCInsideCrawler(client=client)

    items = crawler.parse_gallery_list(list_html, "car_new1")
    assert [it["post_id"] for it in items] == ["2001", "2002", "2003"]

    posts = crawler.crawl_gallery("car_new1", pages=1, limit=5)
    assert len(posts) == 3

    assert crawler.parse_gallery_list("<html><body>접근이 차단되었습니다.</body></html>", "car_new1") == []
    assert crawler.parse_gallery_list(
        "<html><head><title>429 Too Many Requests</title></head><body><tr class='ub-content' data-no='1'><td class='gall_tit'><a href='/board/view/?id=car_new1&no=1'>글</a></td></tr></body></html>",
        "car_new1",
    ) == []
    assert dc_blocked("<html><body>접근이 차단되었습니다.</body></html>") == (True, "ip_blocked")


def test_dcinside_scraper_skips_preceding_icon_and_js_anchors_in_gall_tit() -> None:
    """DCInsideScraper.parse_gallery_list must pick the real post link when preceded by js/hash/icon anchors."""
    scraper = DCInsideScraper(client=ScraperHttpClient(min_delay=0.0, max_delay=0.0))
    html_doc = """
    <table>
      <tr class="ub-content us-post" data-no="3001">
        <td class="gall_tit ub-word">
          <a href="javascript:;"><em class="icon_img"></em></a>
          <a href="#" onclick="return false;"><span></span></a>
          <a href="/mgallery/board/view/?id=electriccar&no=3001">아이오닉5 ICCU 경고등 점등 후 멈춤</a>
          <a class="reply_numbox" href="/mgallery/board/view/?id=electriccar&no=3001#comment_box"><span class="reply_num">[12]</span></a>
        </td>
      </tr>
      <tr class="ub-content us-post" data-no="3002">
        <td class="gall_tit ub-word">
          <a href="/board/electriccar/3002">[공지] 갤러리 이용 수칙 안내</a>
        </td>
      </tr>
    </table>
    """
    items = scraper.parse_gallery_list(html_doc, "electriccar")
    assert len(items) == 1
    assert items[0]["post_id"] == "3001"
    assert items[0]["title"] == "아이오닉5 ICCU 경고등 점등 후 멈춤"
    assert items[0]["desktop_url"] == "https://gall.dcinside.com/mgallery/board/view/?id=electriccar&no=3001"
    scraper.close(force=True)


def test_bobaedream_scraper_handles_unclosed_html4_dd_comments_and_nested_dd() -> None:
    """BobaedreamScraper.parse_post_detail must separate unclosed <dd> comments and exclude footer HTML."""
    scraper = BobaedreamScraper(client=ScraperHttpClient(min_delay=0.0, max_delay=0.0))

    unclosed_html = """
    <html><body>
      <strong class="title">EV6 주행 중 진동 문의</strong>
      <div class="bodyCont">고속 주행 시 핸들 진동이 너무 심해서 센터 입고 예정입니다.</div>
      <div id="cmt_list">
        <dl>
          <dd class="comment">저도 동일한 진동 증상으로 사업소 예약했습니다.
          <dd class="comment">감속기 마운트 점검 꼭 받아보시길 추천합니다.
        </dl>
      </div>
      <footer>보배드림 하단 푸터 저작권 안내</footer>
    </body></html>
    """
    detail = scraper.parse_post_detail(unclosed_html, "https://www.bobaedream.co.kr/view?code=electric&No=501")
    assert len(detail["comments"]) == 2
    assert "저도 동일한 진동 증상으로 사업소 예약했습니다." in detail["comments"][0]
    assert "감속기 마운트 점검" not in detail["comments"][0]
    assert "감속기 마운트 점검 꼭 받아보시길 추천합니다." in detail["comments"][1]
    assert "하단 푸터" not in detail["comments"][1]

    # Without #cmt_list wrapper, still splits unclosed <dd> and stops at </dl>/<footer>
    bare_unclosed_html = """
    <html><body>
      <strong class="title">아이오닉6 후기</strong>
      <div class="bodyCont">본문 내용이 충분히 길게 들어갑니다.</div>
      <dl>
        <dd id="cmt_1">첫 번째 미닫힘 댓글 내용입니다.
        <dd id="cmt_2">두 번째 미닫힘 댓글 내용입니다.
      </dl>
      <footer>하단 푸터 텍스트</footer>
    </body></html>
    """
    detail_bare = scraper.parse_post_detail(bare_unclosed_html, "https://www.bobaedream.co.kr/view?code=electric&No=502")
    assert len(detail_bare["comments"]) == 2
    assert "두 번째" not in detail_bare["comments"][0]
    assert "하단 푸터" not in detail_bare["comments"][1]

    # Existing closed nested <dd> behavior remains preserved
    nested_closed_html = """
    <html><body>
      <strong class="title">아이오닉5 후기</strong>
      <div class="bodyCont">본문 내용이 충분히 길게 들어갑니다.</div>
      <dd class="comment">원댓글 내용입니다.<dd class="reply">대댓글 내용입니다.</dd></dd>
    </body></html>
    """
    detail_nested = scraper.parse_post_detail(nested_closed_html, "https://www.bobaedream.co.kr/view?code=electric&No=503")
    assert len(detail_nested["comments"]) == 1
    assert "원댓글 내용입니다." in detail_nested["comments"][0]
    scraper.close(force=True)


def test_defect_classifier_base_defect_lexicon_and_ieum_guard() -> None:
    """Core defect nouns in _BASE_DEFECT_WORDS must carry negative polarity even alongside praise or negated defects."""
    clf = DefectClassifier()

    complaints = [
        "내 차 출고했는데 단차는 없는데 진동이 심해요",
        "내 차 출고했는데 단차는 없는데 경고등이 자꾸 떠요",
        "내 차 승차감은 좋고 만족하는데 주행 중 떨림이 너무 심해요",
        "내 차 승차감 만족하는데 주행 중 소음이 너무 심해요",
        "내 차 실내 마감은 좋고 만족하지만 화면 블랙아웃이 자꾸 생겨요",
        "내 차 출고했는데 단차는 없는데 화면 블랙아웃이 자꾸 생겨요",
    ]
    for text in complaints:
        rec = clf.classify(text)
        assert rec.is_authentic_defect is True, f"False negative for: {text} -> {rec}"
        assert rec.sentiment_polarity < 0.0, f"Expected negative polarity for: {text} -> {rec}"

    # Even without concessive marker, unrepresented defect noun keeps overall polarity negative
    s3_blk = clf.evaluate_stage3_scoping("내 차 실내 마감은 좋고 만족하는데 화면 블랙아웃이 자꾸 생겨요")
    assert s3_blk["polarity"] < 0.0

    # '이음새' homograph must not score as '이음' defect
    rec_seam = clf.classify("내 차 출고했는데 패널 이음새 마감 좋고 아주 만족해요")
    assert rec_seam.is_authentic_defect is False
    s3_seam = clf.evaluate_stage3_scoping("내 차 출고했는데 패널 이음새 마감 좋고 아주 만족해요")
    assert "이음" not in s3_seam["matched_terms"]
    assert s3_seam["polarity"] > 0.0


def test_defect_classifier_cross_clause_multi_part_and_inflected_affirmatives() -> None:
    """Multi-part defects with attached affixes and '됐고'/'났고'/'이고' must not bleed into trailing negations."""
    clf = DefectClassifier()

    cases = [
        ("내 차 12V 방전됐고 단차는 없어요", "12V 방전"),
        ("내 차 ICCU 고장이고 단차는 없어요", "ICCU"),
        ("내 차 주행 중 급발진 났고 단차는 없어요", "급발진"),
        ("내 차 도장 불량이고 누수는 없어요", "도장 불량"),
    ]
    for text, expected_affirmed in cases:
        s3 = clf.evaluate_stage3_scoping(text)
        assert expected_affirmed not in s3["negated_defects"], f"Falsely negated {expected_affirmed} in {text}: {s3}"
        assert "단차" in s3["negated_defects"] or "누수" in s3["negated_defects"]
        rec = clf.classify(text)
        assert rec.is_authentic_defect is True, f"Expected authentic defect for '{text}': {rec}"
        assert rec.sentiment_polarity < 0.0

    # Preserves '아니고' negation behavior
    s3_neg = clf.evaluate_stage3_scoping("내 차 ICCU 고장 아니고 단차도 없어요")
    assert "고장" in s3_neg["negated_defects"]
    rec_neg = clf.classify("내 차 ICCU 고장 아니고 단차도 없어요")
    assert rec_neg.is_authentic_defect is False


def test_defect_classifier_acoustic_soriga_negation_and_expected_output_guard() -> None:
    """Acoustic defect negations with '소리가 안 들려요' must negate, while '깜빡이 소리가 안 나요' stays a defect."""
    clf = DefectClassifier()

    neg_text = "내 차 출고했는데 풍절음 소리가 전혀 안 들려요"
    s3_neg = clf.evaluate_stage3_scoping(neg_text)
    assert "풍절음" in s3_neg["negated_defects"]
    rec_neg = clf.classify(neg_text)
    assert rec_neg.is_authentic_defect is False
    assert rec_neg.sentiment_polarity > 0.0

    # Feature output absence remains a real defect
    rec_blinker = clf.classify("내 차 주행 중 깜빡이 소리가 안 나요")
    assert rec_blinker.is_authentic_defect is True
    assert rec_blinker.sentiment_polarity < 0.0

    # Defect-caused sound absence must not falsely negate '결함'
    s3_defect_cause = clf.evaluate_stage3_scoping("내 차 결함으로 소리가 안 나요")
    assert "결함" not in s3_defect_cause["negated_defects"]


def test_defect_classifier_coolant_leak_routes_to_battery_charging() -> None:
    """'냉각수 누수' must classify under BATTERY_CHARGING rather than being overridden by generic '누수' in BUILD_QUALITY."""
    clf = DefectClassifier()
    rec = clf.classify("내 차 주행 중 냉각수 누수 경고등 떴어요")
    assert rec.is_authentic_defect is True
    assert rec.defect_category == "BATTERY_CHARGING"

    # Generic cabin leak without coolant still maps to BUILD_QUALITY
    rec_cabin = clf.classify("내 차 비 오는 날 트렁크 누수 발생했어요")
    assert rec_cabin.is_authentic_defect is True
    assert rec_cabin.defect_category == "BUILD_QUALITY"


def test_spam_filter_retains_owner_defect_questions_with_inflected_predicates() -> None:
    """Stage 1 must keep owner defect questions containing '파손', '멈췄', or operational malfunction predicates."""
    sf = SpamFilter()

    retained = [
        "내 차 주행 중 파손됐는데 어떡하나요?",
        "내 차 주행 중 갑자기 멈췄는데 렉카 불러야 하나요?",
        "내 차 주행 중에 갑자기 안 켜지는데 왜 이러나요?",
        "내 차 충전 후 문이 안 열려요 어떡해야 하나요?",
        "내 차 주행 중 브레이크 페달이 안 밟혀요 원래 이런가요?",
    ]
    for text in retained:
        is_discarded, reason = sf.evaluate_stage1_noise(text)
        assert is_discarded is False, f"Genuine owner question discarded: {text} ({reason})"

    # Pure prospective buyer / non-defect inquiries remain filtered
    for buyer_q in (
        "전기차 살까요 말까요? 모델Y 승차감 어떤가요?",
        "아파트 건물 차단기 등록 어떻게 하나요?",
    ):
        is_discarded, _ = sf.evaluate_stage1_noise(buyer_q)
        assert is_discarded is True, f"Prospective/general inquiry not filtered: {buyer_q}"
