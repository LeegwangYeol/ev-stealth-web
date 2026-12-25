"""Focused regression tests for builder scripts (swarm worker be-scripts-builders)."""

import contextlib
import io
import json
from pathlib import Path
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import build_casebook
from scripts import generate_report


def test_build_casebook_normalizes_category_key_for_intro_and_escapes_backticks() -> None:
    complaints = [
        {
            "id": "C_01",
            "category": "parking",
            "platform": "dc`inside",
            "board_name": "board",
            "post_url": "https://example.com/path\\",
            "post_title": "Test Title",
            "target_vehicle": "Tesla Model Y",
            "defect_topic": "Parking sensor",
            "raw_quote": "Parking sensor failed",
            "slang_terms": ["test"],
            "severity": "functional_failure",
        },
        {
            "id": "C_02",
            "category": "parking",
            "platform": "   ",
            "board_name": "board",
            "post_url": "https://example.com/2",
            "post_title": "Whitespace platform",
            "target_vehicle": "BYD Atto 3",
            "defect_topic": "Parking",
            "raw_quote": "Whitespace platform case",
            "slang_terms": [],
            "severity": "functional_failure",
        },
    ]

    section = build_casebook.build_case_studies_section(" Parking ", "3. Parking", complaints)
    assert "주차 환경에서 발생하는 문제들은" in section
    # Trailing backslash in display URL must be escaped so `]` is not escaped into `\]`
    assert "[https://example.com/path\\\\](https://example.com/path%5C)" in section

    slang_md = build_casebook.build_slang_dictionary_section(
        {
            "테스트은어": {
                "category": "cat`inject",
                "meaning": "m",
                "context": "c",
                "example": "e",
            }
        }
    )
    assert "`cat'inject`" in slang_md

    idx_md = build_casebook.build_source_index_section(complaints)
    assert "| `dc'inside` |" in idx_md
    assert "| `unknown` |" in idx_md
    assert "| `   ` |" not in idx_md


def test_build_casebook_load_json_file_rejects_none() -> None:
    with pytest.raises(ValueError, match="Invalid JSON file path"):
        build_casebook.load_json_file(None)  # type: ignore[arg-type]


def test_generate_report_handles_none_fields_and_null_byte_input_path(monkeypatch: pytest.MonkeyPatch) -> None:
    tok = generate_report.DomainTokenizer()
    sent = generate_report.SentimentEngine(tok)
    records = [
        {
            "platform": "bobaedream",
            "post_title": "ICCU 결함",
            "defect_topic": "충전",
            "raw_quote": "ICCU 폭탄 발생",
            "target_vehicle": "Hyundai Ioniq 5",
            "category": "charging",
            "collected_at": "2026-01-10T00:00:00Z",
        }
    ]
    ranker = generate_report.StatisticalRanker(records, tok, sent)
    agg = generate_report.CrossAggregator(tok, sent)

    # Simulate None metadata fields returned from upstream/mocked sources
    monkeypatch.setattr(
        ranker,
        "compute_top_keywords",
        lambda *a, **kw: [
            {
                "rank": 1,
                "keyword": "ICCU",
                "category": None,
                "raw_count": 2,
                "share_pct": 10.0,
                "tfidf": 3.5,
                "mean_dsi": 9.0,
                "representative_quote": "ICCU 폭탄",
            }
        ],
    )
    monkeypatch.setattr(
        agg,
        "analyze",
        lambda *a, **kw: {
            "platforms": {
                "bobaedream": {
                    "platform_name": None,
                    "total_cases": 1,
                    "volume_share_pct": 100.0,
                    "slang_density_per_1k": 0.0,
                    "sentiment_pct": {"POSITIVE": 0.0, "NEUTRAL": 0.0, "NEGATIVE": 100.0, "STRONGLY_NEGATIVE": 0.0},
                    "dominant_tone": "tone",
                }
            },
            "brands": {
                "Hyundai_Kia_Genesis": {
                    "brand_family": None,
                    "total_cases": 1,
                    "volume_share_pct": 100.0,
                    "mean_dsi": 9.0,
                    "critical_defect_ratio_pct": 100.0,
                    "sentiment_toxicity_index_pct": 0.0,
                    "dominant_failure_vector": "ICCU",
                }
            },
            "vehicles": {},
            "temporal": {},
            "contingency": {
                "platform_sentiment": {
                    "platforms": None,
                    "matrix": None,
                    "chi2_statistic": 0.0,
                    "degrees_of_freedom": 0,
                    "p_value": 1.0,
                    "interpretation": "none",
                }
            },
        },
    )

    md = generate_report.generate_statistical_report_content(records, ranker, agg)
    assert "| **1** | `ICCU` | General Defect |" in md
    assert "**Bobaedream (bobaedream)**" in md
    assert "| **Hyundai_Kia_Genesis** | 1건 |" in md

    buf = io.StringIO()
    monkeypatch.setattr(sys, "argv", ["generate_report.py", "--input", "bad\x00path.json"])
    with contextlib.redirect_stdout(buf):
        with pytest.raises(SystemExit) as exc:
            generate_report.main()
    assert exc.value.code == 1
    assert "[ERROR]" in buf.getvalue()

    def _raise_os_error(self: Path) -> bool:
        raise PermissionError("Access denied")

    buf2 = io.StringIO()
    monkeypatch.setattr(Path, "exists", _raise_os_error)
    monkeypatch.setattr(sys, "argv", ["generate_report.py", "--input", "restricted.json"])
    with contextlib.redirect_stdout(buf2):
        with pytest.raises(SystemExit) as exc2:
            generate_report.main()
    assert exc2.value.code == 1
    assert "[ERROR] Failed to parse input dataset" in buf2.getvalue()
