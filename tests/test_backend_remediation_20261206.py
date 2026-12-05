#!/usr/bin/env python3
"""Targeted regression tests for 2026-12-06 backend remediation fixes."""

from __future__ import annotations

import errno
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch
import urllib.request

from filters.defect_classifier import DefectClassifier, RE_TOKENS
from scrapers.common_utils import ComplaintRecord, SafeRedirectHandler as CommonSafeRedirectHandler
from scripts.cross_aggregator import CrossAggregator
from scripts.mine_community_data import CommunityDataMiningOrchestrator
from utils.http_client import SafeHttpClient, _RE_HTML_COMMENT, clean_html_text
from utils.json_writer import read_daily_reports, write_daily_reports


class TestJsonWriterSymlinkGuards20261206(unittest.TestCase):
    """Verify write_daily_reports and read_daily_reports refuse leaf symlinks without resolving them."""

    def test_write_daily_reports_rejects_leaf_symlink_with_eloop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            real_target = base / "victim.json"
            real_target.write_text('{"keep": true}', encoding="utf-8")
            link_path = base / "daily_reports.json"
            os.symlink(real_target, link_path)

            with self.assertRaises(OSError) as ctx:
                write_daily_reports([], output_path=str(link_path), merge_existing=False)
            self.assertEqual(ctx.exception.errno, errno.ELOOP)
            self.assertEqual(real_target.read_text(encoding="utf-8"), '{"keep": true}')

            dangling_link = base / "dangling_reports.json"
            os.symlink(base / "nonexistent.json", dangling_link)
            with self.assertRaises(OSError) as ctx_dangling:
                write_daily_reports([], output_path=str(dangling_link), merge_existing=False)
            self.assertEqual(ctx_dangling.exception.errno, errno.ELOOP)

    def test_write_daily_reports_allows_symlinked_parent_directory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            real_dir = base / "real_dir"
            real_dir.mkdir()
            link_dir = base / "link_dir"
            os.symlink(real_dir, link_dir)

            target_file = link_dir / "daily_reports.json"
            write_daily_reports([], output_path=str(target_file), merge_existing=False)
            self.assertTrue((real_dir / "daily_reports.json").exists())
            data = read_daily_reports(str(target_file))
            self.assertEqual(data["reports"], [])

    def test_read_daily_reports_refuses_symlink_and_uses_o_nofollow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            corrupt_target = base / "victim_corrupt.json"
            corrupt_target.write_text("{not valid json", encoding="utf-8")
            link_path = base / "link_daily.json"
            os.symlink(corrupt_target, link_path)

            res = read_daily_reports(str(link_path), quarantine_corrupted=True)
            self.assertEqual(res, {"reports": [], "statistics": {}})
            # Target file must neither be read nor quarantined through the symlink
            self.assertTrue(corrupt_target.exists())

            regular_file = base / "regular.json"
            regular_file.write_text('{"reports": [], "statistics": {"total_scraped": 3}}', encoding="utf-8")
            o_nofollow = getattr(os, "O_NOFOLLOW", 0)
            orig_open = os.open
            seen_flags = []

            def spy_open(path_arg, flags, *args, **kwargs):
                if Path(path_arg).name == "regular.json":
                    seen_flags.append(flags)
                return orig_open(path_arg, flags, *args, **kwargs)

            with patch("os.open", side_effect=spy_open):
                loaded = read_daily_reports(str(regular_file))
            self.assertEqual(loaded["statistics"]["total_scraped"], 3)
            self.assertTrue(seen_flags)
            if o_nofollow:
                self.assertTrue(all(f & o_nofollow for f in seen_flags))


class TestCrossAggregatorTemporalMeanDsi20261206(unittest.TestCase):
    """Verify aggregate_by_temporal_trend does not double-append dsi_values."""

    def test_temporal_trend_mean_dsi_not_halved(self) -> None:
        agg = CrossAggregator()
        records = [
            {
                "platform": "bobaedream",
                "target_vehicle": "BYD Atto 3",
                "category": "charging",
                "sentiment_tier": "NEGATIVE",
                "dsi_score": 8.0,
                "collected_at": "2024-06-01T00:00:00Z",
                "raw_quote": "충전 튕김 발생",
            },
            {
                "platform": "dcinside",
                "target_vehicle": "BYD Atto 3",
                "category": "charging",
                "sentiment_tier": "STRONGLY_NEGATIVE",
                "dsi_score": 6.0,
                "collected_at": "2024-09-15T00:00:00Z",
                "raw_quote": "완속 충전 불가",
            },
            {
                "platform": "blind",
                "target_vehicle": "BYD Seal",
                "category": "parking",
                "sentiment_tier": "NEGATIVE",
                "dsi_score": 7.5,
                "collected_at": "2025-02-10T00:00:00Z",
                "raw_quote": "주차 센서 오류",
            },
        ]
        temporal = agg.aggregate_by_temporal_trend(records)
        self.assertEqual(temporal["2024"]["total_cases"], 2)
        self.assertEqual(temporal["2024"]["mean_dsi"], 7.0)
        self.assertEqual(temporal["2025"]["total_cases"], 1)
        self.assertEqual(temporal["2025"]["mean_dsi"], 7.5)


class TestHttpClientHtmlAndTruncation20261206(unittest.TestCase):
    """Verify HTML5 short/unclosed comment cleaning and max_response_size truncation caching guard."""

    def test_clean_html_text_handles_html5_short_and_unclosed_comments(self) -> None:
        self.assertIsNotNone(_RE_HTML_COMMENT.match("<!-->"))
        self.assertIsNotNone(_RE_HTML_COMMENT.match("<!--->"))

        html_short = "<!--><p>첫번째 본문</p><!---><span>두번째</span><!-- ignored -->"
        self.assertEqual(clean_html_text(html_short), "첫번째 본문\n두번째")

        html_short_before_later_close = "<!--><div>보존됨</div><!-- real comment -->"
        self.assertEqual(clean_html_text(html_short_before_later_close), "보존됨")

        html_unclosed_trailing = "<p>정상 본문</p><!-- 미닫힌 주석 leaked secret"
        self.assertEqual(clean_html_text(html_unclosed_trailing), "정상 본문")
        self.assertEqual(clean_html_text("<!-- only unclosed"), "")

        t0 = time.monotonic()
        res = clean_html_text("<!--" * 20000 + "<!-->")
        self.assertLess(time.monotonic() - t0, 0.5)
        self.assertEqual(res, "")

    def test_request_max_response_size_truncation_marks_incomplete_and_skips_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            body_over = b"A" * 150
            stream_over = io.BytesIO(body_over)
            resp_over = MagicMock()
            resp_over.getcode.return_value = 200
            resp_over.headers = {"Content-Type": "text/plain; charset=utf-8"}
            resp_over.read.side_effect = stream_over.read

            opener_over = MagicMock()
            opener_over.open.return_value = resp_over

            client = SafeHttpClient(
                max_retries=1,
                enable_jitter=False,
                enable_cache=True,
                cache_dir=td,
                max_response_size=100,
                opener=opener_over,
            )
            status, text, raw = client.request("https://example.com/oversized")
            self.assertEqual(status, 200)
            self.assertEqual(len(raw), 100)
            self.assertEqual(text, "A" * 100)
            self.assertTrue(client.last_response_truncated)
            self.assertIsNone(client.get_cached_response("https://example.com/oversized"))

            # Exact max_response_size response is NOT truncated and IS cached
            body_exact = b"B" * 100
            stream_exact = io.BytesIO(body_exact)
            resp_exact = MagicMock()
            resp_exact.getcode.return_value = 200
            resp_exact.headers = {"Content-Type": "text/plain; charset=utf-8"}
            resp_exact.read.side_effect = stream_exact.read
            opener_over.open.return_value = resp_exact

            status2, text2, raw2 = client.request("https://example.com/exact")
            self.assertEqual(status2, 200)
            self.assertEqual(len(raw2), 100)
            self.assertFalse(client.last_response_truncated)
            self.assertIsNotNone(client.get_cached_response("https://example.com/exact"))


class TestMineCommunityDataOrchestrator20261206(unittest.TestCase):
    """Verify DC Inside args, Blind fetch_topic_posts, Cafe keywords, and dry_run=False merge/persist."""

    def test_run_mining_pipeline_fixes_dc_blind_cafe_and_persists_merged_records(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_path = Path(td) / "compiled_complaints.json"
            orch = CommunityDataMiningOrchestrator(min_delay=0.0, max_delay=0.0, output_path=str(out_path))

            dc_rec = ComplaintRecord(
                id="DC_CHAR_90001",
                platform="dcinside",
                board_name="디시인사이드 전기차 마이너 갤러리",
                post_url="https://gall.dcinside.com/mgallery/board/view/?id=electriccar&no=777",
                post_title="BYD 아토3 충전 튕김",
                target_vehicle="BYD Atto 3",
                category="charging",
                defect_topic="완속 충전 튕김",
                raw_quote="완속 충전기 꽂으면 계속 튕기고 충전이 안 됩니다.",
                slang_terms=["충전 튕김"],
                severity="functional_failure",
            )
            dc_comment_rec = ComplaintRecord(
                id="DC_CHAR_90002",
                platform="dcinside",
                board_name="디시인사이드 전기차 마이너 갤러리",
                post_url="https://gall.dcinside.com/mgallery/board/view/?id=electriccar&no=777",
                post_title="[댓글] BYD 아토3 충전 튕김",
                target_vehicle="BYD Atto 3",
                category="charging",
                defect_topic="완속 충전 튕김",
                raw_quote="저도 동일 증상으로 서비스센터 입고했습니다.",
                slang_terms=[],
                severity="functional_failure",
            )
            blind_rec = ComplaintRecord(
                id="BLIND_PARK_90003",
                platform="blind",
                board_name="블라인드 자동차",
                post_url="https://www.teamblind.com/kr/post/atto3-parking-123",
                post_title="아토3 주차 어라운드뷰 왜곡",
                target_vehicle="BYD Atto 3",
                category="parking",
                defect_topic="어라운드뷰 왜곡",
                raw_quote="지하주차장 기둥이 어라운드뷰 화면에서 심하게 휘어집니다.",
                slang_terms=["어라운드뷰 왜곡"],
                severity="functional_failure",
            )
            base_record = {
                "id": "BASE_001",
                "platform": "bobaedream",
                "post_url": "https://www.bobaedream.co.kr/view?code=national&No=1",
                "raw_quote": "기존 컴파일 레코드입니다.",
            }

            orch.dc_scraper.search_gallery = MagicMock(
                side_effect=lambda gid, kw, max_pages=1: (
                    [{"post_id": "777", "gallery_id": gid, "title": "BYD 아토3 충전 튕김"}]
                    if gid == "electriccar" and kw == "아토3"
                    else []
                )
            )
            orch.dc_scraper.fetch_post_detail = MagicMock(
                return_value={"url": dc_rec.post_url, "title": dc_rec.post_title, "body": dc_rec.raw_quote}
            )
            orch.dc_scraper.extract_complaint_records = MagicMock(return_value=[dc_rec, dc_comment_rec])

            orch.blind_scraper.fetch_topic_posts = MagicMock(
                return_value=[
                    {"url": blind_rec.post_url, "title": "아토3 주차 어라운드뷰 왜곡", "company": "현대차"},
                    {"url": "https://www.teamblind.com/kr/post/unrelated-999", "title": "무관한 글", "company": "삼성"},
                ]
            )
            orch.blind_scraper.fetch_post_detail = MagicMock(
                return_value={"url": blind_rec.post_url, "title": blind_rec.post_title, "body": blind_rec.raw_quote}
            )
            orch.blind_scraper.extract_complaint_records = MagicMock(return_value=[blind_rec])

            orch.cafe_miner.mine_pomppu = MagicMock(
                side_effect=lambda keyword, max_pages=1: (
                    [
                        {
                            "platform": "pomppu",
                            "board_name": "뽐뿌 자동차포럼",
                            "post_no": "555",
                            "url": "https://www.ppomppu.co.kr/zboard/view.php?id=car&no=555",
                            "title": "T4K 충전 오류 때문에 충전이 자꾸 끊겨요",
                        }
                    ]
                    if keyword == "T4K"
                    else []
                )
            )
            orch.cafe_miner.mine_clien = MagicMock(return_value=[])

            with patch("scripts.mine_community_data.compile_database", return_value=[base_record]):
                result = orch.run_mining_pipeline(
                    platforms=["dcinside", "blind", "cafe_portal"],
                    keywords=["아토3", "T4K"],
                    limit_per_target=3,
                    dry_run=False,
                )

            orch.dc_scraper.fetch_post_detail.assert_called_once_with("electriccar", "777")
            orch.blind_scraper.fetch_topic_posts.assert_called_once_with(topic_name="자동차", max_pages=1)
            orch.blind_scraper.fetch_post_detail.assert_called_once_with(blind_rec.post_url)
            pomppu_keywords = [call.kwargs["keyword"] for call in orch.cafe_miner.mine_pomppu.call_args_list]
            clien_keywords = [call.kwargs["keyword"] for call in orch.cafe_miner.mine_clien.call_args_list]
            self.assertEqual(pomppu_keywords, ["아토3", "T4K"])
            self.assertEqual(clien_keywords, ["아토3", "T4K"])

            persisted = json.loads(out_path.read_text(encoding="utf-8"))
            persisted_ids = {r["id"] for r in persisted}
            self.assertIn("BASE_001", persisted_ids)
            self.assertIn("DC_CHAR_90001", persisted_ids)
            self.assertIn("DC_CHAR_90002", persisted_ids)
            self.assertIn("BLIND_PARK_90003", persisted_ids)
            self.assertTrue(any(r.get("platform") == "pomppu" for r in persisted))
            self.assertEqual(len(result), len(persisted))


class TestCommonUtilsRedirectHeaderStrip20261206(unittest.TestCase):
    """Verify SafeRedirectHandler strips Proxy-Authorization and case variants on cross-origin redirects."""

    def test_cross_origin_redirect_strips_proxy_authorization_case_insensitively(self) -> None:
        handler = CommonSafeRedirectHandler(allow_private_ips=False)
        req = urllib.request.Request(
            "https://origin-a.example.com/start",
            headers={
                "Authorization": "Bearer tok",
                "Proxy-Authorization": "Basic proxysecret",
                "Cookie": "sid=abc",
                "X-Keep": "ok",
            },
        )
        # Also test non-Title-cased key injected into unredirected_hdrs / headers
        with patch("scrapers.common_utils.is_safe_url", return_value=(True, "Safe")):
            new_req = handler.redirect_request(
                req, io.BytesIO(b""), 302, "Found", {}, "https://origin-b.example.com/next"
            )
            self.assertIsNotNone(new_req)
            all_keys = {k.lower() for k in list(new_req.headers.keys()) + list(new_req.unredirected_hdrs.keys())}
            self.assertNotIn("authorization", all_keys)
            self.assertNotIn("proxy-authorization", all_keys)
            self.assertNotIn("cookie", all_keys)
            self.assertIn("x-keep", all_keys)

            # Verify non-Title-cased headers in headers dict are also removed
            req2 = urllib.request.Request("https://origin-a.example.com/start")
            req2.headers["proxy-authorization"] = "Basic lower"
            req2.headers["aUtHoRiZaTiOn"] = "Bearer mixed"
            req2.unredirected_hdrs["cOoKiE"] = "sid=xyz"
            new_req2 = handler.redirect_request(
                req2, io.BytesIO(b""), 302, "Found", {}, "http://origin-a.example.com/downgrade"
            )
            self.assertIsNotNone(new_req2)
            all_keys2 = {k.lower() for k in list(new_req2.headers.keys()) + list(new_req2.unredirected_hdrs.keys())}
            self.assertNotIn("proxy-authorization", all_keys2)
            self.assertNotIn("authorization", all_keys2)
            self.assertNotIn("cookie", all_keys2)


class TestDefectClassifierAccuracyFixes20261206(unittest.TestCase):
    """Verify DefectClassifier confidence, RE_TOKENS 'a/s', and uninflected root negation guards."""

    def setUp(self) -> None:
        self.clf = DefectClassifier()

    def test_calculate_confidence_zero_matched_negations_has_zero_penalty(self) -> None:
        text = "제 차 단차가 너무 심해서 스트레스 받습니다."
        conf_no_neg = self.clf.calculate_confidence(
            text, "BUILD_QUALITY", polarity=-0.7, negated_defects=[]
        )
        conf_unmatched_neg = self.clf.calculate_confidence(
            text, "BUILD_QUALITY", polarity=-0.7, negated_defects=["누수"]
        )
        self.assertEqual(conf_unmatched_neg, conf_no_neg)

    def test_re_tokens_preserves_as_slash_and_prevents_false_negation(self) -> None:
        tokens = RE_TOKENS.findall("제 차 단차 때문에 a/s 안 됨")
        self.assertIn("a/s", tokens)

        neg_res = self.clf._detect_negated_defects(
            RE_TOKENS.findall("제 차 단차 심각한데 a/s 안 되네요"),
            text_str="제 차 단차 심각한데 a/s 안 되네요",
        )
        self.assertNotIn("단차", neg_res)

        neg_ji_res = self.clf._detect_negated_defects(
            RE_TOKENS.findall("제 차 단차 때문에 a/s 되지 않네요"),
            text_str="제 차 단차 때문에 a/s 되지 않네요",
        )
        self.assertNotIn("단차", neg_ji_res)

    def test_uninflected_affirmative_roots_guarded_against_trailing_an_mot(self) -> None:
        for phrase, term in (
            ("제 차 단차 발생 안 함", "단차"),
            ("제 차 단차발생 안 함", "단차"),
            ("제 차 화재 폭발 안 함", "화재"),
            ("제 차 소음 시작 안 했음", "소음"),
        ):
            toks = RE_TOKENS.findall(phrase)
            negated, affirmed = self.clf._detect_negated_defects_in_clause(toks, text_str=phrase)
            self.assertIn(term, negated, msg=f"Expected {term} negated for: {phrase}")
            self.assertNotIn(term, affirmed, msg=f"Expected {term} not affirmed for: {phrase}")

        # Trailing '못' also prevents false affirmation on uninflected root
        mot_phrase = "제 차 화재 폭발 못 함"
        _, mot_affirmed = self.clf._detect_negated_defects_in_clause(
            RE_TOKENS.findall(mot_phrase), text_str=mot_phrase
        )
        self.assertNotIn("화재", mot_affirmed)

        # Genuine occurrence followed by unrelated '안심' remains affirmed
        ok_phrase = "제 차 단차 발생했다 안심했는데 또 남"
        neg_ok, aff_ok = self.clf._detect_negated_defects_in_clause(
            RE_TOKENS.findall(ok_phrase), text_str=ok_phrase
        )
        self.assertIn("단차", aff_ok)
        self.assertNotIn("단차", neg_ok)


if __name__ == "__main__":
    unittest.main()
