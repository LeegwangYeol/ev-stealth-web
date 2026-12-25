#!/usr/bin/env python3
"""Regression tests for 2026-12-26 be-runners audit fixes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

WEB_ROOT = Path(__file__).resolve().parent.parent
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import run_scraper


def test_run_scraper_isolated_output_ignores_external_web_dir_when_sync_web_false(tmp_path: Path) -> None:
    """When sync_web=False, an external web_dir or EV_SCRAPER_WEB_DIR must not leak into an isolated output_path."""
    ext_web = tmp_path / "external_web"
    ext_web.mkdir()
    ext_report = ext_web / "daily_reports.json"
    ext_report.write_text(
        json.dumps(
            {
                "generated_at": "2026-12-25T00:00:00+00:00",
                "reports": [
                    {
                        "id": "ext-1",
                        "source": "bobaedream",
                        "url": "https://www.bobaedream.co.kr/view?code=electric&No=1",
                        "title": "External mirror report",
                        "date": "2026-12-25",
                        "vehicle_model": "Ioniq 5",
                        "defect_category": "BATTERY_CHARGING",
                        "summary": "External mirror summary",
                        "verbatim_quote": "External mirror quote",
                        "slang_tags": [],
                        "sentiment_score": 0.8,
                        "severity": "HIGH",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    isolated_out = tmp_path / "isolated_out" / "daily_reports.json"
    with patch.dict(os.environ, {"EV_SCRAPER_WEB_DIR": str(ext_web)}):
        with run_scraper.ScraperPipeline(enable_cache=False, cache_fallback=False) as pipeline:
            pipeline.harvest = MagicMock(return_value=([], {"bobaedream": 0, "dcinside": 0}))
            summary = pipeline.run(
                output_path=str(isolated_out),
                sync_web=False,
                web_dir=str(ext_web),
                dry_run=False,
            )

    assert summary["written_paths"] == [os.path.abspath(str(isolated_out))]
    written_payload = json.loads(isolated_out.read_text(encoding="utf-8"))
    assert written_payload["reports"] == []


def test_run_scraper_isolated_output_ignores_env_web_dir_when_sync_web_false_and_web_dir_none(tmp_path: Path) -> None:
    """When sync_web=False and web_dir=None, EV_SCRAPER_WEB_DIR must not leak into an isolated output_path."""
    ext_web = tmp_path / "env_external_web"
    ext_web.mkdir()
    (ext_web / "daily_reports.json").write_text(
        json.dumps(
            {
                "generated_at": "2026-12-25T00:00:00+00:00",
                "reports": [
                    {
                        "id": "env-ext-1",
                        "source": "dcinside",
                        "url": "https://gall.dcinside.com/mgallery/board/view/?id=tesla&no=1",
                        "title": "Env external mirror report",
                        "date": "2026-12-25",
                        "vehicle_model": "Model Y",
                        "defect_category": "SOFTWARE_ELECTRONICS",
                        "summary": "Env external summary",
                        "verbatim_quote": "Env external quote",
                        "slang_tags": [],
                        "sentiment_score": 0.7,
                        "severity": "MEDIUM",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    isolated_out = tmp_path / "isolated_env_out" / "daily_reports.json"
    with patch.dict(os.environ, {"EV_SCRAPER_WEB_DIR": str(ext_web)}):
        with run_scraper.ScraperPipeline(enable_cache=False, cache_fallback=False) as pipeline:
            pipeline.harvest = MagicMock(return_value=([], {"bobaedream": 0, "dcinside": 0}))
            summary = pipeline.run(
                output_path=str(isolated_out),
                sync_web=False,
                web_dir=None,
                dry_run=False,
            )

    assert summary["written_paths"] == [os.path.abspath(str(isolated_out))]
    written_payload = json.loads(isolated_out.read_text(encoding="utf-8"))
    assert written_payload["reports"] == []
