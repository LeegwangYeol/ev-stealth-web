"""Focused regression tests for TRACKER_SCRIPTS remediation (2026-12-08)."""

from __future__ import annotations

import errno
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import sentiment_engine, sync_defect_reports
from tracker.atomic_writer import get_lock_path


def _sample_payload(report_id: str, title: str = "테스트 결함") -> dict:
    return sync_defect_reports.build_canonical_payload(
        [
            {
                "id": report_id,
                "source": "bobaedream",
                "vehicle_model": "아이오닉5",
                "date": "2026-12-08",
                "title": title,
                "url": f"https://example.com/post/{report_id}",
                "quote": "주행 중 증상 발생",
            }
        ]
    )


def test_sync_defect_reports_acquires_sorted_per_target_locks(tmp_path: Path) -> None:
    """sync_defect_reports acquires .sync_defect_reports.lock plus sorted per-target FileLocks."""
    root_dir = tmp_path / "root_a"
    web_dir = tmp_path / "shared_web"
    root_dir.mkdir()
    web_dir.mkdir()

    root_file = root_dir / "daily_reports.json"
    web_file = web_dir / "daily_reports.json"
    root_file.write_text(json.dumps(_sample_payload("r1")), encoding="utf-8")

    acquired_paths: list[str] = []

    class RecordingLock:
        def __init__(self, lock_path, *args, **kwargs):
            self.lock_path = str(lock_path)
            self.acquired = True

        def __enter__(self):
            acquired_paths.append(self.lock_path)
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return False

    with patch.object(sync_defect_reports, "FileLock", RecordingLock):
        written = sync_defect_reports.sync_defect_reports(root_dir=root_dir, web_dir=web_dir)

    assert str(web_file) in written
    expected_sync_lock = str(root_dir / sync_defect_reports.LOCK_FILE_NAME)
    expected_target_locks = sorted({str(get_lock_path(root_file)), str(get_lock_path(web_file))})

    assert acquired_paths[0] == expected_sync_lock
    assert acquired_paths[1:] == expected_target_locks


def test_sync_defect_reports_aborts_when_target_lock_times_out(tmp_path: Path) -> None:
    """Timeout on any per-target FileLock aborts before reading or writing mirrors."""
    root_dir = tmp_path / "root_b"
    web_dir = tmp_path / "web_b"
    root_dir.mkdir()
    web_dir.mkdir()

    root_file = root_dir / "daily_reports.json"
    web_file = web_dir / "daily_reports.json"
    root_file.write_text(json.dumps(_sample_payload("r2")), encoding="utf-8")
    target_lock_to_fail = str(get_lock_path(web_file))

    class PartialFailLock:
        def __init__(self, lock_path, *args, **kwargs):
            self.lock_path = str(lock_path)
            self.acquired = self.lock_path != target_lock_to_fail

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return False

    with patch.object(sync_defect_reports, "FileLock", PartialFailLock):
        with pytest.raises(TimeoutError):
            sync_defect_reports.sync_defect_reports(root_dir=root_dir, web_dir=web_dir)

    assert not web_file.exists()


def test_sync_defect_reports_skips_and_rejects_symlinks(tmp_path: Path) -> None:
    """Symlink mirrors are rejected in load_reports_from_file and skipped across validation, sync, and check-only."""
    external_secret = tmp_path / "external_valid.json"
    external_secret.write_text(json.dumps(_sample_payload("ext1", "외부 유출 데이터")), encoding="utf-8")

    external_invalid = tmp_path / "external_invalid.txt"
    external_invalid.write_text("NOT_JSON", encoding="utf-8")

    root_dir = tmp_path / "root"
    web_dir = tmp_path / "web"
    pub_dir = tmp_path / "pub"
    root_dir.mkdir()
    web_dir.mkdir()
    pub_dir.mkdir()

    root_file = root_dir / "daily_reports.json"
    web_file = web_dir / "daily_reports.json"
    root_file.write_text(json.dumps(_sample_payload("valid1")), encoding="utf-8")

    # Symlink at web_file pointing to external valid file must NOT be ingested or replaced
    os.symlink(external_secret, web_file)

    assert sync_defect_reports._validate_and_load_reports_file(web_file) is None
    with pytest.raises(OSError) as exc_info:
        sync_defect_reports.load_reports_from_file(web_file)
    assert exc_info.value.errno == errno.ELOOP

    written = sync_defect_reports.sync_defect_reports(root_dir=root_dir, web_dir=web_dir)
    assert os.path.islink(web_file)
    assert str(web_file) not in written
    assert "ext1" not in root_file.read_text(encoding="utf-8")

    # --check-only skips symlinked web_file when root_file is valid
    rc = sync_defect_reports.main(["--root-dir", str(root_dir), "--web-dir", str(web_dir), "--check-only"])
    assert rc == 0

    # Symlink candidate with invalid target must NOT be quarantined or replaced
    dangling_root = pub_dir / "daily_reports.json"
    os.symlink(external_invalid, dangling_root)
    assert sync_defect_reports._validate_and_load_reports_file(dangling_root) is None
    rc_all_symlinks = sync_defect_reports.main(
        ["--root-dir", str(pub_dir), "--web-dir", str(web_dir), "--check-only"]
    )
    assert rc_all_symlinks == 1
    assert os.path.islink(dangling_root)
    assert external_invalid.exists()


def test_sentiment_engine_iccu_does_not_trigger_ccu_functional_dsi() -> None:
    """ICCU tokens must not falsely match the 'CCU' keyword in _DSI_FUNCTIONAL_RULES."""
    eng = sentiment_engine.SentimentEngine()

    res_iccu = eng.classify("아이오닉5 고속도로에서 ICCU 터짐")
    assert res_iccu.dsi_breakdown["safety"] == 9.6
    assert res_iccu.dsi_breakdown["functional"] == 0.0
    assert res_iccu.dsi_score == pytest.approx(3.36, abs=1e-6)
    assert not any("PLC" in c for c in res_iccu.detected_complaints)

    res_paren = eng.classify("통합충전제어장치 (ICCU)")
    assert res_paren.dsi_breakdown["functional"] == 0.0

    # Standalone CCU / CCU 사망 still triggers functional DSI
    res_ccu = eng.classify("CCU 사망 증상")
    assert res_ccu.dsi_breakdown["functional"] == 8.5
    assert any("PLC" in c for c in res_ccu.detected_complaints)


def test_sentiment_engine_negated_intensifier_and_double_negator_pairs() -> None:
    """Negator+intensifier and intensifier+negator pairs preserve negation & multiplier for next predicate."""
    eng = sentiment_engine.SentimentEngine()

    for phrase in ("안 진짜 최고", "전혀 완전 만족", "절대 안 만족"):
        res = eng.classify(phrase)
        assert res.negation_flag is True, f"Expected negation_flag=True for {phrase!r}"
        assert res.polarity_score < -0.5, f"Expected strongly negative score for {phrase!r}, got {res.polarity_score}"
        assert res.tier_label in ("NEGATIVE", "STRONGLY_NEGATIVE"), f"Unexpected tier for {phrase!r}: {res.tier_label}"

    # Unrelated unknown predicate must not leak negation to subsequent positive word
    res_unrelated = eng.classify("안 걸린다 만족")
    assert res_unrelated.polarity_score > 0.3

    # Post-negator inside unified negated_predicate inverts preceding scored token
    res_post = eng.classify("만족 전혀 아님")
    assert res_post.negation_flag is True
    assert res_post.polarity_score < -0.3
