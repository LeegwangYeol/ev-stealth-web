"""
Regression tests for fix-be-pipeline swarm fixes (2026-12-29).
Covers:
1. BobaedreamScraper.parse_post_detail Pass 2 unclosed-<dd> comment fallback not
   overshooting past closing </dd> / </dl> tokens inside closed comment spans.
2. SafeHttpClient.request handling lone UTF-16 surrogates in dict and str payloads
   without raising UnicodeEncodeError or tripping a half-open circuit breaker probe.
"""

from __future__ import annotations

import io
import os
import sys
from unittest.mock import MagicMock, patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from scrapers.bobaedream_scraper import BobaedreamScraper
from utils.http_client import CircuitBreakerState, SafeHttpClient


def test_bobaedream_closed_dd_before_unclosed_dd_preserves_all_comments() -> None:
    """Closing </dd> inside a closed comment must not skip the following unclosed <dd>."""
    html_doc = """
    <html><body>
      <strong class="title">아토3 주차 및 충전 후기</strong>
      <div class="bodyCont">충전과 주차 테스트 관련 본문 내용입니다.</div>
      <div id="cmt_list">
        <dl>
          <dt>작성자1</dt>
          <dd class="comment">첫번째 닫힌 댓글입니다.<dl><dd>중첩 태그</dd></dl></dd><dd class="comment">두번째 미닫힘 댓글입니다.
          <dt>작성자3</dt>
          <dd class="comment">세번째 미닫힘 댓글입니다.</dl>
      </div>
    </body></html>
    """
    scraper = BobaedreamScraper(client=MagicMock(spec=SafeHttpClient), cache_fallback=False)
    try:
        detail = scraper.parse_post_detail(html_doc, "https://www.bobaedream.co.kr/view?code=freeb&No=12345")
    finally:
        scraper.close()

    comments = detail.get("comments", [])
    assert len(comments) == 3
    assert "첫번째 닫힌 댓글입니다." in comments[0]
    assert "두번째 미닫힘 댓글입니다." in comments[1]
    assert "세번째 미닫힘 댓글입니다." in comments[2]


def test_safe_http_client_request_handles_lone_surrogates_in_dict_and_str_data() -> None:
    """SafeHttpClient.request must sanitize lone surrogates in dict/str data without UnicodeEncodeError."""
    recorded_payloads: list[bytes] = []

    class DummyResponse(io.BytesIO):
        def __init__(self, payload: bytes = b"ok") -> None:
            super().__init__(payload)
            self.headers = {"Content-Type": "text/plain; charset=utf-8"}

        def getcode(self) -> int:
            return 200

    class DummyOpener:
        def open(self, req, timeout: float = 15.0):
            recorded_payloads.append(req.data)
            return DummyResponse()

    client = SafeHttpClient(max_retries=1, enable_jitter=False, opener=DummyOpener())
    url = "https://example.com/submit"
    host_key = "example.com"
    breaker = client.circuit_breaker

    with patch("utils.http_client.is_safe_url", return_value=(True, "ok")):
        breaker._hosts[host_key] = {
            "state": CircuitBreakerState.HALF_OPEN,
            "failure_count": 3,
            "tripped_until": 0.0,
            "probe_count": 0,
        }

        status_dict, text_dict, _ = client.request(
            url,
            method="POST",
            data={"field\ud800": "value\udfff"},
        )
        assert status_dict == 200
        assert text_dict == "ok"
        assert breaker._hosts[host_key]["state"] == CircuitBreakerState.CLOSED

        breaker._hosts[host_key] = {
            "state": CircuitBreakerState.HALF_OPEN,
            "failure_count": 3,
            "tripped_until": 0.0,
            "probe_count": 0,
        }
        status_str, text_str, _ = client.request(
            url,
            method="POST",
            data="hello\ud800world\udfff",
        )
        assert status_str == 200
        assert text_str == "ok"
        assert breaker._hosts[host_key]["state"] == CircuitBreakerState.CLOSED

    assert len(recorded_payloads) == 2
    assert isinstance(recorded_payloads[0], bytes)
    assert recorded_payloads[0].decode("utf-8") == "field%3F=value%3F"
    assert recorded_payloads[1] == b"hello?world?"
