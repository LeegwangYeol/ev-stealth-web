#!/usr/bin/env python3
"""
Master CLI Entrypoint & Daily Scraper Pipeline Runner.

Orchestrates Korean EV community crawlers (BobaeDream, DCInside),
contextual defect filtering, and daily structured JSON report synchronization
to Next.js admin reporting dashboard.

Authoritative specifications:
- /Users/a7890/src/my-e-car/.agents/orchestrator_daily_monitor/PROJECT.md § Interface Contracts
- /Users/a7890/src/my-e-car/.agents/spec_miner_nlp_workflow/specifications.md § 3
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import errno
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import sys
import tempfile
import threading
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

# Ensure bot and project roots are present in sys.path
CURRENT_DIR = Path(__file__).resolve().parent
POSSIBLE_ROOTS = [
    CURRENT_DIR,
    CURRENT_DIR.parent,
    CURRENT_DIR / "ev-stealth-web",
    CURRENT_DIR.parent / "ev-stealth-web",
    CURRENT_DIR.parent / "ev_daily_monitor_bot",
    CURRENT_DIR.parent / "my-e-car",
]
for root_path in reversed(POSSIBLE_ROOTS):
    if root_path.exists():
        if str(root_path) in sys.path:
            sys.path.remove(str(root_path))
        sys.path.insert(0, str(root_path))

# Dynamic imports with fallback aliases
from crawlers.bobaedream import BobaeDreamCrawler
from crawlers.dcinside import DCInsideCrawler
from models.complaint import ComplaintRecord, RawPost
try:
    from models.defect_report import DefectReport
except ImportError:
    DefectReport = ComplaintRecord  # type: ignore

from utils.http_client import SafeHttpClient
from utils.json_writer import (
    DEFAULT_OUTPUT_PATH,
    _safe_float,
    format_daily_report_payload,
    read_daily_reports,
    write_daily_reports,
)

try:
    from filters.defect_classifier import DefectClassifier as DefectFilter
except ImportError:
    try:
        from filters.defect_filter import ContextualDefectFilter as DefectFilter
    except ImportError:
        from filters.defect_filter import DefectFilter  # type: ignore

logger = logging.getLogger("ScraperRunner")

_SHUTDOWN_REQUESTED = False


def _signal_handler(signum: int, frame: Any) -> None:
    """Handle termination signals by setting shutdown flag and raising exception for graceful unwind."""
    global _SHUTDOWN_REQUESTED
    _SHUTDOWN_REQUESTED = True
    sig_name = signal.Signals(signum).name if hasattr(signal, "Signals") else f"signal {signum}"
    logger.warning(f"Received termination {sig_name}. Halting scraper pipeline gracefully...")
    if signum == signal.SIGINT:
        raise KeyboardInterrupt(f"Scraper runner interrupted by {sig_name}")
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
    """Locate canonical repository root directory resilient to symlinks and nested execution."""
    candidates = [
        CURRENT_DIR,
        CURRENT_DIR.parent,
        CURRENT_DIR.parent.parent,
        Path.cwd(),
        Path.cwd().parent,
    ]
    for c in candidates:
        if (c / "data").is_dir() and (c / "ev-stealth-web").is_dir():
            return c.resolve()
    for c in candidates:
        if (c / "data").is_dir() and (
            (c / "run_scraper.py").is_file()
            or (c / "run_tracker.py").is_file()
        ):
            return c.resolve()
    if CURRENT_DIR.name == "ev-stealth-web":
        return CURRENT_DIR.parent.resolve()
    return CURRENT_DIR.resolve()


REPO_ROOT = _find_repo_root()


def _resolve_web_reports_path(custom_web_dir: Optional[Union[str, Path]] = None) -> Path:
    if custom_web_dir is not None:
        raw_web = str(custom_web_dir).strip()
        if "\x00" in raw_web:
            raise ValueError("web_dir path cannot contain null bytes")
        if raw_web and raw_web != ".":
            w_cand = Path(raw_web)
            if (w_cand / "src" / "data").is_dir():
                return w_cand / "src" / "data" / "daily_reports.json"
            return w_cand / "daily_reports.json"
    else:
        env_dir = (
            os.getenv("EV_SCRAPER_WEB_DIR")
            or os.getenv("EV_TRACKER_WEB_DIR")
            or os.getenv("EV_WEB_DIR")
            or ""
        ).strip()
        if "\x00" in env_dir:
            raise ValueError("web_dir environment variable cannot contain null bytes")
        if env_dir and env_dir != ".":
            env_cand = Path(env_dir)
            if (env_cand / "src" / "data").is_dir():
                return env_cand / "src" / "data" / "daily_reports.json"
            return env_cand / "daily_reports.json"
    candidates = [
        REPO_ROOT / "ev-stealth-web" / "src" / "data" / "daily_reports.json",
        REPO_ROOT / "src" / "data" / "daily_reports.json",
        CURRENT_DIR / "ev-stealth-web" / "src" / "data" / "daily_reports.json",
        CURRENT_DIR / "src" / "data" / "daily_reports.json",
        CURRENT_DIR.parent / "ev-stealth-web" / "src" / "data" / "daily_reports.json",
        CURRENT_DIR.parent / "src" / "my-e-car" / "ev-stealth-web" / "src" / "data" / "daily_reports.json",
    ]
    for c in candidates:
        if c.parent.exists():
            return c.resolve()
    return candidates[0].resolve()


def _resolve_public_reports_path(custom_web_dir: Optional[Union[str, Path]] = None) -> Path:
    """Resolve repository public data/daily_reports.json path for Triple Mirror Parity."""
    candidates = [
        REPO_ROOT / "ev-stealth-web" / "public" / "data" / "daily_reports.json",
        REPO_ROOT / "public" / "data" / "daily_reports.json",
        CURRENT_DIR / "ev-stealth-web" / "public" / "data" / "daily_reports.json",
        CURRENT_DIR / "public" / "data" / "daily_reports.json",
        CURRENT_DIR.parent / "ev-stealth-web" / "public" / "data" / "daily_reports.json",
        CURRENT_DIR.parent / "src" / "my-e-car" / "ev-stealth-web" / "public" / "data" / "daily_reports.json",
    ]
    if custom_web_dir:
        raw_web = str(custom_web_dir).strip()
        if "\x00" in raw_web:
            raise ValueError("web_dir path cannot contain null bytes")
        if raw_web and raw_web != ".":
            w_path = Path(raw_web)
            candidates.insert(0, w_path / "public" / "data" / "daily_reports.json")
            candidates.insert(1, w_path.parent / "public" / "data" / "daily_reports.json")
            candidates.insert(2, w_path.parent.parent / "public" / "data" / "daily_reports.json")
    for c in candidates:
        if c.parent.exists():
            return c.resolve()
    return candidates[0].resolve()


def _resolve_root_reports_path() -> Path:
    """Resolve repository root data/daily_reports.json path."""
    candidates = [
        REPO_ROOT / "data" / "daily_reports.json",
        CURRENT_DIR / "data" / "daily_reports.json",
        CURRENT_DIR.parent / "data" / "daily_reports.json",
        CURRENT_DIR.parent.parent / "data" / "daily_reports.json",
    ]
    for c in candidates:
        if c.parent.exists():
            return c.resolve()
    return candidates[0].resolve()


def _open_regular_file_nofollow(path: Union[str, Path], binary: bool = True) -> Tuple[Any, os.stat_result]:
    """Open an existing regular file without following leaf symlinks."""
    from tracker.atomic_writer import _resolve_leaf_target

    raw_p = Path(path)
    if os.path.islink(raw_p):
        raise OSError(errno.ELOOP, f"Refusing to follow symlink path: {raw_p}")
    leaf_p = _resolve_leaf_target(raw_p)
    if os.path.islink(leaf_p):
        raise OSError(errno.ELOOP, f"Refusing to follow symlink path: {leaf_p}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    if binary and hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(str(leaf_p), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, f"Path is not a regular file: {leaf_p}")
        mode = "rb" if binary else "r"
        f_obj = os.fdopen(fd, mode) if binary else os.fdopen(fd, mode, encoding="utf-8-sig")
        fd = -1
        return f_obj, st
    finally:
        if fd != -1:
            try:
                os.close(fd)
            except OSError:
                pass


def _atomic_copy_file(src_path: Union[str, Path], dest_path: Union[str, Path]) -> str:
    """Atomically copy a file to dest_path using FileLock + tempfile + os.replace."""
    from tracker.atomic_writer import FileLock, _resolve_leaf_target, get_lock_path

    if "\x00" in str(src_path) or "\x00" in str(dest_path):
        raise ValueError("File path cannot contain null bytes")
    raw_src = Path(src_path)
    if os.path.islink(raw_src):
        raise OSError(errno.ELOOP, f"Refusing to follow symlink source path: {raw_src}")
    src_leaf = _resolve_leaf_target(raw_src)
    if os.path.islink(src_leaf):
        raise OSError(errno.ELOOP, f"Refusing to follow symlink source path: {src_leaf}")

    raw_dest = Path(dest_path)
    if os.path.islink(raw_dest):
        raise OSError(errno.ELOOP, f"Refusing to follow symlink target path: {raw_dest}")
    dest = _resolve_leaf_target(raw_dest)
    if os.path.islink(dest):
        raise OSError(errno.ELOOP, f"Refusing to follow symlink target path: {dest}")
    if dest.is_dir():
        raise IsADirectoryError(f"Target path is an existing directory: {dest}")
    try:
        if src_leaf == dest and dest.is_file():
            return str(dest)
    except OSError:
        pass
    dest.parent.mkdir(parents=True, exist_ok=True)
    lock_file = get_lock_path(dest)
    temp_name = None
    with FileLock(lock_file) as lock:
        if not getattr(lock, "acquired", True):
            raise TimeoutError(f"Failed to acquire lock for {dest}: {lock_file}")
        if os.path.islink(dest):
            raise OSError(errno.ELOOP, f"Refusing to follow symlink target path: {dest}")
        try:
            with contextlib.ExitStack() as stack:
                sf, src_stat = _open_regular_file_nofollow(src_leaf, binary=True)
                stack.enter_context(sf)
                with tempfile.NamedTemporaryFile("wb", dir=str(dest.parent), delete=False, prefix=".tmp_sync_") as tf:
                    temp_name = tf.name
                    shutil.copyfileobj(sf, tf)
                    tf.flush()
                    os.fsync(tf.fileno())
            try:
                os.chmod(temp_name, 0o644)
            except OSError:
                pass
            os.replace(temp_name, dest)
            temp_name = None
            try:
                os.utime(dest, (src_stat.st_atime, src_stat.st_mtime))
            except OSError:
                pass
            if os.name != "nt":
                dir_flags = os.O_RDONLY
                if hasattr(os, "O_DIRECTORY"):
                    dir_flags |= os.O_DIRECTORY
                try:
                    dir_fd = os.open(str(dest.parent), dir_flags)
                    try:
                        os.fsync(dir_fd)
                    finally:
                        os.close(dir_fd)
                except OSError:
                    pass
            return str(dest)
        finally:
            if temp_name and os.path.exists(temp_name):
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass


def _reject_json_constant(constant: str) -> Any:
    """Reject non-standard JSON constants (NaN, Infinity, -Infinity)."""
    raise ValueError(f"Non-standard JSON constant: {constant}")


def _is_valid_daily_report(path: Union[str, Path]) -> bool:
    """Validate that path points to an uncorrupted daily reports JSON file with 'reports' list."""
    try:
        f, st = _open_regular_file_nofollow(path, binary=False)
        with f:
            if st.st_size == 0:
                return False
            d = json.load(f, parse_constant=_reject_json_constant)
        return (
            isinstance(d, dict)
            and "reports" in d
            and isinstance(d["reports"], list)
            and all(isinstance(r, dict) for r in d["reports"])
        )
    except Exception:
        return False


_TARGET_DATE_RE = re.compile(r"^(\d{4})[./\-](\d{1,2})[./\-](\d{1,2})$")


WEB_DATA_DAILY_REPORTS_PATH = str(_resolve_web_reports_path())


def configure_logging(verbose: bool = False) -> None:
    """Configure stdout logging with proper timestamps and levels."""
    log_level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        force=True,
    )


def parse_target_date(date_str: Optional[str]) -> Optional[str]:
    """Parse and normalize target date CLI argument to ISO-8601 string.

    Accepts:
    - YYYY-MM-DD, YYYY.MM.DD, YYYY/MM/DD
    - Full ISO-8601 strings (e.g. 2026-11-04T00:00:00Z)
    Raises argparse.ArgumentTypeError on malformed date string.
    """
    if not date_str:
        return None
    val = str(date_str).strip()
    if not val:
        return None

    m_simple = _TARGET_DATE_RE.match(val)
    if m_simple:
        y, m, d = int(m_simple.group(1)), int(m_simple.group(2)), int(m_simple.group(3))
        try:
            dt = datetime.datetime(y, m, d, 0, 0, 0, tzinfo=datetime.timezone.utc)
            return dt.isoformat()
        except ValueError as e:
            raise argparse.ArgumentTypeError(f"Invalid calendar date '{val}': {e}")

    clean_iso = val[:-1] + "+00:00" if val.endswith(("Z", "z")) else val
    try:
        dt = datetime.datetime.fromisoformat(clean_iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.isoformat()
    except Exception:
        raise argparse.ArgumentTypeError(
            f"Invalid target date '{val}'. Expected YYYY-MM-DD or ISO-8601 string."
        )


def create_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser adhering to PROJECT.md and specifications.md."""
    parser = argparse.ArgumentParser(
        prog="run_scraper",
        description="Master CLI entrypoint for Daily EV Defect Scraper & NLP Classification Pipeline.",
    )
    parser.add_argument(
        "--sources",
        "--source",
        "-m",
        "--mode",
        dest="sources",
        default="all",
        help="Target community sources to harvest (all, bobaedream, dcinside).",
    )
    parser.add_argument(
        "--limit",
        "-l",
        type=int,
        default=20,
        help="Maximum posts to crawl per community board/gallery (default: 20, minimum: 1).",
    )
    parser.add_argument(
        "--target-date",
        "--date",
        dest="target_date",
        type=parse_target_date,
        default=None,
        help="Target publication or report date (YYYY-MM-DD or ISO-8601).",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=str,
        default=None,
        help="Target file path for daily reports JSON.",
    )
    parser.add_argument(
        "--output-path",
        type=str,
        dest="output_path",
        default=None,
        help="Alias for --output path.",
    )
    parser.add_argument(
        "--sync-web",
        "-s",
        action="store_true",
        default=False,
        help=f"Directly write daily report JSON to Next.js admin data directory ({WEB_DATA_DAILY_REPORTS_PATH}).",
    )
    web_dir_env = (
        os.getenv("EV_SCRAPER_WEB_DIR")
        or os.getenv("EV_TRACKER_WEB_DIR")
        or os.getenv("EV_WEB_DIR")
        or ""
    ).strip()
    parser.add_argument(
        "--web-dir",
        type=str,
        default=web_dir_env if web_dir_env else None,
        help="Custom web directory to sync data files into (overrides default ev-stealth-web/src/data/ or EV_SCRAPER_WEB_DIR).",
    )
    parser.add_argument(
        "--cache-fallback",
        action="store_true",
        dest="cache_fallback",
        default=True,
        help="Enable fallback to cached harvest posts and baseline when remote community sources are unreachable.",
    )
    parser.add_argument(
        "--no-cache-fallback",
        dest="cache_fallback",
        action="store_false",
        help="Disable fallback to cached harvest posts.",
    )
    parser.add_argument(
        "--dry-run",
        "-d",
        action="store_true",
        default=False,
        help="Execute crawling and classification in memory without writing reports to disk.",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        default=False,
        help="Enable detailed DEBUG logging.",
    )
    return parser


class ScraperPipeline:
    """Orchestrates community crawlers, NLP defect classification, and report publishing."""

    def __init__(
        self,
        bobae_crawler: Optional[BobaeDreamCrawler] = None,
        dc_crawler: Optional[DCInsideCrawler] = None,
        defect_filter: Optional[Any] = None,
        client: Optional[SafeHttpClient] = None,
        connect_timeout: float = 5.0,
        read_timeout: float = 15.0,
        enable_cache: bool = True,
        cache_fallback: bool = False,
        cache_dir: Optional[Union[str, Path]] = None,
    ):
        try:
            if isinstance(connect_timeout, bool) or connect_timeout is None:
                self.connect_timeout = 5.0
            else:
                val_conn = float(connect_timeout)
                self.connect_timeout = val_conn if (math.isfinite(val_conn) and val_conn > 0) else 5.0
        except (ValueError, TypeError):
            self.connect_timeout = 5.0
        try:
            if isinstance(read_timeout, bool) or read_timeout is None:
                self.read_timeout = 15.0
            else:
                val_read = float(read_timeout)
                self.read_timeout = val_read if (math.isfinite(val_read) and val_read > 0) else 15.0
        except (ValueError, TypeError):
            self.read_timeout = 15.0
        self.enable_cache = enable_cache
        self.cache_fallback = cache_fallback
        raw_cache_dir = str(cache_dir).strip() if cache_dir is not None else ""
        if "\x00" in raw_cache_dir:
            raise ValueError("cache_dir path cannot contain null bytes")
        self._custom_cache_dir = Path(raw_cache_dir) if raw_cache_dir else None
        self.client = client or SafeHttpClient(
            min_delay=1.0,
            max_delay=2.5,
            enable_jitter=True,
            connect_timeout=self.connect_timeout,
            read_timeout=self.read_timeout,
            enable_cache=self.enable_cache,
            cache_fallback=self.cache_fallback,
            cache_dir=str(self._custom_cache_dir) if self._custom_cache_dir else None,
        )
        self.bobae_crawler = bobae_crawler or BobaeDreamCrawler(
            client=self.client,
            connect_timeout=self.connect_timeout,
            read_timeout=self.read_timeout,
            enable_cache=self.enable_cache,
            cache_fallback=self.cache_fallback,
        )
        self.dc_crawler = dc_crawler or DCInsideCrawler(
            client=self.client,
            connect_timeout=self.connect_timeout,
            read_timeout=self.read_timeout,
            enable_cache=self.enable_cache,
            cache_fallback=self.cache_fallback,
        )
        self.defect_filter = defect_filter or DefectFilter()

    def close(self) -> None:
        """Release shared HTTP client and crawler session resources."""
        if hasattr(self.bobae_crawler, "close"):
            try:
                self.bobae_crawler.close()
            except Exception:
                pass
        if hasattr(self.dc_crawler, "close"):
            try:
                self.dc_crawler.close()
            except Exception:
                pass
        if hasattr(self.client, "close"):
            try:
                self.client.close()
            except Exception:
                pass

    def __enter__(self) -> "ScraperPipeline":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        self.close()
        return False

    @staticmethod
    def _post_dedup_key(post: Any) -> Optional[str]:
        if isinstance(post, dict):
            raw_url = post.get("url") or post.get("post_url")
            if raw_url is not None and str(raw_url).strip():
                return f"url:{str(raw_url).strip()}"
            raw_pid = post.get("post_id")
            if raw_pid is None or not str(raw_pid).strip():
                raw_pid = post.get("id")
            if raw_pid is not None and str(raw_pid).strip():
                scope = str(post.get("board_code") or post.get("gallery_id") or "").strip()
                return f"id:{scope}:{str(raw_pid).strip()}"
            return None
        raw_url = getattr(post, "url", None) or getattr(post, "post_url", None)
        if raw_url is not None and str(raw_url).strip():
            return f"url:{str(raw_url).strip()}"
        raw_pid = getattr(post, "post_id", None)
        if raw_pid is None or not str(raw_pid).strip():
            raw_pid = getattr(post, "id", None)
        if raw_pid is not None and str(raw_pid).strip():
            scope = str(getattr(post, "board_code", None) or getattr(post, "gallery_id", None) or "").strip()
            return f"id:{scope}:{str(raw_pid).strip()}"
        return None

    @classmethod
    def _extend_unique_posts(
        cls,
        target: List[Dict[str, Any]],
        new_posts: Optional[Iterable[Any]],
        seen_keys: Set[str],
    ) -> None:
        if not new_posts:
            return
        for post in new_posts:
            key = cls._post_dedup_key(post)
            if key is not None:
                if key in seen_keys:
                    continue
                seen_keys.add(key)
            target.append(post)

    def harvest_bobaedream(self, limit: int) -> List[Dict[str, Any]]:
        """Harvest recent EV discussions from BobaeDream boards."""
        posts: List[Dict[str, Any]] = []
        seen_keys: Set[str] = set()
        target_boards = ["national", "electric", "import"]

        for board in target_boards:
            if _SHUTDOWN_REQUESTED:
                logger.warning("Shutdown requested. Halting BobaeDream crawl.")
                break
            remaining = limit - len(posts)
            if remaining <= 0:
                break
            try:
                logger.info(f"Crawling BobaeDream board '{board}' (limit={remaining})...")
                board_posts = self.bobae_crawler.crawl_board(board, pages=1, limit=remaining)
                if board_posts:
                    self._extend_unique_posts(posts, board_posts, seen_keys)
                if len(posts) >= limit:
                    break
            except Exception as e:
                logger.warning(f"Error while crawling BobaeDream board '{board}': {e}")

        # If board crawl returned few or no posts, fallback to EV keyword search
        if not _SHUTDOWN_REQUESTED and len(posts) < limit:
            remaining = limit - len(posts)
            try:
                logger.info(f"Searching BobaeDream for '전기차' (remaining limit={remaining})...")
                search_posts = self.bobae_crawler.crawl_posts_by_keyword("전기차", boards=["national", "electric", "import"], limit=remaining)
                if search_posts:
                    self._extend_unique_posts(posts, search_posts, seen_keys)
            except Exception as e:
                logger.warning(f"Error while searching BobaeDream: {e}")

        return posts[:limit]

    def harvest_dcinside(self, limit: int) -> List[Dict[str, Any]]:
        """Harvest recent EV discussions from DCInside galleries."""
        posts: List[Dict[str, Any]] = []
        seen_keys: Set[str] = set()
        target_galleries = ["car_new1", "electriccar", "tesla", "ioniq", "byd"]

        for gall in target_galleries:
            if _SHUTDOWN_REQUESTED:
                logger.warning("Shutdown requested. Halting DCInside crawl.")
                break
            remaining = limit - len(posts)
            if remaining <= 0:
                break
            try:
                logger.info(f"Crawling DCInside gallery '{gall}' (limit={remaining})...")
                gall_posts = self.dc_crawler.crawl_gallery(gall, pages=1, limit=remaining)
                if gall_posts:
                    self._extend_unique_posts(posts, gall_posts, seen_keys)
                if len(posts) >= limit:
                    break
            except Exception as e:
                logger.warning(f"Error while crawling DCInside gallery '{gall}': {e}")

        # Fallback to EV search if gallery listings yielded fewer posts
        if not _SHUTDOWN_REQUESTED and len(posts) < limit:
            remaining = limit - len(posts)
            try:
                logger.info(f"Searching DCInside for '전기차' (remaining limit={remaining})...")
                search_posts = self.dc_crawler.crawl_posts_by_keyword("전기차", galleries=["car_new1", "electriccar", "tesla", "ioniq", "byd"], limit=remaining)
                if search_posts:
                    self._extend_unique_posts(posts, search_posts, seen_keys)
            except Exception as e:
                logger.warning(f"Error while searching DCInside: {e}")

        return posts[:limit]

    def harvest(self, source_choice: Any, limit: Any = 20) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        """Harvest raw post dictionaries based on selected source mode."""
        # Support comma-separated strings (e.g. "bobaedream,dcinside"), lists, aliases
        if isinstance(source_choice, (list, tuple, set)):
            raw_sources = [str(s).lower().strip() for s in source_choice]
        else:
            raw_sources = [s.strip().lower() for s in str(source_choice or "all").split(",") if s.strip()]

        selected_sources: Set[str] = set()
        for s in raw_sources:
            if s in ("all", "*"):
                selected_sources.update(["bobaedream", "dcinside"])
            elif s in ("bobaedream", "bobae", "b"):
                selected_sources.add("bobaedream")
            elif s in ("dcinside", "dc", "d"):
                selected_sources.add("dcinside")
            else:
                logger.warning(f"Unknown source '{s}', falling back to 'all'")
                selected_sources.update(["bobaedream", "dcinside"])
        if not selected_sources:
            selected_sources.update(["bobaedream", "dcinside"])

        try:
            if isinstance(limit, bool):
                clamped_limit = 20
            else:
                clamped_limit = min(500, max(1, int(limit)))
        except (ValueError, TypeError, OverflowError):
            clamped_limit = 20

        raw_posts: List[Dict[str, Any]] = []
        stats: Dict[str, int] = {"bobaedream": 0, "dcinside": 0}

        if "bobaedream" in selected_sources:
            if _SHUTDOWN_REQUESTED:
                logger.warning("Shutdown requested. Skipping BobaeDream harvest.")
            else:
                try:
                    bobae_posts = self.harvest_bobaedream(limit=clamped_limit)
                    raw_posts.extend(bobae_posts)
                    stats["bobaedream"] = len(bobae_posts)
                except Exception as e:
                    logger.warning(f"BobaeDream crawler encountered an unhandled error: {e}")

        if "dcinside" in selected_sources:
            if _SHUTDOWN_REQUESTED:
                logger.warning("Shutdown requested. Skipping DCInside harvest.")
            else:
                try:
                    dc_posts = self.harvest_dcinside(limit=clamped_limit)
                    raw_posts.extend(dc_posts)
                    stats["dcinside"] = len(dc_posts)
                except Exception as e:
                    logger.warning(f"DCInside crawler encountered an unhandled error: {e}")

        if len(raw_posts) > 0:
            self._save_harvest_cache(raw_posts)
        elif self.cache_fallback:
            cached_posts = self._load_harvest_cache()
            if cached_posts:
                logger.warning(
                    f"Harvest yielded 0 posts from remote sources (unreachable or 5xx). "
                    f"Falling back to {len(cached_posts)} cached posts from previous harvest."
                )
                valid_cached = [p for p in cached_posts if isinstance(p, dict)]
                filtered = [
                    p for p in valid_cached
                    if str(p.get("platform") or p.get("source") or "").strip().lower() in selected_sources
                ]
                if not filtered:
                    seed_posts = self._load_seed_fallback()
                    filtered = [
                        p for p in seed_posts
                        if isinstance(p, dict)
                        and str(p.get("platform") or p.get("source") or "").strip().lower() in selected_sources
                    ]
                raw_posts = filtered[:clamped_limit]
                stats["bobaedream"] = sum(
                    1 for p in raw_posts if str(p.get("platform") or p.get("source") or "").strip().lower() == "bobaedream"
                )
                stats["dcinside"] = sum(
                    1 for p in raw_posts if str(p.get("platform") or p.get("source") or "").strip().lower() == "dcinside"
                )

        return raw_posts, stats

    def _get_harvest_cache_path(self) -> Path:
        if self._custom_cache_dir:
            cache_dir = Path(self._custom_cache_dir)
        else:
            cache_dir = REPO_ROOT / "data" / ".cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        return cache_dir / "harvest_posts_cache.json"

    def _save_harvest_cache(self, posts: List[Dict[str, Any]]) -> None:
        if not posts or not self.enable_cache:
            return
        temp_file: Optional[Path] = None
        try:
            from tracker.atomic_writer import _json_default, _resolve_leaf_target, sanitize_nan_inf

            cache_file = self._get_harvest_cache_path()
            if os.path.islink(cache_file):
                raise OSError(errno.ELOOP, f"Refusing to follow symlink harvest cache path: {cache_file}")
            leaf_cache = _resolve_leaf_target(cache_file)
            if os.path.islink(leaf_cache):
                raise OSError(errno.ELOOP, f"Refusing to follow symlink harvest cache path: {leaf_cache}")
            clean_posts = sanitize_nan_inf(posts)
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=str(leaf_cache.parent),
                delete=False,
                prefix=".tmp_harvest_",
                suffix=".json",
            ) as f:
                temp_file = Path(f.name)
                json.dump(clean_posts, f, ensure_ascii=False, allow_nan=False, default=_json_default)
                f.flush()
                os.fsync(f.fileno())
            try:
                os.chmod(temp_file, 0o644)
            except OSError:
                pass
            os.replace(temp_file, leaf_cache)
            temp_file = None
            if os.name != "nt":
                dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                dir_fd = -1
                try:
                    dir_fd = os.open(str(leaf_cache.parent), dir_flags)
                    os.fsync(dir_fd)
                except OSError:
                    pass
                finally:
                    if dir_fd >= 0:
                        try:
                            os.close(dir_fd)
                        except OSError:
                            pass
        except Exception as e:
            logger.debug(f"Failed to save harvest cache: {e}")
        finally:
            if temp_file is not None and temp_file.exists():
                try:
                    temp_file.unlink()
                except OSError:
                    pass

    def _load_seed_fallback(self) -> List[Dict[str, Any]]:
        """Load fallback records from seed datasets in data/ if live harvest is unavailable."""
        seed_posts: List[Dict[str, Any]] = []
        seed_filenames = [
            "raw_bobae_emerging.json",
            "raw_dcinside_emerging.json",
            "raw_blind_emerging.json",
            "raw_cafe_emerging.json",
            "compiled_complaints.json",
        ]
        search_dirs = [
            REPO_ROOT / "data",
            CURRENT_DIR / "data",
            CURRENT_DIR.parent / "data",
        ]
        seen_ids: Set[str] = set()
        for s_dir in search_dirs:
            if not s_dir.is_dir():
                continue
            for s_name in seed_filenames:
                s_file = s_dir / s_name
                if s_file.is_file() and not os.path.islink(s_file):
                    try:
                        f, _ = _open_regular_file_nofollow(s_file, binary=False)
                        with f:
                            data = json.load(f, parse_constant=_reject_json_constant)
                        if isinstance(data, list):
                            for item in data:
                                if isinstance(item, dict):
                                    raw_id = item.get("id")
                                    if raw_id is None:
                                        raw_id = item.get("post_id")
                                    pid = str(raw_id) if raw_id is not None else ""
                                    if pid and pid in seen_ids:
                                        continue
                                    if pid:
                                        seen_ids.add(pid)
                                    norm_item = dict(item)
                                    if "post_title" in norm_item and "title" not in norm_item:
                                        norm_item["title"] = norm_item["post_title"]
                                    if "post_url" in norm_item and "url" not in norm_item:
                                        norm_item["url"] = norm_item["post_url"]
                                    if "raw_quote" in norm_item and "content" not in norm_item:
                                        norm_item["content"] = norm_item["raw_quote"]
                                    seed_posts.append(norm_item)
                    except Exception as e:
                        logger.debug(f"Failed reading seed file {s_file}: {e}")
            if seed_posts:
                break
        return seed_posts

    def _load_harvest_cache(self) -> List[Dict[str, Any]]:
        if not self.enable_cache:
            return []
        try:
            cache_file = self._get_harvest_cache_path()
            if cache_file.is_file() and not os.path.islink(cache_file):
                f, _ = _open_regular_file_nofollow(cache_file, binary=False)
                with f:
                    data = json.load(f, parse_constant=_reject_json_constant)
                if isinstance(data, list) and len(data) > 0:
                    return data
        except Exception as e:
            logger.debug(f"Failed to load harvest cache: {e}")
        if self.cache_fallback:
            return self._load_seed_fallback()
        return []

    def filter_defects(self, raw_post_dicts: Optional[Iterable[Any]]) -> List[ComplaintRecord]:
        """Classify raw post dictionaries through 4-stage DefectFilter."""
        defects: List[ComplaintRecord] = []
        if not raw_post_dicts:
            return defects

        for p_dict in raw_post_dicts:
            if p_dict is None:
                continue
            try:
                raw_post = RawPost.from_dict(p_dict)
                complaint = self.defect_filter.process_post(raw_post)
                if complaint.is_authentic_defect:
                    defects.append(complaint)
            except Exception as e:
                post_id_val = "unknown"
                if isinstance(p_dict, dict):
                    post_id_val = str(p_dict.get("post_id") or p_dict.get("id") or "unknown")
                elif hasattr(p_dict, "post_id"):
                    post_id_val = str(getattr(p_dict, "post_id") or "unknown")
                elif hasattr(p_dict, "id"):
                    post_id_val = str(getattr(p_dict, "id") or "unknown")
                logger.warning(f"Failed to process post {post_id_val}: {e}")
        return defects

    def run(
        self,
        sources: str = "all",
        limit: int = 20,
        output_path: Optional[str] = None,
        sync_web: bool = False,
        dry_run: bool = False,
        verbose: bool = False,
        web_dir: Optional[Union[str, Path]] = None,
        target_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute end-to-end harvest, filter, and report publishing pipeline."""
        configure_logging(verbose)
        try:
            if isinstance(limit, bool):
                clamped_limit = 20
            else:
                clamped_limit = max(1, int(limit))
        except (ValueError, TypeError, OverflowError):
            clamped_limit = 20

        logger.info(
            f"Starting scraper pipeline: sources={sources}, limit={clamped_limit}, "
            f"sync_web={sync_web}, dry_run={dry_run}, target_date={target_date}"
        )

        # 1. Harvest raw posts
        raw_posts, harvest_stats = self.harvest(source_choice=sources, limit=clamped_limit)
        total_scraped = len(raw_posts)
        logger.info(
            f"Harvest complete. Total scraped: {total_scraped} "
            f"(BobaeDream: {harvest_stats.get('bobaedream', 0)}, DCInside: {harvest_stats.get('dcinside', 0)})"
        )

        # 2. Filter & classify defect complaints
        defect_complaints = self.filter_defects(raw_posts)
        logger.info(
            f"NLP classification complete. Authentic defects identified: {len(defect_complaints)} / {total_scraped}"
        )

        # 3. Determine output file targets
        target_paths: List[str] = []
        raw_out_str = str(output_path).strip() if output_path is not None else ""
        if "\x00" in raw_out_str:
            raise ValueError("output_path cannot contain null bytes")
        custom_out = raw_out_str if raw_out_str and raw_out_str != "." else None

        if custom_out:
            custom_p = Path(custom_out)
            if custom_p.is_dir() or custom_out.endswith(("/", "\\")):
                custom_out = str(custom_p / "daily_reports.json")
            target_paths.append(os.path.abspath(custom_out))
        is_custom_web_dir = False
        if sync_web:
            effective_web_dir: Optional[Union[str, Path]] = web_dir
            if effective_web_dir is not None and "\x00" in str(effective_web_dir):
                raise ValueError("web_dir cannot contain null bytes")
            if effective_web_dir is None:
                env_web = (
                    os.getenv("EV_SCRAPER_WEB_DIR")
                    or os.getenv("EV_TRACKER_WEB_DIR")
                    or os.getenv("EV_WEB_DIR")
                    or ""
                ).strip()
                if env_web and env_web != ".":
                    effective_web_dir = env_web
            elif str(effective_web_dir).strip() in ("", "."):
                effective_web_dir = ""

            resolved_web_path = _resolve_web_reports_path(effective_web_dir)
            target_paths.append(os.path.abspath(str(resolved_web_path)))

            if effective_web_dir is not None and str(effective_web_dir).strip() not in ("", "."):
                try:
                    w_res = Path(str(effective_web_dir).strip()).resolve()
                    project_web_candidates = {
                        (REPO_ROOT / "ev-stealth-web").resolve(),
                        (REPO_ROOT / "ev-stealth-web" / "src" / "data").resolve(),
                        (REPO_ROOT / "src" / "data").resolve(),
                        (CURRENT_DIR / "src" / "data").resolve(),
                        CURRENT_DIR.resolve(),
                    }
                    is_custom_web_dir = w_res not in project_web_candidates
                except (OSError, RuntimeError):
                    is_custom_web_dir = True

            if is_custom_web_dir:
                w_base = Path(str(effective_web_dir).strip())
                pub_candidates = [w_base / "public" / "data" / "daily_reports.json"]
                if w_base.name in ("src", "data"):
                    pub_candidates.append(w_base.parent / "public" / "data" / "daily_reports.json")
                if w_base.name == "data" and w_base.parent.name == "src":
                    pub_candidates.append(w_base.parent.parent / "public" / "data" / "daily_reports.json")
                for pub_cand in pub_candidates:
                    if pub_cand.parent.exists():
                        target_paths.append(os.path.abspath(str(pub_cand)))
            else:
                resolved_public_path = _resolve_public_reports_path(effective_web_dir)
                target_paths.append(os.path.abspath(str(resolved_public_path)))
                resolved_root_path = _resolve_root_reports_path()
                target_paths.append(os.path.abspath(str(resolved_root_path)))
                if (REPO_ROOT / "ev-stealth-web" / "data").is_dir():
                    target_paths.append(os.path.abspath(str(REPO_ROOT / "ev-stealth-web" / "data" / "daily_reports.json")))
                if (REPO_ROOT / "public" / "data").is_dir():
                    target_paths.append(os.path.abspath(str(REPO_ROOT / "public" / "data" / "daily_reports.json")))
        if not target_paths:
            target_paths.append(os.path.abspath(DEFAULT_OUTPUT_PATH))

        from tracker.atomic_writer import _resolve_leaf_target

        # Deduplicate paths by parent-resolved leaf target while preserving order
        unique_paths: List[str] = []
        seen_resolved_paths: Set[str] = set()
        for path_str in target_paths:
            try:
                res_key = str(_resolve_leaf_target(Path(path_str)))
            except (OSError, RuntimeError, ValueError):
                res_key = path_str
            if res_key not in seen_resolved_paths:
                seen_resolved_paths.add(res_key)
                unique_paths.append(path_str)

        # Normal write mode with graceful degradation and bitwise parity replication
        now_iso = target_date or datetime.datetime.now(datetime.timezone.utc).isoformat()

        # 4. Handle persistence or dry-run
        results_summary: Dict[str, Any] = {
            "total_scraped": total_scraped,
            "total_filtered_defects": len(defect_complaints),
            "harvest_stats": harvest_stats,
            "target_paths": unique_paths,
            "dry_run": dry_run,
            "written_paths": [],
            "preserved_paths": [],
            "target_date": now_iso,
        }

        if dry_run:
            logger.info(
                f"[DRY-RUN] Processed {total_scraped} raw posts; "
                f"{len(defect_complaints)} authentic defects identified. "
                f"Skipping disk write for targets: {unique_paths}."
            )
            return results_summary
        primary_written: Optional[str] = None
        merged_complaints: Optional[List[Union[ComplaintRecord, Dict[str, Any]]]] = None
        merged_total_scraped = total_scraped

        from tracker.atomic_writer import FileLock, _resolve_leaf_target, get_lock_path

        def _is_under_repo(cand_p: Path, repo_root_p: Path) -> bool:
            try:
                c_res = cand_p.resolve()
                r_res = repo_root_p.resolve()
                return c_res == r_res or r_res in c_res.parents
            except (OSError, RuntimeError):
                return False

        is_isolated_custom_out = bool(custom_out) and not _is_under_repo(Path(custom_out), REPO_ROOT)
        mirror_inspect_paths: List[str] = list(unique_paths)
        seen_inspect_keys: Set[str] = set()
        for mp in mirror_inspect_paths:
            try:
                seen_inspect_keys.add(str(_resolve_leaf_target(mp)))
            except (OSError, RuntimeError):
                seen_inspect_keys.add(mp)

        if not is_custom_web_dir:
            repo_mirror_candidates = [
                _resolve_web_reports_path(web_dir),
                _resolve_root_reports_path(),
                _resolve_public_reports_path(web_dir),
                REPO_ROOT / "ev-stealth-web" / "data" / "daily_reports.json",
                REPO_ROOT / "public" / "data" / "daily_reports.json",
                Path(DEFAULT_OUTPUT_PATH),
            ]
            for bc in repo_mirror_candidates:
                try:
                    bc_path = bc if isinstance(bc, Path) else Path(bc)
                    if is_isolated_custom_out and _is_under_repo(bc_path, REPO_ROOT):
                        continue
                    bp_res = str(_resolve_leaf_target(bc_path))
                    if bp_res not in seen_inspect_keys:
                        seen_inspect_keys.add(bp_res)
                        mirror_inspect_paths.append(bp_res)
                except (OSError, RuntimeError):
                    pass

        canonical_lock_paths = sorted(
            {str(get_lock_path(p)) for p in mirror_inspect_paths}
        )
        with contextlib.ExitStack() as lock_stack:
            for lp in canonical_lock_paths:
                lk = lock_stack.enter_context(FileLock(lp))
                if not getattr(lk, "acquired", True):
                    raise TimeoutError(f"Failed to acquire pipeline publish lock: {lp}")

            if len(defect_complaints) > 0:
                active_inspect_paths = (
                    list(unique_paths)
                    if (custom_out or (sync_web and is_custom_web_dir))
                    else mirror_inspect_paths
                )
                valid_mirror_snapshots: List[Tuple[int, float, List[Dict[str, Any]], int]] = []
                for idx, cand_p in enumerate(active_inspect_paths):
                    cand_path = Path(cand_p)
                    if os.path.islink(cand_path) or os.path.islink(_resolve_leaf_target(cand_path)):
                        continue
                    if not cand_path.exists() or cand_path.is_dir():
                        continue
                    if not _is_valid_daily_report(cand_p):
                        if idx == 0:
                            read_daily_reports(cand_p, quarantine_corrupted=True)
                        continue
                    existing_data = read_daily_reports(cand_p, quarantine_corrupted=False)
                    if not isinstance(existing_data, dict):
                        continue
                    raw_reps = existing_data.get("reports")
                    if not isinstance(raw_reps, list):
                        continue
                    reps = [r for r in raw_reps if isinstance(r, dict)]
                    try:
                        mtime = cand_path.stat().st_mtime
                    except OSError:
                        mtime = 0.0
                    stats_d = existing_data.get("statistics")
                    if isinstance(stats_d, dict) and stats_d.get("total_scraped") is not None:
                        ex_ts = int(max(0, _safe_float(stats_d.get("total_scraped"), len(reps))))
                    else:
                        ex_ts = len(reps)
                    valid_mirror_snapshots.append((len(reps), mtime, reps, ex_ts))

                valid_mirror_snapshots.sort(key=lambda item: (item[0], item[1]), reverse=True)
                unioned_existing_reports: List[Dict[str, Any]] = []
                seen_hist_ids: Set[str] = set()
                seen_hist_urls: Set[str] = set()
                max_existing_total = 0

                def _hist_dedup_key(raw_key: Any) -> Optional[str]:
                    if raw_key is None or isinstance(raw_key, bool):
                        return None
                    if isinstance(raw_key, str):
                        s_key = raw_key.strip()
                        return s_key if s_key else None
                    if isinstance(raw_key, float):
                        return str(raw_key) if math.isfinite(raw_key) else None
                    if isinstance(raw_key, int):
                        return str(raw_key)
                    try:
                        hash(raw_key)
                        return str(raw_key)
                    except TypeError:
                        return None

                for _, _, reps, ex_ts in valid_mirror_snapshots:
                    if ex_ts > max_existing_total:
                        max_existing_total = ex_ts
                    for er in reps:
                        eid = _hist_dedup_key(er.get("id"))
                        eurl = _hist_dedup_key(er.get("url"))
                        if (eid and eid in seen_hist_ids) or (eurl and eurl in seen_hist_urls):
                            continue
                        if eid:
                            seen_hist_ids.add(eid)
                        if eurl:
                            seen_hist_urls.add(eurl)
                        unioned_existing_reports.append(er)

                merged_complaints = list(defect_complaints) + unioned_existing_reports
                merged_total_scraped = max(max_existing_total, len(unioned_existing_reports)) + total_scraped

            # If scrape produced 0 defects, check if an existing authentic mirror file already exists
            existing_mirror: Optional[str] = None
            existing_mirror_nonempty: bool = False
            existing_mirror_hash: Optional[str] = None
            if len(defect_complaints) == 0:
                def _inspect_daily_report(path_cand: str) -> Tuple[bool, int, float, Optional[str]]:
                    try:
                        f, st = _open_regular_file_nofollow(path_cand, binary=True)
                        with f:
                            if st.st_size == 0:
                                return (False, 0, 0.0, None)
                            raw_bytes = f.read()
                        d = json.loads(raw_bytes.decode("utf-8-sig"), parse_constant=_reject_json_constant)
                        if (
                            isinstance(d, dict)
                            and "reports" in d
                            and isinstance(d["reports"], list)
                            and all(isinstance(r, dict) for r in d["reports"])
                        ):
                            return (True, len(d["reports"]), st.st_mtime, hashlib.sha256(raw_bytes).hexdigest())
                    except Exception:
                        pass
                    return (False, 0, 0.0, None)

                candidate_mirror_paths: List[str] = list(unique_paths) if is_custom_web_dir else mirror_inspect_paths
                best_nonempty_score: Optional[Tuple[int, float]] = None
                best_empty_mtime: Optional[float] = None
                first_empty_valid: Optional[str] = None
                first_empty_hash: Optional[str] = None
                for cand_p in candidate_mirror_paths:
                    is_valid, rep_count, cand_mtime, cand_hash = _inspect_daily_report(cand_p)
                    if is_valid:
                        if rep_count > 0:
                            score = (rep_count, cand_mtime)
                            if best_nonempty_score is None or score > best_nonempty_score:
                                best_nonempty_score = score
                                existing_mirror = cand_p
                                existing_mirror_nonempty = True
                                existing_mirror_hash = cand_hash
                        else:
                            if best_empty_mtime is None or cand_mtime > best_empty_mtime:
                                best_empty_mtime = cand_mtime
                                first_empty_valid = cand_p
                                first_empty_hash = cand_hash
                if existing_mirror is None:
                    existing_mirror = first_empty_valid
                    existing_mirror_hash = first_empty_hash

            for out_path in unique_paths:
                try:
                    if len(defect_complaints) > 0:
                        if primary_written is None:
                            written_path = write_daily_reports(
                                complaints=merged_complaints if merged_complaints is not None else defect_complaints,
                                output_path=out_path,
                                total_scraped=merged_total_scraped,
                                generated_at=now_iso,
                                merge_existing=False,
                            )
                            primary_written = written_path
                        else:
                            _atomic_copy_file(primary_written, out_path)
                            written_path = out_path
                        results_summary["written_paths"].append(written_path)
                        logger.info(f"Successfully published daily reports to: {written_path}")
                    else:
                        # Graceful degradation: maintain parity with existing non-empty mirror if available
                        if existing_mirror is not None and existing_mirror_nonempty:
                            out_valid, out_count, _, out_hash = _inspect_daily_report(out_path)
                            if out_valid and out_count > 0 and out_hash == existing_mirror_hash:
                                logger.warning(
                                    f"Scrape produced 0 authentic defects. Preserving existing reports at {out_path}."
                                )
                                results_summary["preserved_paths"].append(out_path)
                            else:
                                logger.warning(
                                    f"Scrape produced 0 authentic defects and {out_path} is missing, empty, or stale. "
                                    f"Replicating authentic contents from existing mirror at {existing_mirror}."
                                )
                                _atomic_copy_file(existing_mirror, out_path)
                                results_summary["written_paths"].append(out_path)
                        elif _is_valid_daily_report(out_path):
                            logger.warning(
                                f"Scrape produced 0 authentic defects. Preserving existing reports at {out_path}."
                            )
                            results_summary["preserved_paths"].append(out_path)
                        elif existing_mirror is not None:
                            logger.warning(
                                f"Scrape produced 0 authentic defects and {out_path} is missing or invalid. "
                                f"Replicating contents from existing mirror at {existing_mirror}."
                            )
                            _atomic_copy_file(existing_mirror, out_path)
                            results_summary["written_paths"].append(out_path)
                        else:
                            logger.warning(
                                f"Scrape produced 0 authentic defects and {out_path} does not exist. "
                                f"Initializing empty daily reports payload."
                            )
                            if primary_written is None:
                                written_path = write_daily_reports(
                                    complaints=[],
                                    output_path=out_path,
                                    total_scraped=total_scraped,
                                    generated_at=now_iso,
                                )
                                primary_written = written_path
                            else:
                                _atomic_copy_file(primary_written, out_path)
                                written_path = out_path
                            results_summary["written_paths"].append(written_path)
                except Exception as e:
                    logger.error(f"Failed to write daily reports to {out_path}: {e}")
                    raise

        return results_summary


def main(argv: Optional[List[str]] = None) -> int:
    """CLI runner main entrypoint returning standard process exit codes."""
    verbose = False
    setup_signal_handlers()
    try:
        parser = create_parser()
        args = parser.parse_args(argv)
        verbose = args.verbose

        # Sanitize --web-dir
        if args.web_dir is not None:
            raw_web = str(args.web_dir).strip()
            if "\x00" in raw_web:
                parser.error("--web-dir path cannot contain null bytes")
            args.web_dir = Path(raw_web) if raw_web and raw_web != "." else ""

        # Determine desired output path and sanitize directory inputs
        for out_flag in (args.output, args.output_path):
            if isinstance(out_flag, str) and "\x00" in out_flag:
                parser.error("--output path cannot contain null bytes")
        raw_out = next(
            (val.strip() for val in (args.output, args.output_path) if isinstance(val, str) and val.strip()),
            "",
        )
        output_dest = raw_out if raw_out and raw_out != "." else None
        if output_dest:
            dest_p = Path(output_dest)
            if dest_p.is_dir() or output_dest.endswith(("/", "\\")):
                output_dest = str(dest_p / "daily_reports.json")

        with ScraperPipeline(
            cache_fallback=getattr(args, "cache_fallback", True),
        ) as pipeline:
            summary = pipeline.run(
                sources=args.sources,
                limit=args.limit,
                output_path=output_dest,
                sync_web=args.sync_web,
                dry_run=args.dry_run,
                verbose=args.verbose,
                web_dir=args.web_dir,
                target_date=args.target_date,
            )
        if summary.get("total_scraped", 0) == 0:
            logger.warning("Scraping completed with 0 posts harvested across sources (network outage or empty boards). Exiting gracefully.")
            return 0
        return 0
    except KeyboardInterrupt:
        logger.warning("Scraper runner cancelled by user.")
        return 1
    except SystemExit as se:
        if se.code is None:
            return 0
        return se.code if isinstance(se.code, int) and not isinstance(se.code, bool) else 1
    except Exception as exc:
        logger.error(f"Fatal error during scraper execution: {exc}", exc_info=verbose)
        return 1


if __name__ == "__main__":
    sys.exit(main())
