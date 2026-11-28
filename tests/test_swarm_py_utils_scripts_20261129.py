"""Targeted regression tests for 2026-11-29 utils/*.py and scripts/*.py audit fixes."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import time
from unittest.mock import patch

from scripts import sync_defect_reports as sdr
from scripts import validate_data
from utils.http_client import SafeHttpClient, _create_safe_connection, is_safe_url


def test_is_safe_url_enforces_ports_and_netloc_whitespace_with_allow_private_ips() -> None:
    """is_safe_url rejects invalid ports, disallowed ports, and netloc whitespace even when allow_private_ips=True."""
    safe_invalid_port, reason_invalid = is_safe_url("http://127.0.0.1:99999/api", allow_private_ips=True)
    assert not safe_invalid_port
    assert "Invalid port" in reason_invalid

    safe_ok, _ = is_safe_url("http://127.0.0.1:8080/api", allow_private_ips=True, allowed_ports={8080})
    assert safe_ok

    safe_disallowed, reason_disallowed = is_safe_url(
        "http://127.0.0.1:6379/api", allow_private_ips=True, allowed_ports={8080}
    )
    assert not safe_disallowed
    assert "Disallowed port 6379" in reason_disallowed

    safe_implicit_disallowed, reason_imp = is_safe_url(
        "http://127.0.0.1/api", allow_private_ips=True, allowed_ports={8080}
    )
    assert not safe_implicit_disallowed
    assert "Disallowed port 80" in reason_imp

    safe_ws, reason_ws = is_safe_url("http://example.com\u00a0:80/api")
    assert not safe_ws
    assert "Whitespace" in reason_ws


def test_scoped_ipv6_sockaddr_rejected_in_is_safe_url_and_create_connection() -> None:
    """Scoped IPv6 sockaddr (nonzero scope_id in tuple[3]) is blocked even if sockaddr[0] omits %zone."""
    scoped_addrinfo = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:4860:4860::8888", 443, 0, 2))]
    with patch("utils.http_client.socket.getaddrinfo", return_value=scoped_addrinfo):
        safe, reason = is_safe_url("https://example.com/test")
        assert not safe
        assert "scoped IPv6" in reason

        try:
            _create_safe_connection(("example.com", 443), timeout=1.0, allow_private_ips=False)
            raise AssertionError("Expected OSError for scoped IPv6 address")
        except OSError as exc:
            assert "scoped IPv6" in str(exc)


def test_http_client_sleep_with_jitter_clock_skew_and_non_finite_delays() -> None:
    """_sleep_with_jitter bounds sleep under backward clock skew and non-finite/negative mutated delays."""
    client = SafeHttpClient(min_delay=0.1, max_delay=0.2, enable_cache=False)
    client.last_request_time = time.time() + 1000.0
    with patch("utils.http_client.time.sleep") as mock_sleep:
        client._sleep_with_jitter()
        mock_sleep.assert_called_once()
        slept = mock_sleep.call_args[0][0]
        assert 0.1 <= slept <= 0.2

    client.min_delay = float("nan")
    client.max_delay = float("inf")
    with patch("utils.http_client.time.sleep") as mock_sleep:
        client._sleep_with_jitter()
        mock_sleep.assert_not_called()
    client.close()


def test_validate_daily_reports_accepts_info_severity_from_sync_payload(tmp_path: Path) -> None:
    """validate_daily_reports accepts INFO severity produced by sync_defect_reports.normalize_report_item."""
    payload = sdr.build_canonical_payload(
        [
            {
                "id": "rep-info-1",
                "source": "bobaedream",
                "url": "https://www.bobaedream.co.kr/view?code=national&No=1",
                "title": "Minor OTA release note",
                "date": "2026-11-29",
                "vehicle_model": "EV6",
                "defect_category": "SOFTWARE_ELECTRONICS",
                "summary": "Minor OTA note",
                "verbatim_quote": "OTA note",
                "sentiment_score": 0.2,
                "severity": "INFO",
            }
        ]
    )
    report_file = tmp_path / "daily_reports.json"
    report_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    ok, errors, _ = validate_data.validate_daily_reports(report_file)
    assert ok, f"Expected INFO severity report to validate cleanly, got errors: {errors}"
