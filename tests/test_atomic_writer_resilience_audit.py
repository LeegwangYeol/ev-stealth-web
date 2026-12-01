"""Resilience and Durability Audit Test Suite for atomic_writer and json_writer.

Verifies:
1. Atomic write durability with leak-proof directory fsync.
2. Cross-process advisory FileLock inode-matching and leak-free fd lifecycle.
3. Automated stale temporary file cleanup and failure unlinking.
4. Existing POSIX file mode preservation and explicit mode override.
5. Unified lock file synchronization between atomic_writer and json_writer.
"""

from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import stat
import tempfile
import time
import unittest
from unittest import mock

from tracker.atomic_writer import (
    FileLock,
    _json_default,
    atomic_write_json,
    atomic_write_json_multiple,
    atomic_write_text,
    cleanup_stale_lock_files,
    cleanup_stale_temp_files,
    get_lock_path,
    quarantine_corrupted_file,
    sanitize_nan_inf,
)
from utils.json_writer import (
    read_daily_reports,
    write_daily_reports,
)


class TestAtomicWriterDurabilityAndResilience(unittest.TestCase):
    """Rigorous tests covering atomic write durability, file locking, temp file cleanup, and permission preservation."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.test_dir = Path(self.tmp_dir.name)

    def tearDown(self) -> None:
        try:
            self.tmp_dir.cleanup()
        except OSError:
            pass

    def test_01_permission_preservation_existing_file_mode(self) -> None:
        """atomic_write_json must preserve pre-existing file mode (e.g. 0o600, 0o640) on update."""
        # Test preserving 0o600 (owner-only private file)
        target_600 = self.test_dir / "private_payload.json"
        target_600.write_text(json.dumps({"secret": 123}), encoding="utf-8")
        os.chmod(target_600, 0o600)
        self.assertEqual(target_600.stat().st_mode & 0o777, 0o600)

        written_600 = atomic_write_json({"secret": 456, "updated": True}, target_600)
        self.assertEqual(written_600.stat().st_mode & 0o777, 0o600, "0o600 permissions must be preserved")

        with open(written_600, "r", encoding="utf-8") as f:
            data_600 = json.load(f)
        self.assertEqual(data_600["secret"], 456)

        # Test preserving 0o640 (owner read/write, group read)
        target_640 = self.test_dir / "group_payload.json"
        target_640.write_text(json.dumps({"group": True}), encoding="utf-8")
        os.chmod(target_640, 0o640)
        self.assertEqual(target_640.stat().st_mode & 0o777, 0o640)

        written_640 = atomic_write_json({"group": True, "v": 2}, target_640)
        self.assertEqual(written_640.stat().st_mode & 0o777, 0o640, "0o640 permissions must be preserved")

    def test_02_permission_preservation_new_file_and_explicit_mode_override(self) -> None:
        """New files default to 0o644, while explicit mode parameter overrides preservation."""
        # Non-existent file defaults to standard 0o644
        new_target = self.test_dir / "brand_new.json"
        written = atomic_write_json({"status": "created"}, new_target)
        self.assertEqual(written.stat().st_mode & 0o777, 0o644)

        # Explicit mode override sets requested mode even on existing file
        written_override = atomic_write_json({"status": "restricted"}, new_target, mode=0o600)
        self.assertEqual(written_override.stat().st_mode & 0o777, 0o600)

    def test_03_write_daily_reports_preserves_custom_file_mode(self) -> None:
        """write_daily_reports preserves existing file permissions when updating reports."""
        target = self.test_dir / "daily_reports.json"
        target.write_text(json.dumps({"reports": [], "statistics": {}}), encoding="utf-8")
        os.chmod(target, 0o600)

        complaint = {
            "id": "c_resilience_1",
            "date": "2026-11-02",
            "defect_category": "BATTERY",
            "vehicle_brand": "HYUNDAI",
            "vehicle_model": "IONIQ 5",
            "severity_tier": "CRITICAL",
            "sentiment_score": 0.95,
            "verbatim_quote": "배터리 안전 모드 발동",
        }

        result_path = write_daily_reports([complaint], output_path=str(target), merge_existing=True)
        res_p = Path(result_path)
        self.assertEqual(res_p.stat().st_mode & 0o777, 0o600, "Daily reports must preserve 0o600 mode")

    def test_04_unified_lock_path_between_atomic_writer_and_json_writer(self) -> None:
        """get_lock_path produces identical, deterministic lock files for same target."""
        target_path = self.test_dir / "shared_data.json"
        lock_1 = get_lock_path(target_path)
        lock_2 = get_lock_path(str(target_path))
        lock_3 = get_lock_path(Path(str(target_path) + "/../shared_data.json"))

        self.assertEqual(lock_1, lock_2)
        self.assertEqual(lock_1, lock_3)
        self.assertTrue(str(lock_1).endswith(".lock"))
        self.assertIn(".ev_atomic_", str(lock_1))

    def test_05_cleanup_stale_temp_files(self) -> None:
        """cleanup_stale_temp_files unlinks files older than max_age_seconds, keeping active files."""
        # Create an orphaned stale file (simulated 2 hours old)
        stale_file = self.test_dir / ".tmp_subsidy_old123.json"
        stale_file.write_text("{}", encoding="utf-8")
        two_hours_ago = time.time() - 7200
        os.utime(stale_file, (two_hours_ago, two_hours_ago))

        # Create an active fresh file (created right now)
        active_file = self.test_dir / ".tmp_subsidy_active456.json"
        active_file.write_text("{}", encoding="utf-8")

        # Create an unrelated file
        data_file = self.test_dir / "valid_data.json"
        data_file.write_text("{}", encoding="utf-8")
        os.utime(data_file, (two_hours_ago, two_hours_ago))

        cleaned = cleanup_stale_temp_files(self.test_dir, prefix=".tmp_subsidy_", max_age_seconds=3600.0)
        self.assertEqual(cleaned, 1)
        self.assertFalse(stale_file.exists(), "Stale temp file must be unlinked")
        self.assertTrue(active_file.exists(), "Active recent temp file must be preserved")
        self.assertTrue(data_file.exists(), "Unrelated data file must not be touched")

    def test_06_leak_proof_directory_fsync_lifecycle(self) -> None:
        """Directory fsync guarantees descriptor closure even when os.fsync raises OSError."""
        target = self.test_dir / "durable.json"
        closed_fds: list[int] = []
        original_close = os.close

        def track_close(fd: int) -> None:
            closed_fds.append(fd)
            original_close(fd)

        with mock.patch("os.fsync", side_effect=[None, OSError(errno.EINVAL, "fsync not supported on dir")]):
            with mock.patch("os.close", side_effect=track_close):
                written = atomic_write_json({"durable": True}, target)

        self.assertTrue(written.exists())
        self.assertGreater(len(closed_fds), 0, "All file descriptors including directory fd must be closed")

    def test_07_file_lock_exception_in_enter_closes_descriptor(self) -> None:
        """FileLock.__enter__ must close self.fd if an exception occurs during flock."""
        lock_path = self.test_dir / "test_leak.lock"
        lock = FileLock(lock_path)

        with mock.patch("fcntl.flock", side_effect=OSError(errno.ENOLCK, "No lock available")):
            with self.assertRaises(OSError):
                with lock:
                    pass

        self.assertIsNone(lock.fd, "File descriptor must be closed and nulled on exception in __enter__")

    def test_08_atomic_write_json_multiple_permission_preservation(self) -> None:
        """atomic_write_json_multiple respects explicit mode on all destination targets."""
        paths = [
            self.test_dir / f"out_{i}.json"
            for i in range(3)
        ]
        written = atomic_write_json_multiple({"multi": 1}, paths, mode=0o640)
        self.assertEqual(len(written), 3)
        for p in written:
            self.assertEqual(p.stat().st_mode & 0o777, 0o640)

    def test_09_cross_device_exdev_fallback_atomic_write(self) -> None:
        """atomic_write_json successfully falls back to copyfile when os.replace raises EXDEV."""
        target = self.test_dir / "exdev_target.json"
        original_replace = os.replace

        def mock_replace(src: str, dst: str) -> None:
            raise OSError(errno.EXDEV, "Cross-device link")

        with mock.patch("os.replace", side_effect=mock_replace):
            written = atomic_write_json({"cross_device": True, "value": 42}, target)

        self.assertTrue(written.exists())
        with open(written, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["cross_device"], True)
        self.assertEqual(data["value"], 42)

    def test_10_cross_device_exdev_fallback_quarantine_corrupted_file(self) -> None:
        """quarantine_corrupted_file falls back to copyfile when os.replace raises EXDEV."""
        corrupt_target = self.test_dir / "corrupted_payload.json"
        corrupt_target.write_text("{malformed json", encoding="utf-8")

        def mock_replace(src: str, dst: str) -> None:
            raise OSError(errno.EXDEV, "Cross-device link")

        with mock.patch("os.replace", side_effect=mock_replace):
            quarantined = quarantine_corrupted_file(corrupt_target)

        self.assertIsNotNone(quarantined)
        self.assertFalse(corrupt_target.exists(), "Original corrupted file must be unlinked")
        self.assertTrue(quarantined.exists(), "Quarantined file must exist")
        self.assertIn("corrupt_", quarantined.name)

    def test_11_disk_space_exhaustion_enospc_cleans_temp_file(self) -> None:
        """atomic_write_json cleanly catches ENOSPC and unlinks temporary file."""
        target = self.test_dir / "disk_full_test.json"
        target.write_text(json.dumps({"initial": "safe"}), encoding="utf-8")

        with mock.patch("os.fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaises(OSError) as ctx:
                atomic_write_json({"update": "will_fail"}, target)
            self.assertEqual(ctx.exception.errno, errno.ENOSPC)

        # Original destination must remain uncorrupted
        with open(target, "r", encoding="utf-8") as f:
            intact_data = json.load(f)
        self.assertEqual(intact_data["initial"], "safe")

        # No orphaned temp files left in directory
        temp_files = list(self.test_dir.glob(".tmp_*"))
        self.assertEqual(len(temp_files), 0, "All temporary scratch files must be cleaned on ENOSPC")

    def test_12_windows_msvcrt_locking_fallback(self) -> None:
        """FileLock uses msvcrt.locking when fcntl is None (Windows environment)."""
        lock_path = self.test_dir / "windows_mock.lock"
        mock_msvcrt = mock.MagicMock()

        with mock.patch("tracker.atomic_writer.fcntl", None):
            with mock.patch("tracker.atomic_writer.msvcrt", mock_msvcrt):
                lock = FileLock(lock_path)
                with lock:
                    pass

        self.assertTrue(mock_msvcrt.locking.called)
        self.assertIsNone(lock.fd)

    def test_13_json_serialization_edge_cases_complex_nan_inf_uuid_bytes(self) -> None:
        """atomic_write_json correctly sanitizes complex numbers, NaNs, UUIDs, frozenset, and bytes."""
        import uuid
        test_uuid = uuid.uuid4()
        target = self.test_dir / "edge_cases.json"
        payload = {
            "complex_num": complex(3.0, 4.0),
            "complex_nan": complex(float("nan"), float("inf")),
            "uuid": test_uuid,
            "bytes_val": b"korean_\xec\x95\x88\xeb\x85\x95",
            "frozenset_val": frozenset([float("nan"), 10]),
            float("nan"): "nan_key_converted",
        }
        written = atomic_write_json(payload, target)
        with open(written, "r", encoding="utf-8") as f:
            data = json.load(f)

        self.assertEqual(data["complex_num"], {"real": 3.0, "imag": 4.0})
        self.assertEqual(data["complex_nan"], {"real": 0.0, "imag": 0.0})
        self.assertEqual(data["uuid"], str(test_uuid))
        self.assertEqual(data["bytes_val"], "korean_안녕")
        self.assertIn(0.0, data["frozenset_val"])
        self.assertIn(10, data["frozenset_val"])
        self.assertIn("0.0", data)

    def test_14_circular_reference_detection_raises_value_error(self) -> None:
        """Circular references in dict or sequence structures raise ValueError instead of crashing."""
        # Dict self-cycle
        cyclic_dict: dict = {"name": "cycle"}
        cyclic_dict["self"] = cyclic_dict

        with self.assertRaises(ValueError) as ctx1:
            sanitize_nan_inf(cyclic_dict)
        self.assertIn("Circular reference detected", str(ctx1.exception))

        # List self-cycle
        cyclic_list: list = [1, 2]
        cyclic_list.append(cyclic_list)

        with self.assertRaises(ValueError) as ctx2:
            sanitize_nan_inf(cyclic_list)
        self.assertIn("Circular reference detected", str(ctx2.exception))

    def test_15_diamond_structure_no_false_circular_error(self) -> None:
        """Diamond DAG structures (shared child nodes) serialize successfully without false cycle error."""
        shared_child = {"leaf": 42, "nan_val": float("nan")}
        diamond_root = {
            "branch_a": shared_child,
            "branch_b": shared_child,
        }
        sanitized = sanitize_nan_inf(diamond_root)
        self.assertEqual(sanitized["branch_a"]["leaf"], 42)
        self.assertEqual(sanitized["branch_a"]["nan_val"], 0.0)
        self.assertEqual(sanitized["branch_b"]["leaf"], 42)
        self.assertEqual(sanitized["branch_b"]["nan_val"], 0.0)

    def test_16_read_daily_reports_empty_and_dir_handling(self) -> None:
        """read_daily_reports safely returns empty report dict for empty, whitespace, and directory paths."""
        self.assertEqual(read_daily_reports(""), {"reports": [], "statistics": {}})
        self.assertEqual(read_daily_reports("   "), {"reports": [], "statistics": {}})
        self.assertEqual(read_daily_reports(str(self.test_dir)), {"reports": [], "statistics": {}})

    def test_17_write_daily_reports_empty_path_validation(self) -> None:
        """write_daily_reports rejects empty or whitespace-only paths with ValueError."""
        with self.assertRaises(ValueError):
            write_daily_reports([], output_path="")
        with self.assertRaises(ValueError):
            write_daily_reports([], output_path="   ")

    def test_18_cleanup_stale_temp_files_with_multiple_prefixes(self) -> None:
        """cleanup_stale_temp_files cleans files with multiple prefixes (.tmp_, .tmp_daily_, .tmp_subsidy_)."""
        old_time = time.time() - 7200
        f1 = self.test_dir / ".tmp_old1.json"
        f1.write_text("{}", encoding="utf-8")
        os.utime(f1, (old_time, old_time))

        f2 = self.test_dir / ".tmp_daily_old2.json"
        f2.write_text("{}", encoding="utf-8")
        os.utime(f2, (old_time, old_time))

        f3 = self.test_dir / ".tmp_subsidy_old3.json"
        f3.write_text("{}", encoding="utf-8")
        os.utime(f3, (old_time, old_time))

        cleaned = cleanup_stale_temp_files(self.test_dir, max_age_seconds=3600.0)
        self.assertEqual(cleaned, 3)
        self.assertFalse(f1.exists())
        self.assertFalse(f2.exists())
        self.assertFalse(f3.exists())

    def test_19_file_lock_inode_verification_st_nlink_zero(self) -> None:
        """FileLock detects unlinked descriptor (st_nlink == 0) and re-opens the file."""
        lock_path = self.test_dir / "unlinked_race.lock"
        lock = FileLock(lock_path, timeout=0.5)

        real_fstat = os.fstat
        call_count = 0

        def mock_fstat(fd: int) -> Any:
            nonlocal call_count
            call_count += 1
            # Call 1 is _open_lock_fd's regular-file check; Call 2 is FileLock's post-flock inode check
            if call_count == 2:
                return mock.MagicMock(st_mode=stat.S_IFREG | 0o644, st_nlink=0, st_ino=1234, st_dev=56)
            return real_fstat(fd)

        with mock.patch("os.fstat", side_effect=mock_fstat):
            with lock:
                self.assertTrue(lock.acquired)
        self.assertGreater(call_count, 2)

    def test_20_file_lock_stale_lock_threshold_guard(self) -> None:
        """FileLock does NOT break a lock if dead_holder age is within stale_timeout."""
        lock_path = self.test_dir / "recent_lock.lock"
        # Write metadata pointing to a dead PID, but with fresh timestamp (0.1s ago)
        dead_pid = 9999999
        recent_time = time.time()
        lock_path.write_text(f"pid={dead_pid}\ntime={recent_time}\n", encoding="utf-8")

        # Mock fcntl.flock to simulate lock contention (EAGAIN)
        with mock.patch("fcntl.flock", side_effect=OSError(errno.EAGAIN, "Resource temporarily unavailable")):
            lock = FileLock(lock_path, timeout=0.06, poll_interval=0.02, stale_timeout=300.0, fail_on_timeout=False)
            with lock:
                # Must not acquire because lock is held by competing process and age <= stale_timeout
                self.assertFalse(lock.acquired)
            # Lock file must NOT be unlinked
            self.assertTrue(lock_path.exists())

    def test_21_quarantine_corrupted_file_avoids_overwriting_existing_destination(self) -> None:
        """quarantine_corrupted_file avoids overwriting pre-existing files at quarantine destination."""
        bad_file = self.test_dir / "bad_data.json"
        bad_file.write_text("{ broken 1", encoding="utf-8")

        # Create a pre-existing file at the expected quarantine path with custom suffix
        existing_quarantine = self.test_dir / "bad_data.corrupted"
        existing_quarantine.write_text("existing valuable backup", encoding="utf-8")

        quarantined = quarantine_corrupted_file(bad_file, suffix=".corrupted")
        self.assertIsNotNone(quarantined)
        # Original bad file is gone
        self.assertFalse(bad_file.exists())
        # The pre-existing file was NOT overwritten
        self.assertEqual(existing_quarantine.read_text(encoding="utf-8"), "existing valuable backup")
        # Quarantined file has disambiguated name
        self.assertTrue(quarantined.exists())
        self.assertNotEqual(str(quarantined), str(existing_quarantine))
        self.assertTrue("bad_data.corrupted_1" in quarantined.name or "_1" in quarantined.name)

    def test_22_cleanup_stale_lock_files_preserves_alive_pid_beyond_double_max_age(self) -> None:
        """cleanup_stale_lock_files never deletes a lock if holder PID is alive, even after 2x max_age."""
        lock_path = self.test_dir / ".ev_atomic_long_running.lock"
        # Write our own PID (guaranteed alive) with old time
        very_old_time = time.time() - 10000.0
        lock_path.write_text(f"pid={os.getpid()}\ntime={very_old_time}\n", encoding="utf-8")
        os.utime(lock_path, (very_old_time, very_old_time))

        cleaned = cleanup_stale_lock_files(self.test_dir, max_age_seconds=3600.0)
        self.assertEqual(cleaned, 0)
        self.assertTrue(lock_path.exists())

    def test_23_transient_replace_retry(self) -> None:
        """atomic_write_json retries when os.replace raises transient EACCES."""
        target = self.test_dir / "windows_replace_test.json"
        call_count = 0
        orig_replace = os.replace

        def transient_replace(src: str, dst: str) -> None:
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise OSError(errno.EACCES, "Access is denied (locked by scanner)")
            orig_replace(src, dst)

        with mock.patch("os.replace", side_effect=transient_replace):
            written = atomic_write_json({"win": "ok"}, target)

        self.assertTrue(written.exists())
        self.assertEqual(call_count, 2)

    def test_24_windows_msvcrt_cleanup_stale_lock_files(self) -> None:
        """cleanup_stale_lock_files uses msvcrt.locking when fcntl is None."""
        lock_path = self.test_dir / ".ev_atomic_win.lock"
        old_time = time.time() - 7200.0
        lock_path.write_text("", encoding="utf-8")
        os.utime(lock_path, (old_time, old_time))

        mock_msvcrt = mock.MagicMock()
        with mock.patch("tracker.atomic_writer.fcntl", None):
            with mock.patch("tracker.atomic_writer.msvcrt", mock_msvcrt):
                cleaned = cleanup_stale_lock_files(self.test_dir, max_age_seconds=3600.0)

        self.assertEqual(cleaned, 1)
        self.assertTrue(mock_msvcrt.locking.called)

    def test_25_atomic_write_text_durability_and_permissions(self) -> None:
        """atomic_write_text writes UTF-8 text crash-durably with proper permissions and mode overrides."""
        target = self.test_dir / "reports" / "summary.md"
        content = "# 전기차 일일 모니터링 결함 보고서\n- 배터리 화재/충전 결함 사례 분석"

        # Write to non-existent directory and file
        written = atomic_write_text(content, target)
        self.assertTrue(written.is_file())
        self.assertEqual(written.stat().st_mode & 0o777, 0o644)
        self.assertEqual(written.read_text(encoding="utf-8"), content)

        # Mode override test
        target_override = self.test_dir / "reports" / "custom_mode.md"
        atomic_write_text(content, target_override, mode=0o600)
        self.assertEqual(target_override.stat().st_mode & 0o777, 0o600)

        # Update preserves pre-existing mode
        atomic_write_text(content + "\n## 업데이트", target_override)
        self.assertEqual(target_override.stat().st_mode & 0o777, 0o600)

    def test_26_atomic_write_text_lock_cleanup_on_exception(self) -> None:
        """atomic_write_text releases FileLock and unlinks temp file when write operation fails."""
        target = self.test_dir / "fail_test.md"
        lock_path = get_lock_path(target)

        def mock_replace_fail(src: str, dst: str) -> None:
            raise OSError(errno.EIO, "Simulated I/O failure during rename")

        with mock.patch("os.replace", side_effect=mock_replace_fail):
            with self.assertRaises(OSError):
                atomic_write_text("Hello World", target)

        # Verify lock was released and can be acquired immediately
        lock = FileLock(lock_path, timeout=0.1)
        with lock:
            self.assertTrue(lock.is_locked)

        # Verify no orphaned temp files remained
        temp_files = list(self.test_dir.glob(".tmp_text_*"))
        self.assertEqual(temp_files, [])

    def test_27_compile_database_atomic_and_lock_safety(self) -> None:
        """compile_database writes atomically, returns CompiledDatabaseResult, and enforces 0o644."""
        from scripts.compile_database import compile_database, CompiledDatabaseResult
        out_file = self.test_dir / "compiled_output.json"

        result = compile_database(output_path=str(out_file))
        self.assertIsInstance(result, CompiledDatabaseResult)
        self.assertEqual(str(result), str(out_file))
        self.assertGreater(len(result), 0)
        self.assertTrue(out_file.is_file())
        self.assertEqual(out_file.stat().st_mode & 0o777, 0o644)

        # Validate that JSON content is complete and valid UTF-8
        with open(out_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(len(data), len(result))

    def test_28_build_casebook_atomic_write(self) -> None:
        """build_casebook writes CASEBOOK.md atomically with 0o644 and UTF-8 encoding."""
        from scripts.build_casebook import build_casebook
        data_path = Path(__file__).resolve().parent.parent / "data" / "compiled_complaints.json"
        slang_path = Path(__file__).resolve().parent.parent / "data" / "slang_dict.json"
        out_casebook = self.test_dir / "CASEBOOK_TEST.md"

        build_casebook(data_path, slang_path, out_casebook)
        self.assertTrue(out_casebook.is_file())
        self.assertEqual(out_casebook.stat().st_mode & 0o777, 0o644)
        text = out_casebook.read_text(encoding="utf-8")
        self.assertIn("전기차", text)

    def test_29_http_client_cache_atomic_write_and_permissions(self) -> None:
        """SafeHttpClient writes disk cache files atomically with 0o644 and leaves no temp files."""
        from utils.http_client import SafeHttpClient
        cache_dir = self.test_dir / "http_cache"
        client = SafeHttpClient(cache_dir=str(cache_dir), enable_cache=True)

        url = "https://example.com/api/test_ev"
        client.set_cached_response(url, 200, "전기차 테스트", b"raw_test_data")

        # Verify cached file exists with 0o644
        key = client._cache_key(url)
        cache_file = cache_dir / f"{key}.json"
        self.assertTrue(cache_file.is_file())
        self.assertEqual(cache_file.stat().st_mode & 0o777, 0o644)

        # Verify no orphan temp files left
        temp_files = list(cache_dir.glob(".tmp_cache_*"))
        self.assertEqual(temp_files, [])

        # Verify retrieval works correctly
        status, text, raw = client.get_cached_response(url)
        self.assertEqual(status, 200)
        self.assertEqual(text, "전기차 테스트")


if __name__ == "__main__":
    unittest.main()
