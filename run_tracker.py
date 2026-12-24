#!/usr/bin/env python3
"""Run Tracker: Scheduled Tasks CLI Entrypoint for Nationwide EV Subsidy Tracking.

Autonomous background tracker that monitors, calculates, and publishes
South Korea EV subsidy depletion rates, regional quotas, and alert thresholds.

Usage:
    python3 run_tracker.py --sync-web --verbose
    python3 run_tracker.py --dry-run
    python3 run_tracker.py --output /path/to/custom.json
"""

from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import errno
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import shutil
import signal
import stat
import sys
import tempfile
import threading
from typing import Any, Dict, List, Optional, Set, Tuple, Union

# Ensure repository root and tracker package are on sys.path (with _CURRENT_DIR highest priority)
_CURRENT_DIR = Path(__file__).resolve().parent
_POSSIBLE_ROOTS = [
    _CURRENT_DIR,
    _CURRENT_DIR / "ev-stealth-web",
    Path.cwd(),
    Path.cwd() / "ev-stealth-web",
    _CURRENT_DIR.parent,
    _CURRENT_DIR.parent / "ev-stealth-web",
]
for root_path in reversed(_POSSIBLE_ROOTS):
    try:
        resolved_root = root_path.resolve()
        for cand in (resolved_root, root_path):
            cand_str = str(cand)
            if cand.exists():
                if cand_str in sys.path:
                    sys.path.remove(cand_str)
                sys.path.insert(0, cand_str)
    except (OSError, RuntimeError):
        if root_path.exists():
            cand_str = str(root_path)
            if cand_str in sys.path:
                sys.path.remove(cand_str)
            sys.path.insert(0, cand_str)

from tracker.subsidy_models import SubsidyPayload
from tracker.subsidy_tracker import SubsidyTracker

logger = logging.getLogger("run_tracker")

_SHUTDOWN_REQUESTED = False


def _signal_handler(signum: int, frame: Any) -> None:
    """Handle termination signals by setting shutdown flag and raising exception for graceful unwind."""
    global _SHUTDOWN_REQUESTED
    _SHUTDOWN_REQUESTED = True
    sig_name = signal.Signals(signum).name if hasattr(signal, "Signals") else f"signal {signum}"
    logger.warning("Received termination %s. Halting subsidy tracker pipeline gracefully...", sig_name)
    if signum == signal.SIGINT:
        raise KeyboardInterrupt(f"Subsidy tracker interrupted by {sig_name}")
    else:
        raise SystemExit(128 + signum)


def setup_signal_handlers() -> None:
    """Register graceful termination signal handlers for SIGINT and SIGTERM."""
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, _signal_handler)
            except (ValueError, OSError, AttributeError):
                pass


def _find_repo_root() -> Path:
    """Locate canonical repository root from module file location, active working directory, and symlinks."""
    candidates = [
        _CURRENT_DIR,
        _CURRENT_DIR.parent,
        _CURRENT_DIR.parent.parent,
        Path.cwd(),
        Path.cwd().parent,
        Path.cwd().parent.parent,
    ]
    seen: Set[str] = set()
    expanded_candidates: List[Path] = []
    for c in candidates:
        try:
            c_res = c.resolve()
            for cand in (c, c_res):
                cand_str = str(cand)
                if cand_str not in seen:
                    seen.add(cand_str)
                    expanded_candidates.append(cand)
        except (OSError, RuntimeError):
            if str(c) not in seen:
                seen.add(str(c))
                expanded_candidates.append(c)

    for c in expanded_candidates:
        if (c / "data").is_dir() and (c / "ev-stealth-web").is_dir():
            return c
    for c in expanded_candidates:
        if (c / "data").is_dir() or (c / "ev-stealth-web" / "src" / "data").is_dir():
            return c
    return _CURRENT_DIR


def _resolve_default_paths():
    """Adaptively resolve primary and web targets depending on execution directory with bidirectional auto-sync."""
    repo_root = _find_repo_root()
    root_data = repo_root / "data"
    web_src_data = repo_root / "ev-stealth-web" / "src" / "data"
    web_pub_data = repo_root / "ev-stealth-web" / "public" / "data"
    root_pub_data = repo_root / "public" / "data"

    if (_CURRENT_DIR / "data").exists() and (_CURRENT_DIR / "ev-stealth-web").exists():
        primary_output = _CURRENT_DIR / "data" / "ev_subsidy_data.json"
        web_output = _CURRENT_DIR / "ev-stealth-web" / "src" / "data" / "ev_subsidy_data.json"
        mirror_primary = _CURRENT_DIR / "data" / "subsidy_depletion_data.json"
        mirror_web = _CURRENT_DIR / "ev-stealth-web" / "src" / "data" / "subsidy_depletion_data.json"
    elif (_CURRENT_DIR / "src" / "data").exists():
        primary_output = _CURRENT_DIR / "src" / "data" / "ev_subsidy_data.json"
        web_output = _CURRENT_DIR / "src" / "data" / "ev_subsidy_data.json"
        mirror_primary = _CURRENT_DIR / "src" / "data" / "subsidy_depletion_data.json"
        mirror_web = _CURRENT_DIR / "src" / "data" / "subsidy_depletion_data.json"
    else:
        primary_output = root_data / "ev_subsidy_data.json"
        web_output = web_src_data / "ev_subsidy_data.json"
        mirror_primary = root_data / "subsidy_depletion_data.json"
        mirror_web = web_src_data / "subsidy_depletion_data.json"

    external_sync_targets: List[Path] = [
        root_data / "ev_subsidy_data.json",
        root_data / "subsidy_depletion_data.json",
        web_src_data / "ev_subsidy_data.json",
        web_src_data / "subsidy_depletion_data.json",
        web_pub_data / "ev_subsidy_data.json",
        web_pub_data / "subsidy_depletion_data.json",
    ]
    web_data = repo_root / "ev-stealth-web" / "data"
    if web_data.parent.exists() and web_data.exists():
        external_sync_targets.extend([
            web_data / "ev_subsidy_data.json",
            web_data / "subsidy_depletion_data.json",
        ])
    if root_pub_data.parent.exists() or root_pub_data.exists():
        external_sync_targets.extend([
            root_pub_data / "ev_subsidy_data.json",
            root_pub_data / "subsidy_depletion_data.json",
        ])

    return primary_output, web_output, mirror_primary, mirror_web, external_sync_targets


(
    DEFAULT_PRIMARY_OUTPUT,
    DEFAULT_WEB_OUTPUT,
    MIRROR_PRIMARY_OUTPUT,
    MIRROR_WEB_OUTPUT,
    EXTERNAL_SYNC_TARGETS,
) = _resolve_default_paths()


def _is_project_data_dir(path: Path, cwd: Path) -> bool:
    """Check if the path points to the real project data directory."""
    try:
        resolved = path.resolve()
        repo_root = _find_repo_root()
        candidate_dirs = [
            repo_root / "data",
            repo_root / "ev-stealth-web" / "src" / "data",
            repo_root / "ev-stealth-web" / "public" / "data",
            repo_root / "public" / "data",
            cwd / "data",
            cwd.parent / "data",
            cwd / "ev-stealth-web" / "src" / "data",
            cwd / "src" / "data",
        ]
        for cand in candidate_dirs:
            if cand.exists() and resolved == cand.resolve():
                return True
    except Exception:
        pass
    return False


def _reject_json_constant(constant: str) -> Any:
    """Reject non-standard JSON constants (NaN, Infinity, -Infinity)."""
    raise ValueError(f"Non-standard JSON constant: {constant}")


def _is_leaf_symlink(path_obj: Path) -> bool:
    """Return True if path_obj or its leaf within resolved parent is a symlink."""
    if os.path.islink(path_obj):
        return True
    try:
        if path_obj.name and path_obj.name not in (".", ".."):
            return os.path.islink(path_obj.parent.resolve() / path_obj.name)
    except (OSError, RuntimeError, ValueError):
        pass
    return False


def _read_regular_file_bytes(path_obj: Path) -> Tuple[bytes, os.stat_result]:
    """Read raw bytes from a non-symlink regular file using O_NOFOLLOW."""
    from tracker.atomic_writer import _resolve_leaf_target

    if os.path.islink(path_obj):
        raise OSError(errno.ELOOP, f"Refusing to follow symlink path: {path_obj}")
    leaf_p = _resolve_leaf_target(path_obj)
    if os.path.islink(leaf_p):
        raise OSError(errno.ELOOP, f"Refusing to follow symlink path: {leaf_p}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(str(leaf_p), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, f"Path is not a regular file: {leaf_p}")
        with os.fdopen(fd, "rb") as f:
            fd = -1
            return f.read(), st
    finally:
        if fd != -1:
            try:
                os.close(fd)
            except OSError:
                pass


def validate_defect_reports_file(file_path: Union[str, Path]) -> bool:
    """Validate that target file contains valid JSON syntax and expected schema ('reports' list key)."""
    from tracker.atomic_writer import is_corrupted_or_quarantined_filename

    if not file_path or "\x00" in str(file_path):
        return False
    try:
        p = Path(file_path)
    except (TypeError, ValueError):
        return False
    if is_corrupted_or_quarantined_filename(p) or _is_leaf_symlink(p):
        return False
    try:
        if not p.is_file():
            return False
        raw_bytes, st = _read_regular_file_bytes(p)
        if st.st_size == 0 or not raw_bytes.strip():
            return False
        data = json.loads(raw_bytes.decode("utf-8-sig"), parse_constant=_reject_json_constant)
        if not isinstance(data, dict):
            return False
        if "reports" not in data or not isinstance(data["reports"], list):
            return False
        if not all(isinstance(r, dict) for r in data["reports"]):
            return False
        return True
    except Exception as exc:
        logger.warning("Defect report schema validation failed for %s: %s", p, exc)
        return False


def sync_defect_reports(
    web_dir: Optional[Path] = None,
    dry_run: bool = False,
    run_crawler: bool = False,
    quarantine_corrupted: bool = True,
    root_dir: Optional[Union[str, Path]] = None,
    lock_timeout: float = 15.0,
    stale_timeout: float = 60.0,
) -> List[str]:
    """Synchronize defect reports (daily_reports.json) between root data/ and web src/data/.

    Ensures both locations are bitwise synchronized and crash-durably mirrored.
    Validates source file JSON syntax and schema ('reports' key) before performing
    atomic file replacement based on st_mtime. Never propagates corrupt files.
    Quarantines corrupted candidate/target files when quarantine_corrupted is True.
    Protected by FileLock to eliminate race conditions during concurrent multi-process synchronization.
    If run_crawler is True, executes the crawler pipeline before synchronizing.
    """
    from tracker.atomic_writer import (
        FileLock,
        _resolve_leaf_target,
        cleanup_stale_lock_files,
        durable_fsync,
        get_lock_path,
        is_corrupted_or_quarantined_filename,
        quarantine_corrupted_file,
    )

    if web_dir is not None:
        stripped_web = str(web_dir).strip()
        if "\x00" in stripped_web:
            logger.warning("Defect reports sync aborted due to invalid web_dir path containing null byte.")
            return []
        web_dir = None if stripped_web in ("", ".") else Path(stripped_web)
    if root_dir is not None:
        stripped_root = str(root_dir).strip()
        if "\x00" in stripped_root:
            logger.warning("Defect reports sync aborted due to invalid root_dir path containing null byte.")
            return []
        root_dir = None if stripped_root in ("", ".") else Path(stripped_root)

    logger.info("Synchronizing defect reports (daily_reports.json)...")
    if dry_run:
        logger.info("[DRY-RUN] Defect reports synchronization skipped file persistence.")
        return []

    # Resolve web, root, and public paths
    repo_root = _find_repo_root()
    is_custom_run = (root_dir is not None) or (web_dir is not None and not _is_project_data_dir(Path(web_dir), _CURRENT_DIR))

    if is_custom_run:
        if root_dir:
            rp = Path(root_dir)
            root_reports_path = rp if (rp.suffix == ".json" and not rp.is_dir()) else rp / "daily_reports.json"
        elif (_CURRENT_DIR / "data" / "daily_reports.json").exists():
            root_reports_path = _CURRENT_DIR / "data" / "daily_reports.json"
        elif (repo_root / "data" / "daily_reports.json").exists():
            root_reports_path = repo_root / "data" / "daily_reports.json"
        else:
            root_reports_path = _CURRENT_DIR / "daily_reports.json"

        if web_dir:
            w_path = Path(web_dir)
            if (w_path / "src" / "data").is_dir():
                web_reports_path = w_path / "src" / "data" / "daily_reports.json"
            else:
                web_reports_path = w_path / "daily_reports.json"
        else:
            web_reports_path = root_reports_path

        external_web_only = (
            root_dir is None
            and web_dir is not None
            and _is_project_data_dir(root_reports_path.parent, _CURRENT_DIR)
            and not _is_project_data_dir(web_reports_path.parent, _CURRENT_DIR)
        )

        public_reports_paths: List[Path] = []
        if web_dir and (Path(web_dir) / "public" / "data").exists():
            public_reports_paths.append(Path(web_dir) / "public" / "data" / "daily_reports.json")
        if web_dir and (Path(web_dir).parent / "public" / "data").exists():
            public_reports_paths.append(Path(web_dir).parent / "public" / "data" / "daily_reports.json")
        if web_dir and (Path(web_dir).parent.parent / "public" / "data").exists():
            public_reports_paths.append(Path(web_dir).parent.parent / "public" / "data" / "daily_reports.json")
        if root_dir:
            for root_pub_base in (root_reports_path.parent, root_reports_path.parent.parent):
                if (root_pub_base / "public" / "data").exists():
                    public_reports_paths.append(root_pub_base / "public" / "data" / "daily_reports.json")
    else:
        external_web_only = False
        if web_dir:
            w_path = Path(web_dir)
            if (w_path / "src" / "data").is_dir():
                web_reports_path = w_path / "src" / "data" / "daily_reports.json"
            else:
                web_reports_path = w_path / "daily_reports.json"
        elif (repo_root / "ev-stealth-web" / "src" / "data").exists():
            web_reports_path = repo_root / "ev-stealth-web" / "src" / "data" / "daily_reports.json"
        else:
            web_reports_path = _CURRENT_DIR / "ev-stealth-web" / "src" / "data" / "daily_reports.json"

        if root_dir:
            rp = Path(root_dir)
            root_reports_path = rp if (rp.suffix == ".json" and not rp.is_dir()) else rp / "daily_reports.json"
        elif (repo_root / "data").exists():
            root_reports_path = repo_root / "data" / "daily_reports.json"
        else:
            root_reports_path = _CURRENT_DIR / "data" / "daily_reports.json"

        public_reports_paths: List[Path] = [
            repo_root / "ev-stealth-web" / "public" / "data" / "daily_reports.json",
            repo_root / "public" / "data" / "daily_reports.json",
        ]
        if (repo_root / "ev-stealth-web" / "data").exists():
            public_reports_paths.append(repo_root / "ev-stealth-web" / "data" / "daily_reports.json")
        if (_CURRENT_DIR / "ev-stealth-web" / "public" / "data").exists():
            public_reports_paths.append(_CURRENT_DIR / "ev-stealth-web" / "public" / "data" / "daily_reports.json")
        if (_CURRENT_DIR / "public" / "data").exists():
            public_reports_paths.append(_CURRENT_DIR / "public" / "data" / "daily_reports.json")
        if (_CURRENT_DIR / "ev-stealth-web" / "data").exists():
            public_reports_paths.append(_CURRENT_DIR / "ev-stealth-web" / "data" / "daily_reports.json")
        if (_CURRENT_DIR.parent / "ev-stealth-web" / "public" / "data").exists():
            public_reports_paths.append(_CURRENT_DIR.parent / "ev-stealth-web" / "public" / "data" / "daily_reports.json")
        if (_CURRENT_DIR.parent / "public" / "data").exists():
            public_reports_paths.append(_CURRENT_DIR.parent / "public" / "data" / "daily_reports.json")
        if (_CURRENT_DIR.parent / "ev-stealth-web" / "data").exists():
            public_reports_paths.append(_CURRENT_DIR.parent / "ev-stealth-web" / "data" / "daily_reports.json")

    # Deduplicate public paths preserving order (without dereferencing leaf symlinks)
    seen_pub = set()
    deduped_public: List[Path] = []
    for p in public_reports_paths:
        try:
            r_str = str(_resolve_leaf_target(p))
        except (OSError, RuntimeError, ValueError):
            r_str = str(p.absolute())
        if r_str not in seen_pub:
            seen_pub.add(r_str)
            deduped_public.append(p)

    def _sanitize_timeout(val: Any, default: float) -> float:
        if isinstance(val, bool) or val is None:
            return default
        try:
            num = float(val)
            if math.isfinite(num) and num > 0:
                return num
        except (TypeError, ValueError):
            pass
        return default

    safe_lock_timeout = _sanitize_timeout(lock_timeout, 15.0)
    safe_stale_timeout = _sanitize_timeout(stale_timeout, 60.0)

    lock_base_dir = web_reports_path.parent if external_web_only else root_reports_path.parent
    sync_lock_path = lock_base_dir / ".sync_defect_reports.lock"
    if "\x00" in str(root_reports_path) or "\x00" in str(web_reports_path) or "\x00" in str(sync_lock_path):
        logger.warning("Defect reports sync aborted due to invalid path containing null byte.")
        return []
    if not external_web_only and root_reports_path.parent.is_dir():
        cleanup_stale_lock_files(root_reports_path.parent, prefix=(".sync_",), max_age_seconds=safe_stale_timeout)
    if web_reports_path.parent.is_dir() and (external_web_only or web_reports_path.parent != root_reports_path.parent):
        cleanup_stale_lock_files(web_reports_path.parent, prefix=(".sync_",), max_age_seconds=safe_stale_timeout)
    written_paths: List[str] = []

    with FileLock(sync_lock_path, timeout=safe_lock_timeout, stale_timeout=safe_stale_timeout) as lock:
        if not getattr(lock, "acquired", True):
            logger.warning(
                "Defect reports sync aborted: failed to acquire lock %s within %.1fs.",
                sync_lock_path,
                safe_lock_timeout,
            )
            return []
        if run_crawler:
            try:
                from run_scraper import ScraperPipeline
                with ScraperPipeline() as pipeline:
                    if is_custom_run:
                        res = pipeline.run(
                            sources="all",
                            limit=10,
                            output_path=str(root_reports_path) if root_dir is not None else None,
                            sync_web=bool(web_dir is not None),
                            web_dir=web_dir,
                            dry_run=dry_run,
                        )
                    else:
                        res = pipeline.run(
                            sources="all",
                            limit=10,
                            sync_web=True,
                            web_dir=web_dir,
                            dry_run=dry_run,
                        )
                    if isinstance(res, dict):
                        res_written = res.get("written_paths")
                        if isinstance(res_written, list):
                            written_paths.extend(res_written)
            except Exception as exc:
                logger.warning(
                    "Crawler execution in sync_defect_reports encountered: %s. Falling back to mirror synchronization.",
                    exc,
                )

        validation_cache: Dict[str, Tuple[bool, int, float]] = {}

        def _evaluate_candidate(cand_path: Path) -> Tuple[bool, int, float]:
            key = str(cand_path)
            if key in validation_cache:
                return validation_cache[key]
            try:
                if is_corrupted_or_quarantined_filename(cand_path) or _is_leaf_symlink(cand_path) or not cand_path.is_file():
                    res = (False, 0, 0.0)
                else:
                    raw_bytes, st = _read_regular_file_bytes(cand_path)
                    if st.st_size == 0 or not raw_bytes.strip():
                        res = (False, 0, 0.0)
                    else:
                        d = json.loads(raw_bytes.decode("utf-8-sig"), parse_constant=_reject_json_constant)
                        if isinstance(d, dict) and "reports" in d and isinstance(d["reports"], list) and all(isinstance(r, dict) for r in d["reports"]):
                            r_list = d["reports"]
                            res = (True, len(r_list), st.st_mtime)
                        else:
                            res = (False, 0, 0.0)
            except Exception:
                res = (False, 0, 0.0)
            validation_cache[key] = res
            return res

        def _candidate_score(cand_path: Path) -> Tuple[int, int, float]:
            is_valid, num_reports, mtime = _evaluate_candidate(cand_path)
            return (2 if (is_valid and num_reports >= 4) else (1 if is_valid else 0), num_reports, mtime)

        raw_known_paths: List[Path] = [root_reports_path, web_reports_path] + deduped_public
        known_paths: List[Path] = []
        seen_known: Set[str] = set()
        for kp in raw_known_paths:
            try:
                kp_key = str(_resolve_leaf_target(kp))
            except (OSError, RuntimeError, ValueError):
                kp_key = str(kp.absolute())
            if kp_key not in seen_known:
                seen_known.add(kp_key)
                known_paths.append(kp)

        canonical_target_locks = sorted({str(get_lock_path(p)) for p in known_paths})
        with contextlib.ExitStack() as target_lock_stack:
            for tlp in canonical_target_locks:
                tlk = target_lock_stack.enter_context(
                    FileLock(tlp, timeout=safe_lock_timeout, stale_timeout=safe_stale_timeout, fail_on_timeout=False)
                )
                if not getattr(tlk, "acquired", True):
                    logger.warning("Defect reports sync aborted: failed to acquire target lock %s.", tlp)
                    return []

            candidate_paths: List[Path] = [
                p for p in known_paths if not _is_leaf_symlink(p) and p.is_file()
            ]
            try:
                candidate_paths.sort(key=_candidate_score, reverse=True)
            except Exception:
                pass

            source_path: Optional[Path] = None
            for cand in candidate_paths:
                if is_corrupted_or_quarantined_filename(cand) or _is_leaf_symlink(cand):
                    continue
                is_valid, _, _ = _evaluate_candidate(cand)
                if is_valid:
                    source_path = cand
                    break
                elif quarantine_corrupted and not (external_web_only and cand == root_reports_path):
                    quarantine_corrupted_file(cand)

            if not source_path:
                logger.error(
                    "No candidate defect report file is valid among %s. Aborting sync to prevent corruption propagation.",
                    candidate_paths,
                )
                return []

            target_paths: List[Path] = []
            try:
                source_resolved = str(_resolve_leaf_target(Path(source_path)))
            except (OSError, RuntimeError, ValueError):
                source_resolved = str(Path(source_path).absolute())
            seen_target_abs: Set[str] = {source_resolved}
            for p in known_paths:
                if external_web_only and p == root_reports_path:
                    continue
                try:
                    resolved_p = str(_resolve_leaf_target(Path(p)))
                except (OSError, RuntimeError, ValueError):
                    resolved_p = str(Path(p).absolute())
                is_explicit_web_target = (web_dir is not None and p == web_reports_path)
                is_explicit_root_target = (root_dir is not None and p == root_reports_path)
                if resolved_p not in seen_target_abs and (
                    is_explicit_web_target or is_explicit_root_target or p.parent.exists() or p.parent.parent.exists()
                ):
                    seen_target_abs.add(resolved_p)
                    target_paths.append(p)

            if source_path and target_paths:
                try:
                    source_bytes, source_stat = _read_regular_file_bytes(source_path)
                    if not source_bytes or not source_bytes.strip():
                        return []
                    source_hash = hashlib.sha256(source_bytes).hexdigest()
                except Exception as e:
                    logger.error("Failed to inspect source defect report %s: %s", source_path, e)
                    return []

                for tgt in target_paths:
                    if _is_leaf_symlink(tgt):
                        logger.warning("Skipping symlink defect report target path: %s", tgt)
                        continue
                    if tgt.is_file():
                        if is_corrupted_or_quarantined_filename(tgt):
                            continue
                        tgt_valid = True
                        try:
                            tgt_bytes, tgt_stat = _read_regular_file_bytes(tgt)
                            h_tgt = hashlib.sha256(tgt_bytes).hexdigest()
                            if h_tgt == source_hash:
                                try:
                                    if tgt_stat.st_mtime != source_stat.st_mtime:
                                        os.utime(tgt, (source_stat.st_atime, source_stat.st_mtime))
                                except OSError:
                                    pass
                                logger.debug("Skipping redundant defect report sync for %s (SHA-256 match)", tgt)
                                continue
                            if not tgt_bytes.strip():
                                tgt_valid = False
                            else:
                                tgt_parsed = json.loads(
                                    tgt_bytes.decode("utf-8-sig"),
                                    parse_constant=_reject_json_constant,
                                )
                                tgt_valid = (
                                    isinstance(tgt_parsed, dict)
                                    and "reports" in tgt_parsed
                                    and isinstance(tgt_parsed["reports"], list)
                                    and all(isinstance(r, dict) for r in tgt_parsed["reports"])
                                )
                        except Exception as e:
                            logger.warning("Error inspecting target %s: %s", tgt, e)
                            tgt_valid = False

                        if not tgt_valid:
                            if quarantine_corrupted:
                                quarantine_corrupted_file(tgt)

                    temp_name = None
                    try:
                        tgt.parent.mkdir(parents=True, exist_ok=True)
                        with tempfile.NamedTemporaryFile("wb", dir=str(tgt.parent), delete=False, prefix=".tmp_sync_") as tf:
                            temp_name = tf.name
                            tf.write(source_bytes)
                            tf.flush()
                            durable_fsync(tf.fileno())
                        try:
                            os.chmod(temp_name, 0o644)
                        except OSError:
                            pass
                        os.replace(temp_name, tgt)
                        temp_name = None
                        # Preserve original source timestamp to prevent oscillation
                        try:
                            os.utime(tgt, (source_stat.st_atime, source_stat.st_mtime))
                        except OSError:
                            pass
                        # Directory fsync to commit new target file with leak-proof fd lifecycle
                        dir_fd = -1
                        try:
                            dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                            dir_fd = os.open(str(tgt.parent), dir_flags)
                            durable_fsync(dir_fd)
                        except OSError:
                            pass
                        finally:
                            if dir_fd >= 0:
                                try:
                                    os.close(dir_fd)
                                except OSError:
                                    pass

                        written_paths.append(str(tgt))
                        logger.info("  ✓ Successfully synchronized defect reports: %s -> %s", source_path, tgt)
                    except Exception as e:
                        logger.warning("Failed to synchronize defect report to %s: %s", tgt, e)
                    finally:
                        if temp_name and os.path.exists(temp_name):
                            try:
                                os.unlink(temp_name)
                            except OSError:
                                pass

    deduped_written: List[str] = []
    for p_str in written_paths:
        if p_str not in deduped_written:
            deduped_written.append(p_str)

    return deduped_written


def _mirrored_candidate_priority(fname: str, parsed: Any) -> int:
    """Score parsed JSON candidate so empty or structurally corrupt shells never overwrite healthy mirrors."""
    if parsed is None:
        return -1
    if fname == "daily_reports.json":
        if not isinstance(parsed, dict) or not isinstance(parsed.get("reports"), list):
            return -1
        if not all(isinstance(r, dict) for r in parsed["reports"]):
            return -1
        rep_count = len(parsed["reports"])
        return 2 if rep_count >= 4 else (1 if rep_count > 0 else 0)
    if fname in ("ev_subsidy_data.json", "subsidy_depletion_data.json"):
        if not isinstance(parsed, dict) or not isinstance(parsed.get("regions"), list):
            return -1
        if not all(isinstance(r, dict) for r in parsed["regions"]):
            return -1
        return 2 if len(parsed["regions"]) >= 17 else (1 if len(parsed["regions"]) > 0 else 0)
    if fname == "models_subsidy_matrix.json":
        if not isinstance(parsed, list):
            return -1
        if not all(isinstance(m, dict) for m in parsed):
            return -1
        return 2 if len(parsed) >= 15 else (1 if len(parsed) > 0 else -1)
    if isinstance(parsed, dict):
        return 2 if len(parsed) > 0 else -1
    if isinstance(parsed, list):
        return 2 if len(parsed) > 0 else -1
    return -1


def auto_heal_mirrored_parity(repo_root: Optional[Union[str, Path]] = None) -> List[str]:
    """Scan all canonical mirrored JSON datasets across data/, src/data/, public/data/ and heal any disparities.

    Ensures 100% bitwise parity and schema consistency across:
    - ev_subsidy_data.json
    - subsidy_depletion_data.json
    - models_subsidy_matrix.json
    - daily_reports.json
    - ev_recall_database.json
    - ev_reliability_trends.json
    - ev_depreciation_data.json
    """
    from tracker.atomic_writer import FileLock, durable_fsync, get_lock_path

    if repo_root is not None:
        raw_repo_str = str(repo_root).strip()
        if "\x00" in raw_repo_str:
            logger.warning("Auto-heal parity aborted due to invalid repo_root containing null byte.")
            return []
        root = Path(raw_repo_str) if raw_repo_str else _find_repo_root()
    else:
        root = _find_repo_root()
    if not root.is_dir():
        logger.warning("Auto-heal parity skipped: repo_root %s is not an existing directory.", root)
        return []
    if not (root / "ev-stealth-web").is_dir() and (root / "src" / "data").is_dir():
        raw_dirs = [
            root / "data",
            root / "src" / "data",
            root / "public" / "data",
        ]
    else:
        raw_dirs = [
            root / "data",
            root / "ev-stealth-web" / "src" / "data",
            root / "ev-stealth-web" / "public" / "data",
        ]
    web_data = root / "ev-stealth-web" / "data"
    if web_data.is_dir():
        raw_dirs.append(web_data)
    root_public = root / "public" / "data"
    if root_public.is_dir():
        raw_dirs.append(root_public)

    active_dirs: List[Path] = []
    seen_dirs: Set[str] = set()
    for d in raw_dirs:
        try:
            d_key = str(d.resolve())
        except (OSError, RuntimeError):
            d_key = str(d.absolute())
        if d_key not in seen_dirs:
            seen_dirs.add(d_key)
            active_dirs.append(d)

    target_files = [
        "ev_subsidy_data.json",
        "subsidy_depletion_data.json",
        "models_subsidy_matrix.json",
        "daily_reports.json",
        "ev_recall_database.json",
        "ev_reliability_trends.json",
        "ev_depreciation_data.json",
    ]

    repaired: List[str] = []
    with FileLock(get_lock_path(root / ".parity_heal"), timeout=15.0, stale_timeout=60.0) as lock:
        if not getattr(lock, "acquired", True):
            logger.warning("Auto-heal parity skipped: failed to acquire lock.")
            return []
        for fname in target_files:
            candidate_fps = [d / fname for d in active_dirs]
            canonical_file_locks = sorted({str(get_lock_path(fp)) for fp in candidate_fps})
            with contextlib.ExitStack() as file_lock_stack:
                locks_ok = True
                for flp in canonical_file_locks:
                    flk = file_lock_stack.enter_context(
                        FileLock(flp, timeout=15.0, stale_timeout=60.0, fail_on_timeout=False)
                    )
                    if not getattr(flk, "acquired", True):
                        logger.warning("Auto-heal parity skipped %s: failed to acquire lock %s.", fname, flp)
                        locks_ok = False
                        break
                if not locks_ok:
                    continue

                best_cand: Optional[Tuple[int, float, Path, str, bytes, os.stat_result]] = None
                hashes: Dict[Path, str] = {}
                for fp in candidate_fps:
                    if _is_leaf_symlink(fp):
                        logger.warning("Auto-heal parity skipping symlink candidate: %s", fp)
                        continue
                    if fp.is_file():
                        try:
                            content, fp_stat = _read_regular_file_bytes(fp)
                            if fp_stat.st_size <= 0:
                                continue
                            parsed = json.loads(
                                content.decode("utf-8-sig"),
                                parse_constant=_reject_json_constant,
                            )
                            h = hashlib.sha256(content).hexdigest()
                            hashes[fp] = h
                            priority = _mirrored_candidate_priority(fname, parsed)
                            if priority < 0:
                                continue
                            score = (priority, fp_stat.st_mtime)
                            if best_cand is None or score > (best_cand[0], best_cand[1]):
                                best_cand = (score[0], score[1], fp, h, content, fp_stat)
                        except Exception:
                            pass

                if best_cand is not None:
                    auth_path, auth_hash, auth_bytes, auth_stat = best_cand[2], best_cand[3], best_cand[4], best_cand[5]
                    for fp in candidate_fps:
                        d = fp.parent
                        if _is_leaf_symlink(fp):
                            logger.warning("Auto-heal parity skipping symlink target: %s", fp)
                            continue
                        if fp.exists() and not fp.is_file():
                            logger.warning("Auto-heal parity skipping non-regular target: %s", fp)
                            continue
                        if not fp.exists() or hashes.get(fp) != auth_hash:
                            temp_name: Optional[str] = None
                            try:
                                d.mkdir(parents=True, exist_ok=True)
                                with tempfile.NamedTemporaryFile("wb", dir=str(d), delete=False, prefix=f".tmp_heal_{fname}_") as tf:
                                    temp_name = tf.name
                                    tf.write(auth_bytes)
                                    tf.flush()
                                    durable_fsync(tf.fileno())
                                try:
                                    os.chmod(temp_name, 0o644)
                                except OSError:
                                    pass
                                os.replace(temp_name, fp)
                                temp_name = None
                                if auth_stat is not None:
                                    try:
                                        os.utime(fp, (auth_stat.st_atime, auth_stat.st_mtime))
                                    except OSError:
                                        pass
                                dir_fd = -1
                                try:
                                    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                                    dir_fd = os.open(str(d), dir_flags)
                                    durable_fsync(dir_fd)
                                except OSError:
                                    pass
                                finally:
                                    if dir_fd >= 0:
                                        try:
                                            os.close(dir_fd)
                                        except OSError:
                                            pass
                                repaired.append(f"{fname} -> {fp}")
                                logger.info("Auto-healed mirror parity for %s in %s", fname, d)
                            except Exception as e:
                                logger.warning("Failed to auto-heal %s in %s: %s", fname, d, e)
                            finally:
                                if temp_name and os.path.exists(temp_name):
                                    try:
                                        os.unlink(temp_name)
                                    except OSError:
                                        pass
    return repaired


def setup_logging(verbose: bool = False) -> None:
    """Configure structured logging."""
    log_level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_arguments(args: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI flags and parameters."""
    parser = argparse.ArgumentParser(
        description="Autonomous Nationwide EV Subsidy Depletion Tracker"
    )
    parser.add_argument(
        "--version",
        action="version",
        version="%(prog)s 2.0.0 (EV Subsidy Depletion Tracker)",
    )
    parser.add_argument(
        "--output",
        "--out",
        "-o",
        type=str,
        default=str(DEFAULT_PRIMARY_OUTPUT),
        help="Primary output path for the generated subsidy JSON dataset.",
    )
    parser.add_argument(
        "--format",
        "-f",
        choices=["text", "json", "summary", "briefing", "markdown", "md"],
        default="text",
        help="Output format for stdout summary/briefing (text, json, markdown). Default: text.",
    )
    parser.add_argument(
        "--sync-web",
        action="store_true",
        help="Synchronize output files directly into ev-stealth-web/src/data/.",
    )
    web_dir_env = (os.getenv("EV_TRACKER_WEB_DIR") or "").strip() or (os.getenv("EV_WEB_DIR") or "").strip()
    parser.add_argument(
        "--web-dir",
        type=str,
        default=web_dir_env if web_dir_env else None,
        help="Custom web directory to sync data files into (overrides default ev-stealth-web/src/data/ or EV_TRACKER_WEB_DIR).",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable detailed debug logging.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Calculate metrics and output executive summary without saving to disk.",
    )
    parser.add_argument(
        "--mock-network",
        action="store_true",
        help="Simulate remote network failure to force resilient baseline fallback.",
    )
    endpoint_env = (os.getenv("EV_SUBSIDY_API_ENDPOINT") or "").strip() or None
    parser.add_argument(
        "--endpoint",
        type=str,
        default=endpoint_env,
        help="Custom URL for remote subsidy API/scraper endpoint.",
    )
    parser.add_argument(
        "--validate-cache",
        dest="validate_cache",
        action="store_true",
        default=True,
        help="Validate cached payload structure and integrity (default: True).",
    )
    parser.add_argument(
        "--no-validate-cache",
        dest="validate_cache",
        action="store_false",
        help="Disable cache schema and region validation.",
    )
    parser.add_argument(
        "--quarantine-corrupted",
        dest="quarantine_corrupted",
        action="store_true",
        default=True,
        help="Quarantine corrupted cache files if encountered (default: True).",
    )
    parser.add_argument(
        "--no-quarantine-corrupted",
        dest="quarantine_corrupted",
        action="store_false",
        help="Disable automatic quarantine of corrupted cache files.",
    )
    parser.add_argument(
        "--sync-defects",
        dest="sync_defects",
        action="store_true",
        default=None,
        help="Synchronize defect reports alongside subsidy data.",
    )
    parser.add_argument(
        "--no-sync-defects",
        dest="sync_defects",
        action="store_false",
        help="Disable defect reports synchronization.",
    )
    parsed = parser.parse_args(args)

    # Sanitize and defend against empty string, null bytes, or bare directory output paths
    if parsed.output is not None:
        raw_out_str = str(parsed.output).strip()
        if "\x00" in raw_out_str:
            parser.error("--output path cannot contain null bytes")
        if not raw_out_str or raw_out_str == ".":
            parsed.output = DEFAULT_PRIMARY_OUTPUT
        else:
            cand_out = Path(raw_out_str)
            if cand_out.is_dir() or raw_out_str.endswith(("/", "\\")):
                parsed.output = cand_out / "ev_subsidy_data.json"
            else:
                parsed.output = cand_out
    else:
        parsed.output = DEFAULT_PRIMARY_OUTPUT

    # Sanitize custom web directory argument
    if parsed.web_dir is not None:
        raw_web_str = str(parsed.web_dir).strip()
        if "\x00" in raw_web_str:
            parser.error("--web-dir path cannot contain null bytes")
        if not raw_web_str or raw_web_str == ".":
            parsed.web_dir = None
        else:
            w_candidate = Path(raw_web_str)
            if (w_candidate / "src" / "data").is_dir():
                parsed.web_dir = w_candidate / "src" / "data"
            else:
                parsed.web_dir = w_candidate

    # Sanitize endpoint URL
    if parsed.endpoint is not None:
        raw_ep = parsed.endpoint.strip()
        parsed.endpoint = raw_ep if raw_ep else None

    return parsed


parse_args = parse_arguments


def main(argv: Optional[List[str]] = None) -> int:
    """Main CLI entrypoint execution loop."""
    setup_signal_handlers()
    try:
        args = parse_arguments(argv)
        setup_logging(args.verbose)

        logger.info("Initializing Autonomous EV Subsidy Tracker...")
        logger.info("Configuration: dry_run=%s, sync_web=%s, output=%s", args.dry_run, args.sync_web, args.output)
        effective_quarantine = bool(getattr(args, "quarantine_corrupted", True) and not args.dry_run)
        tracker = SubsidyTracker(
            endpoint_url=args.endpoint,
            timeout_seconds=5.0,
            cache_fallback_path=args.output,
            validate_cache=args.validate_cache,
            quarantine_corrupted=effective_quarantine,
        )

        payload, fallback_used = tracker.execute_tracking_cycle(
            mock_network_failure=args.mock_network,
            validate_cache=args.validate_cache,
            quarantine_corrupted=effective_quarantine,
        )

        if not payload or not getattr(payload, "regions", None) or len(payload.regions) < 17:
            logger.warning(
                "Cache payload incomplete (%d regions). Safe baseline fallback guaranteed.",
                len(payload.regions) if (payload and getattr(payload, "regions", None)) else 0,
            )
            from tracker.subsidy_baseline import build_initial_baseline
            payload = build_initial_baseline()
            for idx, r in enumerate(payload.regions):
                payload.regions[idx] = tracker.update_region_metrics(r)
            payload.nationwide_summary = tracker.compute_nationwide_summary(payload.regions)
            payload.metadata.generated_at = datetime.now(timezone.utc).isoformat()
            fallback_used = True

        if not args.dry_run:
            destinations: List[Path] = [args.output]

            # If writing to default primary output or when syncing with standard filename, also create mirror subsidy_depletion_data.json
            try:
                is_default_output = (args.output.resolve() == DEFAULT_PRIMARY_OUTPUT.resolve())
            except (OSError, RuntimeError):
                is_default_output = (args.output == DEFAULT_PRIMARY_OUTPUT)

            if is_default_output:
                destinations.append(MIRROR_PRIMARY_OUTPUT)
            elif args.output.name == "ev_subsidy_data.json":
                destinations.append(args.output.parent / "subsidy_depletion_data.json")
            elif args.output.name == "subsidy_depletion_data.json":
                destinations.append(args.output.parent / "ev_subsidy_data.json")

            # Check if bidirectional automatic synchronization applies:
            # If both root data/ and web src/data/ exist in the tree, and the output is targeting
            # the default or repository data directories, automatically synchronize to both locations
            # even if --sync-web was omitted.
            root_data_dir: Optional[Path] = None
            if (_CURRENT_DIR / "data").exists():
                root_data_dir = _CURRENT_DIR / "data"
            elif (_CURRENT_DIR.parent / "data").exists():
                root_data_dir = _CURRENT_DIR.parent / "data"

            web_data_dir: Optional[Path] = None
            if (_CURRENT_DIR / "ev-stealth-web" / "src" / "data").exists():
                web_data_dir = _CURRENT_DIR / "ev-stealth-web" / "src" / "data"
            elif (_CURRENT_DIR / "src" / "data").exists():
                web_data_dir = _CURRENT_DIR / "src" / "data"

            both_data_dirs_exist = (
                root_data_dir is not None
                and root_data_dir.is_dir()
                and web_data_dir is not None
                and web_data_dir.is_dir()
            )

            is_default_or_repo_target = False
            try:
                resolved_output = args.output.resolve()
                repo_target_dirs: List[Path] = []
                if root_data_dir and root_data_dir.exists():
                    repo_target_dirs.append(root_data_dir.resolve())
                if web_data_dir and web_data_dir.exists():
                    repo_target_dirs.append(web_data_dir.resolve())

                known_targets: Set[Path] = {
                    DEFAULT_PRIMARY_OUTPUT.resolve(),
                    DEFAULT_WEB_OUTPUT.resolve(),
                    MIRROR_PRIMARY_OUTPUT.resolve(),
                    MIRROR_WEB_OUTPUT.resolve(),
                }
                for ext in EXTERNAL_SYNC_TARGETS:
                    try:
                        known_targets.add(ext.resolve())
                    except Exception:
                        pass

                if resolved_output in known_targets:
                    is_default_or_repo_target = True
                elif resolved_output.parent in repo_target_dirs:
                    is_default_or_repo_target = True
            except Exception:
                is_default_or_repo_target = (args.output == DEFAULT_PRIMARY_OUTPUT)

            auto_bidirectional = both_data_dirs_exist and is_default_or_repo_target

            if args.sync_web or auto_bidirectional:
                if args.web_dir:
                    web_dir = Path(args.web_dir)
                    destinations.append(web_dir / "ev_subsidy_data.json")
                    destinations.append(web_dir / "subsidy_depletion_data.json")
                    if is_default_or_repo_target:
                        destinations.append(DEFAULT_PRIMARY_OUTPUT)
                        destinations.append(MIRROR_PRIMARY_OUTPUT)
                        destinations.extend(EXTERNAL_SYNC_TARGETS)
                else:
                    destinations.append(DEFAULT_WEB_OUTPUT)
                    destinations.append(MIRROR_WEB_OUTPUT)
                    destinations.append(DEFAULT_PRIMARY_OUTPUT)
                    destinations.append(MIRROR_PRIMARY_OUTPUT)
                    destinations.extend(EXTERNAL_SYNC_TARGETS)

            from tracker.atomic_writer import FileLock, _resolve_leaf_target, cleanup_stale_lock_files

            # Deduplicate destinations while preserving order (without dereferencing leaf symlinks)
            unique_destinations: List[Path] = []
            seen_paths: Set[str] = set()
            for dst in destinations:
                try:
                    resolved_str = str(_resolve_leaf_target(dst))
                except (OSError, RuntimeError, ValueError):
                    resolved_str = str(dst.absolute())
                if resolved_str not in seen_paths:
                    seen_paths.add(resolved_str)
                    unique_destinations.append(dst)

            subsidy_lock_path = args.output.parent / ".subsidy_sync.lock"
            if args.output.parent.is_dir():
                cleanup_stale_lock_files(args.output.parent, max_age_seconds=3600.0)
            with FileLock(subsidy_lock_path) as lock:
                if not getattr(lock, "acquired", True):
                    logger.warning("Failed to acquire subsidy sync lock %s; aborting write.", subsidy_lock_path)
                    return 1
                logger.info("Saving subsidy datasets to %d target path(s)...", len(unique_destinations))
                written_paths = tracker.save_payload(payload, unique_destinations)
                for wp in written_paths:
                    logger.info("  ✓ Successfully written: %s", wp)

            # Synchronize defect reports alongside subsidy data when syncing web or auto-bidirectional
            is_repo_web_target = (args.web_dir is None) or _is_project_data_dir(Path(args.web_dir), _CURRENT_DIR)
            if args.sync_web or auto_bidirectional or (args.sync_defects is True):
                if getattr(args, "sync_defects", None) is not False:
                    isolated_root = (
                        args.output.parent
                        if (not is_default_or_repo_target and (not is_repo_web_target or not args.sync_web))
                        else None
                    )
                    isolated_web = (
                        args.web_dir
                        if args.web_dir is not None
                        else (args.output.parent if (not is_default_or_repo_target and not args.sync_web) else None)
                    )
                    sync_defect_reports(
                        web_dir=isolated_web,
                        dry_run=False,
                        run_crawler=bool(args.sync_defects is True),
                        quarantine_corrupted=getattr(args, "quarantine_corrupted", True),
                        root_dir=isolated_root,
                    )

            if (args.sync_web and is_repo_web_target) or auto_bidirectional:
                healed = auto_heal_mirrored_parity(_find_repo_root())
                if healed:
                    logger.info("Auto-healed %d dataset parity disparities across mirrors: %s", len(healed), healed)
        else:
            logger.info("Dry-run requested: skipping file persistence.")
            both_exist = (
                ((_CURRENT_DIR / "data").is_dir() or (_CURRENT_DIR.parent / "data").is_dir())
                and ((_CURRENT_DIR / "ev-stealth-web" / "src" / "data").is_dir() or (_CURRENT_DIR / "src" / "data").is_dir())
            )
            try:
                is_target = (args.output.resolve() == DEFAULT_PRIMARY_OUTPUT.resolve()) or (args.output == DEFAULT_PRIMARY_OUTPUT)
            except Exception:
                is_target = (args.output == DEFAULT_PRIMARY_OUTPUT)
            auto_bidirectional = both_exist and is_target
            if args.sync_web or auto_bidirectional or (args.sync_defects is True):
                if getattr(args, "sync_defects", None) is not False:
                    sync_defect_reports(
                        web_dir=args.web_dir,
                        dry_run=True,
                        run_crawler=False,
                        quarantine_corrupted=getattr(args, "quarantine_corrupted", True),
                    )

        # Print output to stdout according to --format
        if args.format == "json":
            from tracker.atomic_writer import _json_default, sanitize_nan_inf
            clean_payload = sanitize_nan_inf(payload.to_dict())
            print(json.dumps(clean_payload, indent=2, ensure_ascii=False, allow_nan=False, default=_json_default))
        elif args.format in ("markdown", "md"):
            briefing = tracker.generate_briefing(payload, fallback_used=fallback_used)
            print("\n" + briefing + "\n")
        else:
            briefing = tracker.generate_briefing(payload, fallback_used=fallback_used)
            print("\n" + briefing + "\n")

        logger.info("Subsidy tracking pipeline finished successfully.")
        return 0

    except KeyboardInterrupt:
        logger.warning("Subsidy tracker pipeline cancelled by user.")
        return 1
    except SystemExit as se:
        if se.code is None:
            return 0
        return se.code if isinstance(se.code, int) and not isinstance(se.code, bool) else 1
    except Exception as exc:
        logger.exception("Fatal error in subsidy tracker pipeline: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
