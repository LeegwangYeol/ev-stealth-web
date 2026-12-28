#!/usr/bin/env python3
"""Regression tests for 2026-12-29 analytics script fixes."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys

import pytest

WEB_ROOT = Path(__file__).resolve().parent.parent
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from scripts import build_casebook
from scripts import generate_report


def test_build_casebook_handles_lone_surrogates_without_unicode_encode_error(tmp_path: Path) -> None:
    """build_casebook() must not crash on unpaired UTF-16 surrogates when logging byte size."""
    data_path = tmp_path / "complaints.json"
    slang_path = tmp_path / "slang.json"
    out_path = tmp_path / "CASEBOOK.md"

    # Write raw JSON with \ud800 escape so json.load() produces an unpaired surrogate in Python str.
    data_path.write_text(
        json.dumps(
            [
                {
                    "id": "C_SURR_1",
                    "category": "rain_driving",
                    "platform": "bobaedream",
                    "board_name": "electric",
                    "post_url": "https://example.com/1",
                    "post_title": "Surrogate test",
                    "target_vehicle": "BYD Atto 3",
                    "defect_topic": "빗길 미끄러짐",
                    "raw_quote": "\ud800배트맨타이어 미끄러움",
                    "slang_terms": ["배트맨타이어"],
                    "severity": "safety_critical",
                }
            ],
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )
    slang_path.write_text(
        json.dumps(
            {
                "배트맨타이어": {
                    "category": "rain_driving",
                    "meaning": "저가 타이어",
                    "context": "우천 주행",
                    "example": "\ud800배트맨타이어",
                }
            },
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        build_casebook.build_casebook(data_path, slang_path, out_path)

    stdout_text = buf.getvalue()
    assert out_path.exists()
    written_bytes = out_path.read_bytes()
    written_bytes.decode("utf-8")  # Must be valid UTF-8 on disk
    assert f"Total Bytes: {len(written_bytes):,} bytes" in stdout_text


def test_generate_report_main_handles_lone_surrogates_without_unicode_encode_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """generate_report.main() must not crash on unpaired UTF-16 surrogates when logging report byte size."""
    input_path = tmp_path / "complaints.json"
    slang_path = tmp_path / "slang.json"
    report_out = tmp_path / "STATISTICAL_REPORT.md"
    casebook_out = tmp_path / "CASEBOOK.md"

    input_path.write_text(
        json.dumps(
            [
                {
                    "id": "R_SURR_1",
                    "category": "rain_driving",
                    "platform": "bobaedream",
                    "board_name": "electric",
                    "post_url": "https://example.com/2",
                    "post_title": "ICCU 및 배트맨타이어 결함",
                    "target_vehicle": "BYD Atto 3",
                    "defect_topic": "우천 주행",
                    "raw_quote": "\ud800배트맨타이어 빗길 스핀",
                    "slang_terms": ["배트맨타이어"],
                    "severity": "safety_critical",
                    "collected_at": "2026-12-25T00:00:00Z",
                }
            ],
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )
    slang_path.write_text(
        json.dumps(
            {
                "배트맨타이어": {
                    "category": "rain_driving",
                    "meaning": "저가 타이어",
                    "context": "우천 주행",
                    "example": "배트맨타이어",
                }
            },
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate_report.py",
            "--input",
            str(input_path),
            "--slang",
            str(slang_path),
            "--output",
            str(report_out),
            "--casebook",
            str(casebook_out),
        ],
    )

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        generate_report.main()

    stdout_text = buf.getvalue()
    assert report_out.exists()
    assert casebook_out.exists()
    report_bytes = report_out.read_bytes()
    report_bytes.decode("utf-8")  # Must be valid UTF-8 on disk
    assert f"({len(report_bytes):,} bytes)" in stdout_text
