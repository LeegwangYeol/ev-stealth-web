"""Targeted regression tests for 2026-12-01 py-utils audit fixes."""

from __future__ import annotations

import http.client
import io
import json
from pathlib import Path
import time
from unittest.mock import MagicMock, patch
import urllib.error

import pytest

from utils.http_client import (
    CircuitBreaker,
    CircuitBreakerState,
    ResilientHTTPSConnection,
    SafeHttpClient,
)
from utils.json_writer import write_daily_reports


def test_https_tunnel_blocks_path_query_fragment_port_bypass() -> None:
    """ResilientHTTPSConnection must reject tunnel hosts with '/', '?', '#', '\\', '@', or whitespace."""
    for bad_host in (
        "example.com/evil",
        "example.com?foo=bar",
        "example.com#frag",
        "example.com\\path",
        "user@example.com",
        "example.com evil",
    ):
        conn = ResilientHTTPSConnection("proxy.example.com", 443, allow_private_ips=False)
        conn.set_tunnel(bad_host, 6379)
        with pytest.raises(OSError, match="SSRF blocked"):
            conn.connect()


def test_warm_up_session_handles_cookie_jar_without_len() -> None:
    """warm_up_session succeeds on HTTP 200 even if cookie_jar lacks __len__."""
    mock_resp = MagicMock()
    mock_resp.getcode.return_value = 200
    mock_resp.headers = {"Content-Type": "text/plain"}
    mock_resp.read.side_effect = [b"ok", b""]

    mock_opener = MagicMock()
    mock_opener.open.return_value = mock_resp

    client = SafeHttpClient(
        enable_jitter=False,
        enable_cache=False,
        opener=mock_opener,
        cookie_jar=object(),  # type: ignore[arg-type]
    )
    with patch("utils.http_client.socket.getaddrinfo", side_effect=OSError("offline")):
        assert client.warm_up_session("https://example.com/") is True


def test_half_open_probe_slot_released_on_unexpected_setup_exception() -> None:
    """An unexpected exception after acquire_request_slot must not wedge CircuitBreaker in HALF_OPEN."""
    cb = CircuitBreaker(failure_threshold=1, cooldown_seconds=0.02, half_open_max_probes=1)
    url = "https://example.com/probe"
    cb.record_failure(url, status_code=503)
    assert cb.get_state(url) == CircuitBreakerState.OPEN

    time.sleep(0.03)

    mock_resp = MagicMock()
    mock_resp.getcode.return_value = 200
    mock_resp.headers = {"Content-Type": "text/plain"}
    mock_resp.read.side_effect = [b"ok", b""]

    mock_opener = MagicMock()
    mock_opener.open.return_value = mock_resp

    client = SafeHttpClient(
        enable_jitter=False,
        enable_cache=False,
        circuit_breaker=cb,
        opener=mock_opener,
    )

    with patch("utils.http_client.socket.getaddrinfo", side_effect=OSError("offline")):
        with pytest.raises(AttributeError):
            # Passing a non-mapping headers object raises after HALF_OPEN slot reservation
            client.get(url, headers=["bad-headers"])  # type: ignore[arg-type]

        # Probe slot must not stay wedged in HALF_OPEN with probe_count=1; it must re-trip to OPEN
        assert cb.get_state(url) == CircuitBreakerState.OPEN

        time.sleep(0.03)
        status, text, _ = client.get(url)
        assert status == 200
        assert text == "ok"
        assert cb.get_state(url) == CircuitBreakerState.CLOSED


def test_incomplete_read_caps_partial_and_http_error_normalizes_bytes() -> None:
    """IncompleteRead partial bytes are bounded by max_response_size and HTTPError returns bytes."""
    resp_mock = MagicMock()
    resp_mock.getcode.return_value = 200
    resp_mock.headers = {"Content-Type": "text/plain"}
    resp_mock.read.side_effect = http.client.IncompleteRead(b"A" * 100, 200)

    opener_inc = MagicMock()
    opener_inc.open.return_value = resp_mock

    client = SafeHttpClient(
        max_retries=1,
        enable_jitter=False,
        enable_cache=False,
        max_response_size=25,
        opener=opener_inc,
    )
    with patch("utils.http_client.socket.getaddrinfo", side_effect=OSError("offline")):
        status, text, raw = client.get("https://example.com/partial")
    assert status == 200
    assert raw == b"A" * 25
    assert text == "A" * 25

    err = urllib.error.HTTPError("https://example.com/err", 404, "Not Found", {}, io.BytesIO(b""))
    err.read = lambda *args, **kwargs: None  # type: ignore[method-assign]
    opener_err = MagicMock()
    opener_err.open.side_effect = err
    client.opener = opener_err
    with patch("utils.http_client.socket.getaddrinfo", side_effect=OSError("offline")):
        err_status, err_text, err_raw = client.get("https://example.com/err")
    assert err_status == 404
    assert err_text == ""
    assert err_raw == b""
    assert isinstance(err_raw, bytes)


def test_write_daily_reports_non_finite_total_scraped_falls_back_to_report_count(tmp_path: Path) -> None:
    """write_daily_reports treats NaN/Inf/bool total_scraped consistently with format_daily_report_payload."""
    for idx, bad_total in enumerate((float("nan"), float("inf"), True)):
        out = tmp_path / f"daily_{idx}.json"
        write_daily_reports(
            complaints=[{"id": f"r-{idx}-1", "title": "Defect 1"}, {"id": f"r-{idx}-2", "title": "Defect 2"}],
            output_path=str(out),
            total_scraped=bad_total,  # type: ignore[arg-type]
            merge_existing=False,
        )
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["statistics"]["total_filtered_defects"] == 2
        assert data["statistics"]["total_scraped"] == 2
