"""Regression tests for 2026-12-25 Backend Pipeline audit fixes."""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import MagicMock

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from crawlers.bobaedream import BobaeDreamCrawler
from filters.defect_classifier import DefectClassifier
from filters.spam_filter import SpamFilter, _BOUNDED_FINANCIAL_REGEXES
from scrapers.bobaedream_scraper import BobaedreamScraper
from scrapers.common_utils import SafeHttpClient as ScraperHttpClient
from scrapers.dcinside_scraper import DCInsideScraper
from utils.http_client import SafeHttpClient


# ---------------------------------------------------------------------------
# 1. Crawlers
# ---------------------------------------------------------------------------


def test_bobaedream_crawler_crawl_posts_by_keyword_base_contract_and_kwargs() -> None:
    """BobaeDreamCrawler.crawl_posts_by_keyword accepts BaseCrawler (keyword, limit, **kwargs) safely."""
    crawler = BobaeDreamCrawler(client=MagicMock(spec=SafeHttpClient))
    crawler.search_board = MagicMock(
        side_effect=lambda board, kw, pages=1, limit=None, **kw_extra: [
            {"board_code": board, "post_id": f"{board}-1", "title": f"{kw} 글"}
        ]
    )

    # Positional limit (BaseCrawler signature) must not raise TypeError
    res_pos = crawler.crawl_posts_by_keyword("전기차", 2)
    assert len(res_pos) == 2
    assert crawler.search_board.call_args_list[0].kwargs == {"pages": 1, "limit": 2}

    # Positional zero limit returns empty immediately
    assert crawler.crawl_posts_by_keyword("전기차", 0) == []

    # Extra kwargs including 'pages' and unknown keys are forwarded/ignored without TypeError
    crawler.search_board.reset_mock()
    res_kw = crawler.crawl_posts_by_keyword("전기차", limit=5, pages=3, unknown_opt=True)
    assert len(res_kw) == 3
    assert crawler.search_board.call_args_list[0].kwargs["pages"] == 3

    # Non-iterable boards value does not raise TypeError
    res_non_iter = crawler.crawl_posts_by_keyword("전기차", boards=object(), limit=1)
    assert len(res_non_iter) == 1


# ---------------------------------------------------------------------------
# 2. Scrapers
# ---------------------------------------------------------------------------


def test_bobaedream_scraper_mixed_closed_and_unclosed_dd_comments() -> None:
    """parse_post_detail handles unclosed <dd> comments even when closed </dd> tags exist."""
    scraper = BobaedreamScraper(client=MagicMock(spec=ScraperHttpClient))

    mixed_html = """
    <html><body>
      <div class="writerProfile"><h1>테스트 제목</h1></div>
      <div class="bodyCont">본문 내용입니다.</div>
      <dl>
        <dt>공지</dt><dd>상단 공지사항입니다.</dd>
        <dt>user1</dt><dd class="comment">첫 번째 미닫힘 댓글입니다.
        <dt>user2</dt><dd class="comment">두 번째 미닫힘 댓글입니다.
      </dl>
      <footer>하단 푸터 영역입니다.</footer>
    </body></html>
    """
    detail = scraper.parse_post_detail(mixed_html, "https://www.bobaedream.co.kr/view?code=national&No=101")
    comments = detail["comments"]
    assert len(comments) == 2
    assert "첫 번째 미닫힘 댓글입니다." in comments[0]
    assert "두 번째" not in comments[0]
    assert "두 번째 미닫힘 댓글입니다." in comments[1]
    assert "하단 푸터" not in comments[1]

    # Mixed closed nested <dd> + unclosed <dd> keeps nested reply under parent
    nested_plus_unclosed = """
    <html><body>
      <div class="bodyCont">본문 내용입니다.</div>
      <div id="cmt_list">
        <dl>
          <dd class="comment">닫힌 원댓글입니다.<dd class="reply">닫힌 대댓글입니다.</dd></dd>
          <dd class="comment">뒤에 나온 미닫힘 댓글입니다.
        </dl>
      </div>
      <footer>푸터 텍스트 제외</footer>
    </body></html>
    """
    detail_nested = scraper.parse_post_detail(
        nested_plus_unclosed, "https://www.bobaedream.co.kr/view?code=national&No=102"
    )
    assert len(detail_nested["comments"]) == 2
    assert "닫힌 원댓글입니다." in detail_nested["comments"][0]
    assert "닫힌 대댓글입니다." in detail_nested["comments"][0]
    assert "뒤에 나온 미닫힘 댓글입니다." in detail_nested["comments"][1]
    assert "푸터 텍스트" not in detail_nested["comments"][1]


def test_bobaedream_scraper_search_board_uses_normalized_clean_code() -> None:
    """search_board passes normalized clean_code to parse_board_list when board_code is blank."""
    mock_client = MagicMock(spec=ScraperHttpClient)
    mock_client.request.return_value = (
        200,
        '<html><body><a href="/view?code=national&No=777">국산 전기차 리뷰 글입니다</a></body></html>',
        b"",
    )
    scraper = BobaedreamScraper(client=mock_client)
    scraper._warmed_up = True

    items = scraper.search_board("   ", "전기차", max_pages=1)
    assert len(items) == 1
    assert items[0]["board_code"] == "national"
    assert items[0]["board_name"] == "보배드림 국산차게시판"


def test_dcinside_scraper_empty_gall_writer_still_reads_data_nick() -> None:
    """DCInsideScraper.parse_post_detail extracts data-nick even when gall_writer inner HTML is empty."""
    scraper = DCInsideScraper(client=MagicMock(spec=ScraperHttpClient))
    html_doc = """
    <html><body>
      <span class="title_subject">테스트 게시글 제목</span>
      <div class="gall_writer" data-nick="테스터"></div>
      <div class="writing_view_box">주행 중 소음이 발생해서 점검 받았습니다.</div>
    </body></html>
    """
    detail = scraper.parse_post_detail(
        html_doc,
        "https://gall.dcinside.com/mgallery/board/view/?id=electriccar&no=1234",
        "electriccar",
        "1234",
    )
    assert detail["author_badge"] == "테스터"


# ---------------------------------------------------------------------------
# 3. Filters: DefectClassifier
# ---------------------------------------------------------------------------


def test_defect_classifier_negated_component_phrases_do_not_inflate_dsi_or_pass_stage4() -> None:
    """Negated defect phrases with neutral component nouns must not trigger category floor or Stage 4 pass."""
    clf = DefectClassifier()

    dsi_fire, _ = clf.compute_dsi(
        "내 차 출고 후 배터리 화재 전혀 없음",
        "BATTERY_CHARGING",
        negated_defects=["화재"],
    )
    assert dsi_fire == 0.0

    rec_neg = clf.process_post({"title": "", "content": "내 차 출고 후 충전 튕김 전혀 없는데 테쪽이네요"})
    assert rec_neg.is_authentic_defect is False

    # Mixed negated defect + un-negated operational malfunction retains category signal
    assert clf._category_has_unnegated_defect(
        "내 차 출고 후 배터리 화재 전혀 없는데 충전이 안 됨",
        "BATTERY_CHARGING",
        [],
        ["화재"],
    ) is True


def test_defect_classifier_ji_anta_hearsay_guards() -> None:
    """Hearsay '-지 않는다더니/-지않는다더니/-지 않는다면서/-지 않다던데' must not negate defects."""
    clf = DefectClassifier()

    for complaint in (
        "내 차 주행 중 소음 나지 않는다더니 진짜 심하네요",
        "내 차 주행 중 소음 나지않는다더니 진짜 심하네요",
        "내 차 주행 중 소음 들리지 않는다면서 계속 남",
        "내 차 출고 후 단차 있지 않다던데 완전 삐뚤어짐",
    ):
        s3 = clf.evaluate_stage3_scoping(complaint)
        assert s3["negated_defects"] == [], f"Unexpected negation for {complaint}: {s3}"
        assert s3["polarity"] < 0.0, f"Expected negative polarity for {complaint}: {s3}"
        rec = clf.process_post({"title": "", "content": complaint})
        assert rec.is_authentic_defect is True, f"Expected authentic defect for {complaint}: {rec}"


def test_defect_classifier_negated_clause_homograph_guards() -> None:
    """_detect_negated_defects_in_clause enforces 하자/밥솥/메기/iccu homograph guards."""
    clf = DefectClassifier()

    s3_haja = clf.evaluate_stage3_scoping("내 차 출고 하자니까 단차 전혀 없어요")
    assert "하자" not in s3_haja["negated_defects"]
    assert "단차" in s3_haja["negated_defects"]

    s3_rice = clf.evaluate_stage3_scoping("내 차 캠핑용 밥솥 없어요")
    assert "밥솥" not in s3_rice["negated_defects"]

    s3_catfish = clf.evaluate_stage3_scoping("내 차 메기탕 없어요")
    assert "메기" not in s3_catfish["negated_defects"]

    s3_iccu = clf.evaluate_stage3_scoping("내 차 wiccui 없어요")
    assert "ICCU" not in s3_iccu["negated_defects"]


def test_defect_classifier_stage3_truncation_syncs_on_clause_cap_and_token_budget() -> None:
    """evaluate_stage3_scoping sets truncated=True when hitting 1000-clause cap or 5000-token budget."""
    clf = DefectClassifier()

    # > 1000 concessive clauses within a single sentence (no RE_CLAUSE_SPLIT delimiters)
    single_sentence_many_concessives = " ".join(["단차 하지만"] * 1005) + " 완벽함"
    s3_clause_cap = clf.evaluate_stage3_scoping(single_sentence_many_concessives)
    assert s3_clause_cap["truncated"] is True

    # Single clause exceeding unique_token_budget (5000 tokens)
    single_huge_clause = " ".join(["단차"] * 5050)
    s3_budget = clf.evaluate_stage3_scoping(single_huge_clause)
    assert s3_budget["truncated"] is True
    assert len(s3_budget["evaluated_text"].split()) == 5000


# ---------------------------------------------------------------------------
# 4. Filters: SpamFilter
# ---------------------------------------------------------------------------


def test_spam_filter_contact_domain_boundaries() -> None:
    """CONTACT_SPAM_REGEXES must not false-match benign hosts ending in t.me or bit.ly."""
    sf = SpamFilter()

    for benign_text, benign_url in (
        ("내 차 아이오닉5 주행 중 경고등 떴어요 https://about.me/ev_owner", ""),
        ("내 차 아이오닉5 주행 중 경고등 떴어요 https://test.me/posts/123", ""),
        ("내 차 아이오닉5 주행 중 경고등 떴어요", "https://rabbit.ly/posts/123"),
    ):
        discarded, reason = sf.evaluate_stage1_noise(benign_text, benign_url)
        assert discarded is False, f"False positive on {benign_text} {benign_url}: {reason}"

    for spam_text in (
        "내 차 아이오닉5 문의 https://t.me/ev_promo",
        "내 차 아이오닉5 문의 bit.ly/ev_promo",
        "내 차 아이오닉5 문의 https://open.kakao.com/o/abc123",
    ):
        discarded, _ = sf.evaluate_stage1_noise(spam_text, "")
        assert discarded is True


def test_spam_filter_subsumed_financial_and_political_terms_and_vehicle_owner_juga() -> None:
    """Subsumed dictionary compounds count once, and 전기차주가/국산차주가/수입차주가/내연차주가 are safe."""
    sf = SpamFilter()

    # Single compound occurrence must not double-count subsumed substring
    for single_term_post in (
        "더불어민주당 전기차 보조금 정책 정리",
        "테슬라 실적발표 이후 리콜 영향 분석",
        "목표주가 상향 리포트 요약",
        "주가전망 관련 자료 정리",
        "평단가 계산 정리",
        "풀매수 후기 공유",
        "어닝쇼크 관련 기사 요약",
        "어닝서프라이즈 발표 정리",
    ):
        discarded, reason = sf.evaluate_stage1_noise(single_term_post, "")
        assert discarded is False, f"Subsumed term double-counted for {single_term_post!r}: {reason}"

    # Two distinct non-subsumed terms still discard
    assert sf.evaluate_stage1_noise("더불어민주당과 민주당 논쟁", "")[0] is True
    assert sf.evaluate_stage1_noise("현대차주가 실적발표 이후 매도세 나스닥 급락", "")[0] is True

    # Vehicle-category '차주가' homographs must not match '주가'
    pat_juga = _BOUNDED_FINANCIAL_REGEXES["주가"]
    for owner_noun in ("전기차주가", "국산차주가", "수입차주가", "내연차주가", "수소차주가", "하이브리드차주가"):
        assert pat_juga.search(owner_noun) is None, f"Unexpected '주가' match in {owner_noun}"
    assert pat_juga.search("현대차주가") is not None
    assert sf.evaluate_stage1_noise("전기차주가 실적 발표 후기", "")[0] is False
