#!/usr/bin/env python3
"""
scripts/sync_defect_reports.py - Defect Reports Synchronization and Deduplication Engine.

Provides transactional, crash-durable, bidirectional synchronization of community
defect reports (daily_reports.json) across:
- ev-stealth-web/src/data/daily_reports.json
- ev-stealth-web/data/daily_reports.json
- data/daily_reports.json
- public/data/daily_reports.json (and web mirror)

Key Capabilities:
1. Reliable Deduplication:
   - Primary matching by report ID.
   - Secondary matching by canonical URL / post_url.
   - Fallback matching by composite key: (source, vehicle_model, date, normalized_title).
   - Rich record merging: unions slang tags, merges DSI breakdown scores, retains latest metadata.
2. Robust Advisory Locking:
   - Advisory file lock on .sync_defect_reports.lock with configurable acquisition timeout.
   - Automatic stale lock detection, dead-PID validation, and unheld lock cleanup.
3. TypeScript Strict Type Parity:
   - Conforms strictly to DailyReportData and DefectReportItem interfaces in src/types/reports.ts.
   - Automatic recalculation of statistics (total_filtered_defects, avg_negativity_score,
     critical_defect_count, top_model, top_platform) and top_defect_categories.
4. POSIX Atomic File Replacement:
   - Writes via NamedTemporaryFile, fsync, atomic rename (os.replace), and parent directory fsync.
   - Bitwise SHA-256 and mtime parity preservation across all mirrored datasets.
"""

from __future__ import annotations

import argparse
from collections import Counter
import contextlib
from datetime import datetime, timezone
import errno
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Set, Tuple, Union

# Base logging
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] [sync_defect_reports] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("sync_defect_reports")

# Adaptive repository root resolution
def find_repo_root() -> Path:
    """Resolve the root directory containing data/ and ev-stealth-web/."""
    candidates = [
        Path(__file__).resolve().parent.parent.parent,
        Path(__file__).resolve().parent.parent,
        Path.cwd(),
        Path.cwd().parent,
    ]
    for cand in candidates:
        if (cand / "ev-stealth-web").is_dir() and (cand / "data").is_dir():
            return cand
    for cand in candidates:
        if (cand / "src" / "data").is_dir():
            return cand.parent if cand.name == "ev-stealth-web" else cand
    return Path(__file__).resolve().parent.parent.parent

REPO_ROOT = find_repo_root()
WEB_ROOT = REPO_ROOT / "ev-stealth-web" if (REPO_ROOT / "ev-stealth-web").is_dir() else REPO_ROOT

# Ensure tracker modules can be imported (keep local WEB_ROOT / package root highest priority)
_LOCAL_PKG_ROOT = Path(__file__).resolve().parent.parent
for sys_dir in (str(REPO_ROOT), str(WEB_ROOT), str(_LOCAL_PKG_ROOT)):
    if sys_dir not in sys.path:
        sys.path.insert(0, sys_dir)
if str(_LOCAL_PKG_ROOT) in sys.path:
    sys.path.remove(str(_LOCAL_PKG_ROOT))
sys.path.insert(0, str(_LOCAL_PKG_ROOT))

try:
    from tracker.atomic_writer import (
        FileLock,
        _resolve_leaf_target,
        cleanup_stale_lock_files,
        durable_fsync,
        get_lock_path,
        is_corrupted_or_quarantined_filename,
        quarantine_corrupted_file,
    )
except ImportError:
    # Standalone fallback if tracker is not in python path
    FileLock = None  # type: ignore
    cleanup_stale_lock_files = None  # type: ignore
    durable_fsync = os.fsync  # type: ignore
    is_corrupted_or_quarantined_filename = lambda p: False  # type: ignore
    quarantine_corrupted_file = lambda p: p  # type: ignore

    def _resolve_leaf_target(target_path: Union[str, Path]) -> Path:
        """Resolve parent directory symlinks without dereferencing a leaf file symlink."""
        p = Path(target_path)
        if not p.name or p.name in (".", ".."):
            return p.resolve()
        return p.parent.resolve() / p.name

    def get_lock_path(target_path: Union[str, Path]) -> Path:
        """Return a deterministic temporary lock file path for a target file path."""
        dest = _resolve_leaf_target(target_path)
        digest = hashlib.sha256(str(dest).encode("utf-8")).hexdigest()[:16]
        return Path(tempfile.gettempdir()) / f".ev_atomic_{digest}.lock"

DEFAULT_LOCK_TIMEOUT = 15.0
DEFAULT_STALE_TIMEOUT = 60.0
LOCK_FILE_NAME = ".sync_defect_reports.lock"

# Standard defect categories recognized in src/types/reports.ts
VALID_DEFECT_CATEGORIES = {
    "BATTERY_CHARGING",
    "DRIVING_POWERTRAIN",
    "BUILD_QUALITY",
    "SOFTWARE_ELECTRONICS",
    "SERVICE_REPAIR_COST",
    "COLD_WEATHER",
}

VALID_SEVERITIES = {
    "CRITICAL",
    "HIGH",
    "WARNING",
    "MEDIUM",
    "CAUTION",
    "LOW",
    "INFO",
}

try:
    from models.complaint import normalize_category as _model_normalize_category
except ImportError:
    _model_normalize_category = None  # type: ignore

_SCRAPER_CATEGORY_ALIASES: Dict[str, str] = {
    "PARKING": "BUILD_QUALITY",
    "RAIN_DRIVING": "DRIVING_POWERTRAIN",
    "HILL_CLIMBING": "DRIVING_POWERTRAIN",
    "REPAIR_AS": "SERVICE_REPAIR_COST",
    "COLD_WEATHER": "COLD_WEATHER",
    "COLD": "COLD_WEATHER",
    "저온/동절기": "COLD_WEATHER",
    "저온": "COLD_WEATHER",
    "동절기": "COLD_WEATHER",
}


def _normalize_defect_category_code(raw_val: Any) -> str:
    """Resolve canonical DefectCategoryCode from canonical keys, scraper names, or Korean aliases."""
    raw_str = _first_non_empty_str(raw_val)
    if not raw_str:
        return "BUILD_QUALITY"
    upper_str = raw_str.upper()
    if upper_str in VALID_DEFECT_CATEGORIES:
        return upper_str
    if upper_str in _SCRAPER_CATEGORY_ALIASES:
        return _SCRAPER_CATEGORY_ALIASES[upper_str]
    if raw_str in _SCRAPER_CATEGORY_ALIASES:
        return _SCRAPER_CATEGORY_ALIASES[raw_str]
    if _model_normalize_category is not None:
        mapped = _model_normalize_category(raw_str, default="BUILD_QUALITY")
        if mapped in VALID_DEFECT_CATEGORIES:
            return mapped
    return "BUILD_QUALITY"


# =============================================================================
# DEDUPLICATION & COMPOSITE KEY GENERATION
# =============================================================================

def _safe_finite_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    """Convert value to a finite float, rejecting bool, None, NaN, and Infinity."""
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
        if not math.isfinite(num):
            return default
        return 0.0 if num == 0.0 else num
    except (ValueError, TypeError):
        return default


def _first_non_empty_str(*values: Any, default: str = "") -> str:
    """Return the first stripped non-empty string representation, or default."""
    for val in values:
        if val is not None:
            s = str(val).strip()
            if s:
                return s
    return default


def normalize_text_for_key(text: Optional[str]) -> str:
    """Normalize text string by trimming, lowercasing, and collapsing whitespace."""
    if not text:
        return ""
    # Collapse multiple whitespaces and remove non-alphanumeric punctuation for stable matching
    s = str(text).strip().lower()
    return re.sub(r"\s+", " ", s)


def normalize_url_for_key(url: Optional[str]) -> str:
    """Normalize URL by stripping protocol prefix, hash anchors, and trailing slashes."""
    if not url:
        return ""
    u = str(url).strip()
    u = u.split("#")[0]
    u = re.sub(r"^https?://(www\.)?", "", u, flags=re.IGNORECASE)
    return u.rstrip("/")


def build_composite_key(report: Dict[str, Any]) -> str:
    """Construct a deterministic composite key for a defect report item.
    
    Uses platform/source, vehicle model, normalized date, and cleaned title.
    """
    source = normalize_text_for_key(report.get("source") or report.get("platform") or "unknown")
    model = normalize_text_for_key(report.get("vehicle_model") or report.get("target_vehicle") or "general")
    date_val = str(report.get("date") or report.get("created_at") or "")[:10]
    title = normalize_text_for_key(report.get("title") or report.get("post_title") or "")
    if len(title) > 64:
        title = title[:64]
    return f"comp::{source}::{model}::{date_val}::{title}"


_INVALID_ID_STRINGS = frozenset({"none", "null", "undefined", "0", "nan", "inf", "-inf", "+inf", "infinity", "-infinity", "+infinity", ""})


def get_report_primary_id(report: Dict[str, Any]) -> Optional[str]:
    """Extract report ID if valid and non-trivial."""
    raw_id = report.get("id")
    if (
        not isinstance(raw_id, (str, int, float))
        or isinstance(raw_id, bool)
        or (isinstance(raw_id, float) and not math.isfinite(raw_id))
    ):
        return None
    rep_id = str(raw_id).strip()
    if rep_id and rep_id.lower() not in _INVALID_ID_STRINGS:
        return rep_id
    return None


def get_report_url_key(report: Dict[str, Any]) -> Optional[str]:
    """Extract normalized URL key if present."""
    url = report.get("url") or report.get("post_url")
    norm_url = normalize_url_for_key(url)
    return f"url::{norm_url}" if norm_url else None


def _coerce_str_list(val: Any) -> List[str]:
    """Coerce a tag/term field into a list of non-empty strings without char-splitting scalars."""
    if isinstance(val, (list, tuple, set)):
        return [str(x).strip() for x in val if x is not None and str(x).strip()]
    if isinstance(val, str) and val.strip():
        return [val.strip()]
    return []


def _compute_sentiment_tier(neg_score: float) -> str:
    """Compute canonical sentiment tier label from negativity score."""
    if neg_score >= 0.85:
        return "STRONGLY_NEGATIVE"
    if neg_score >= 0.65:
        return "NEGATIVE"
    if neg_score >= 0.40:
        return "NEUTRAL"
    return "POSITIVE"


def merge_report_records(existing: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    """Merge an incoming duplicate report record into existing record.
    
    Preserves existing non-empty values, incorporates newer metadata,
    unions slang tags, and merges DSI breakdowns.
    """
    merged = dict(existing)

    # 0. Preserve primary ID and core identifiers if existing record lacked them
    if get_report_primary_id(merged) is None:
        inc_id = get_report_primary_id(incoming)
        if inc_id is not None:
            merged["id"] = inc_id
    for req_key in ("source", "title", "vehicle_model", "defect_category"):
        ex_req = str(merged.get(req_key) or "").strip()
        inc_req = str(incoming.get(req_key) or "").strip()
        if not ex_req and inc_req:
            merged[req_key] = incoming.get(req_key)

    # 1. Scalar string values: prefer non-empty and longer content
    for text_key in (
        "summary",
        "verbatim_quote",
        "raw_quote",
        "defect_category_ko",
        "category",
        "vehicle_brand",
        "target_vehicle",
        "author",
        "post_title",
        "url",
        "post_url",
        "platform",
    ):
        inc_val = incoming.get(text_key)
        ex_val = merged.get(text_key)
        inc_str = str(inc_val).strip() if inc_val is not None else ""
        ex_str = str(ex_val).strip() if ex_val is not None else ""
        if not ex_str and inc_str:
            merged[text_key] = inc_val
        elif inc_str and ex_str and len(inc_str) > len(ex_str):
            merged[text_key] = inc_val

    # 2. Date / Created_at: take the most detailed timestamp
    ex_created = str(merged.get("created_at") or "").strip()
    inc_created = str(incoming.get("created_at") or "").strip()
    inc_date = str(incoming.get("date") or "").strip()[:10]
    inc_created_date = (
        inc_created[:10]
        if len(inc_created) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", inc_created)
        else ""
    )
    if inc_created and (not ex_created or inc_created > ex_created):
        merged["created_at"] = inc_created
        if inc_date:
            merged["date"] = inc_date
        elif not str(merged.get("date") or "").strip() and inc_created_date:
            merged["date"] = inc_created_date
    elif not str(merged.get("date") or "").strip():
        if inc_date:
            merged["date"] = inc_date
        elif inc_created_date:
            merged["date"] = inc_created_date

    # 3. Slang tags: set union preserving deterministic order
    ex_tags = _coerce_str_list(merged.get("slang_tags"))
    inc_tags = _coerce_str_list(incoming.get("slang_tags"))
    seen_tags = set(ex_tags)
    for tag in inc_tags:
        if tag not in seen_tags:
            ex_tags.append(tag)
            seen_tags.add(tag)
    merged["slang_tags"] = ex_tags

    # Slang terms detected
    ex_terms = _coerce_str_list(merged.get("slang_terms_detected"))
    inc_terms = _coerce_str_list(incoming.get("slang_terms_detected"))
    seen_terms = set(ex_terms)
    for term in inc_terms:
        if term not in seen_terms:
            ex_terms.append(term)
            seen_terms.add(term)
    if ex_terms:
        merged["slang_terms_detected"] = ex_terms

    # 4. Sentiment and Severity: retain maximum severity and highest negativity
    ex_neg_opt = _safe_finite_float(merged.get("negativity_score"), None)
    if ex_neg_opt is None:
        ex_neg_opt = _safe_finite_float(merged.get("sentiment_score"), None)
    inc_neg = _safe_finite_float(incoming.get("negativity_score"), None)
    if inc_neg is None:
        inc_neg = _safe_finite_float(incoming.get("sentiment_score"), None)
    if inc_neg is not None and (ex_neg_opt is None or inc_neg > ex_neg_opt):
        score_val = round(inc_neg, 4) + 0.0
        merged["negativity_score"] = score_val
        merged["sentiment_score"] = score_val
        merged["sentiment_tier"] = _compute_sentiment_tier(max(0.0, min(1.0, score_val)))
    elif ex_neg_opt is not None:
        cur_neg = _safe_finite_float(merged.get("negativity_score"), None)
        cur_sent = _safe_finite_float(merged.get("sentiment_score"), None)
        merged["negativity_score"] = round(ex_neg_opt if cur_neg is None else cur_neg, 4) + 0.0
        merged["sentiment_score"] = round(ex_neg_opt if cur_sent is None else cur_sent, 4) + 0.0
        if "sentiment_tier" in merged or "sentiment_tier" in incoming:
            merged["sentiment_tier"] = _compute_sentiment_tier(
                max(0.0, min(1.0, merged["negativity_score"]))
            )
    else:
        for score_key in ("negativity_score", "sentiment_score"):
            if score_key in merged and _safe_finite_float(merged.get(score_key), None) is None:
                merged.pop(score_key, None)

    severity_order = {"INFO": 0, "LOW": 1, "CAUTION": 2, "MEDIUM": 3, "WARNING": 4, "HIGH": 5, "CRITICAL": 6}
    ex_sev_key = str(merged.get("severity") or "").strip().upper()
    inc_sev_key = str(incoming.get("severity") or "").strip().upper()
    if inc_sev_key in severity_order:
        ex_sev_rank = severity_order.get(ex_sev_key, -1)
        inc_sev_rank = severity_order[inc_sev_key]
        if inc_sev_rank > ex_sev_rank:
            merged["severity"] = inc_sev_key

    # 5. DSI breakdown: combine metrics and strip non-finite entries
    ex_dsi = merged.get("dsi_breakdown")
    inc_dsi = incoming.get("dsi_breakdown")
    clean_ex_dsi: Dict[str, float] = (
        {
            dim: f_val
            for dim, val in ex_dsi.items()
            for f_val in (_safe_finite_float(val),)
            if f_val is not None
        }
        if isinstance(ex_dsi, dict)
        else {}
    )
    if isinstance(inc_dsi, dict):
        for dim, val in inc_dsi.items():
            f_val = _safe_finite_float(val)
            if f_val is not None:
                ex_f = clean_ex_dsi.get(dim)
                if ex_f is None or ex_f < f_val:
                    clean_ex_dsi[dim] = f_val
        merged["dsi_breakdown"] = clean_ex_dsi
    elif isinstance(ex_dsi, dict):
        merged["dsi_breakdown"] = clean_ex_dsi

    # 6. Authenticity flag
    inc_auth = incoming.get("is_authentic_defect")
    if inc_auth is not None:
        if isinstance(inc_auth, str):
            merged["is_authentic_defect"] = inc_auth.strip().lower() not in ("false", "0", "no", "off", "")
        else:
            merged["is_authentic_defect"] = bool(inc_auth)

    return merged


def deduplicate_reports(reports: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
    """Deduplicate reports list reliably by ID, URL, or composite key.
    
    Returns:
        (deduplicated_reports_list, count_of_duplicates_removed)
    """
    if not reports:
        return [], 0

    id_index: Dict[str, int] = {}
    url_index: Dict[str, int] = {}
    comp_index: Dict[str, int] = {}

    deduped: List[Dict[str, Any]] = []
    duplicates_count = 0

    for rep in reports:
        if not isinstance(rep, dict):
            continue

        rep_id = get_report_primary_id(rep)
        url_key = get_report_url_key(rep)
        comp_key = build_composite_key(rep)

        target_idx: Optional[int] = None

        # Check existing indices in priority order: ID -> URL -> Composite Key
        if rep_id and rep_id in id_index:
            target_idx = id_index[rep_id]
        elif url_key and url_key in url_index:
            target_idx = url_index[url_key]
        elif comp_key and comp_key in comp_index:
            target_idx = comp_index[comp_key]

        if target_idx is not None:
            # Duplicate found: merge incoming into target
            deduped[target_idx] = merge_report_records(deduped[target_idx], rep)
            duplicates_count += 1
            # Ensure new keys are mapped to this target
            if rep_id:
                id_index[rep_id] = target_idx
            if url_key:
                url_index[url_key] = target_idx
            comp_index[comp_key] = target_idx
        else:
            # New unique item
            new_idx = len(deduped)
            deduped.append(dict(rep))
            if rep_id:
                id_index[rep_id] = new_idx
            if url_key:
                url_index[url_key] = new_idx
            comp_index[comp_key] = new_idx

    return deduped, duplicates_count


# =============================================================================
# TYPESCRIPT SCHEMA PARITY & NORMALIZATION (src/types/reports.ts)
# =============================================================================

def normalize_report_item(item: Dict[str, Any], default_idx: int = 1) -> Dict[str, Any]:
    """Normalize a defect report item to strictly adhere to DefectReportItem TypeScript interface."""
    normalized: Dict[str, Any] = {}

    # Required: id (string)
    raw_id = item.get("id")
    is_valid_id_scalar = (
        isinstance(raw_id, (str, int, float))
        and not isinstance(raw_id, bool)
        and not (isinstance(raw_id, float) and not math.isfinite(raw_id))
    )
    if is_valid_id_scalar and str(raw_id).strip().lower() not in _INVALID_ID_STRINGS:
        normalized["id"] = str(raw_id).strip()
    else:
        # Generate deterministic stable ID from composite key
        comp = build_composite_key(item)
        short_hash = hashlib.sha256(comp.encode("utf-8")).hexdigest()[:10]
        normalized["id"] = f"defect_{short_hash}"

    # Required: source (string)
    normalized["source"] = _first_non_empty_str(item.get("source"), item.get("platform"), default="community")

    # Optional: platform
    normalized["platform"] = _first_non_empty_str(item.get("platform"), default=normalized["source"])

    # Required: url (string, empty if unavailable) & optional post_url
    url_val = _first_non_empty_str(item.get("url"), item.get("post_url"))
    normalized["url"] = url_val
    if url_val:
        normalized["post_url"] = url_val

    # Required: title (string)
    title = _first_non_empty_str(item.get("title"), item.get("post_title"), default="Untitled Defect Report")
    normalized["title"] = title
    normalized["post_title"] = _first_non_empty_str(item.get("post_title"), default=title)

    # Optional: author
    if "author" in item and item["author"] is not None:
        normalized["author"] = str(item["author"]).strip()

    # Required: date (string, valid calendar YYYY-MM-DD)
    date_val = ""
    for cand_raw in (item.get("date"), item.get("created_at")):
        cand_date = _first_non_empty_str(cand_raw)[:10]
        if re.match(r"^\d{4}-\d{2}-\d{2}$", cand_date):
            try:
                datetime.strptime(cand_date, "%Y-%m-%d")
                date_val = cand_date
                break
            except ValueError:
                continue
    if not date_val:
        date_val = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    normalized["date"] = date_val

    # Optional: created_at (string, ISO-8601)
    created_at_val = _first_non_empty_str(item.get("created_at"))
    normalized["created_at"] = created_at_val or f"{date_val}T00:00:00+00:00"

    # Optional: vehicle_brand
    brand_val = _first_non_empty_str(item.get("vehicle_brand"))
    if brand_val:
        normalized["vehicle_brand"] = brand_val

    # Required: vehicle_model (string)
    model = _first_non_empty_str(item.get("vehicle_model"), item.get("target_vehicle"), default="전기차")
    normalized["vehicle_model"] = model
    target_veh_val = _first_non_empty_str(item.get("target_vehicle"))
    if target_veh_val:
        normalized["target_vehicle"] = target_veh_val
    elif normalized.get("vehicle_brand"):
        normalized["target_vehicle"] = f"{normalized['vehicle_brand']} {model}".strip()

    # Required: defect_category (DefectCategoryCode)
    raw_cat_input = _first_non_empty_str(
        item.get("defect_category"),
        item.get("category"),
        item.get("defect_category_ko"),
    )
    cat = _normalize_defect_category_code(raw_cat_input)
    normalized["defect_category"] = cat
    normalized["category"] = cat

    # Optional: defect_category_ko
    category_ko_map = {
        "BATTERY_CHARGING": "배터리/충전",
        "DRIVING_POWERTRAIN": "동력계통/주행",
        "BUILD_QUALITY": "외장/마감/조립",
        "SOFTWARE_ELECTRONICS": "소프트웨어/전장",
        "SERVICE_REPAIR_COST": "AS/수리비",
        "COLD_WEATHER": "저온/동절기",
    }
    ko_str = _first_non_empty_str(item.get("defect_category_ko"))
    normalized["defect_category_ko"] = ko_str or category_ko_map.get(cat, "기타 결함")

    # Required: summary (string)
    summary = _first_non_empty_str(item.get("summary"))
    if not summary:
        summary = f"[{model}] {normalized['defect_category_ko']}: {title}"
    normalized["summary"] = summary

    # Required: verbatim_quote (string, empty if unavailable) & optional raw_quote
    quote = _first_non_empty_str(item.get("verbatim_quote"), item.get("raw_quote"))
    normalized["verbatim_quote"] = quote
    if quote:
        normalized["raw_quote"] = quote

    # Required: slang_tags (string[])
    normalized["slang_tags"] = _coerce_str_list(item.get("slang_tags"))

    # Optional: slang_terms_detected (string[])
    if "slang_terms_detected" in item and item.get("slang_terms_detected") is not None:
        terms = _coerce_str_list(item.get("slang_terms_detected"))
        if terms:
            normalized["slang_terms_detected"] = terms

    # Required: sentiment_score (number, float)
    raw_score = item.get("sentiment_score")
    if raw_score is None:
        raw_score = item.get("negativity_score")
    score = _safe_finite_float(raw_score, 0.5)
    assert score is not None
    normalized["sentiment_score"] = round(max(0.0, min(1.0, score)), 4) + 0.0

    # Optional: sentiment_polarity (number)
    pol = _safe_finite_float(item.get("sentiment_polarity"))
    if pol is not None:
        normalized["sentiment_polarity"] = round(pol, 4) + 0.0

    # Optional: negativity_score (number)
    neg = _safe_finite_float(item.get("negativity_score"), normalized["sentiment_score"])
    assert neg is not None
    normalized["negativity_score"] = round(max(0.0, min(1.0, neg)), 4) + 0.0

    # Optional: sentiment_tier (string) - keep synchronized with negativity_score
    tier_val = _first_non_empty_str(item.get("sentiment_tier")).upper()
    has_explicit_score = raw_score is not None or item.get("negativity_score") is not None
    if not has_explicit_score and tier_val in {"POSITIVE", "NEUTRAL", "NEGATIVE", "STRONGLY_NEGATIVE"}:
        normalized["sentiment_tier"] = tier_val
    else:
        normalized["sentiment_tier"] = _compute_sentiment_tier(normalized["negativity_score"])

    # Required: severity (SeverityLevel)
    sev = _first_non_empty_str(item.get("severity"), default="MEDIUM").upper()
    if sev not in VALID_SEVERITIES:
        sev = "MEDIUM"
    normalized["severity"] = sev

    # Optional: severity_index (number)
    sev_idx = _safe_finite_float(item.get("severity_index"))
    if sev_idx is not None:
        normalized["severity_index"] = round(sev_idx, 2) + 0.0

    # Optional: is_authentic_defect (boolean)
    if "is_authentic_defect" in item and item["is_authentic_defect"] is not None:
        raw_auth = item["is_authentic_defect"]
        if isinstance(raw_auth, str):
            normalized["is_authentic_defect"] = raw_auth.strip().lower() not in ("false", "0", "no", "off", "")
        else:
            normalized["is_authentic_defect"] = bool(raw_auth)
    else:
        normalized["is_authentic_defect"] = True

    # Optional: dsi_breakdown (DsiBreakdown)
    raw_dsi = item.get("dsi_breakdown")
    if isinstance(raw_dsi, dict):
        clean_dsi: Dict[str, float] = {}
        for dim in ("safety", "functional", "economic", "social", "convenience"):
            dim_val = _safe_finite_float(raw_dsi.get(dim))
            if dim_val is not None:
                clean_dsi[dim] = round(dim_val, 2) + 0.0
        if clean_dsi:
            normalized["dsi_breakdown"] = clean_dsi

    return normalized


def compute_report_statistics(
    reports: List[Dict[str, Any]],
    raw_scraped_count: Optional[int] = None,
) -> Dict[str, Any]:
    """Compute DailyReportStatistics adhering to TypeScript definition."""
    clean_reports = [r for r in (reports or []) if isinstance(r, dict)]
    total_defects = len(clean_reports)
    safe_scraped_f = _safe_finite_float(raw_scraped_count, 0.0)
    safe_scraped = max(0, int(safe_scraped_f)) if safe_scraped_f is not None else 0
    total_scraped = max(safe_scraped, total_defects)

    if clean_reports:
        neg_scores = []
        for r in clean_reports:
            raw_neg = r.get("negativity_score")
            if raw_neg is None:
                raw_neg = r.get("sentiment_score")
            neg_val = _safe_finite_float(raw_neg, 0.0)
            neg_scores.append(neg_val if neg_val is not None else 0.0)
        avg_negativity = round(sum(neg_scores) / len(neg_scores), 3) + 0.0
    else:
        avg_negativity = 0.0

    critical_count = sum(1 for r in clean_reports if str(r.get("severity", "")).upper() == "CRITICAL")

    # Find top model and platform (guard against unhashable values)
    model_counter = Counter(
        r.get("vehicle_model").strip()
        for r in clean_reports
        if isinstance(r.get("vehicle_model"), str) and r.get("vehicle_model").strip()
    )
    platform_counter = Counter(
        plat
        for r in clean_reports
        for plat in (
            _first_non_empty_str(
                r.get("platform") if isinstance(r.get("platform"), str) else None,
                r.get("source") if isinstance(r.get("source"), str) else None,
            ),
        )
        if plat
    )

    stats: Dict[str, Any] = {
        "total_scraped": total_scraped,
        "total_filtered_defects": total_defects,
        "avg_negativity_score": avg_negativity,
        "critical_defect_count": critical_count,
    }
    if model_counter:
        stats["top_model"] = model_counter.most_common(1)[0][0]
    if platform_counter:
        stats["top_platform"] = platform_counter.most_common(1)[0][0]

    return stats


def compute_top_categories(reports: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compute sorted top defect categories with frequency counts and ratios."""
    clean_reports = [r for r in (reports or []) if isinstance(r, dict)]
    if not clean_reports:
        return []
    total = len(clean_reports)
    cat_counts = Counter(
        _first_non_empty_str(r.get("defect_category"), r.get("category"), default="BUILD_QUALITY")
        for r in clean_reports
    )
    categories_list = []
    for cat, count in cat_counts.most_common():
        categories_list.append({
            "category": cat,
            "count": count,
            "ratio": round(count / total, 3),
            "percentage": round((count / total) * 100, 1),
        })
    return categories_list


def build_canonical_payload(
    reports: List[Dict[str, Any]],
    existing_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build fully conforming DailyReportData payload."""
    deduped_reports, _ = deduplicate_reports(reports)
    normalized_reports = [normalize_report_item(r, idx + 1) for idx, r in enumerate(deduped_reports)]

    existing = existing_meta if isinstance(existing_meta, dict) else {}
    scraped_count = None
    if isinstance(existing.get("statistics"), dict):
        scraped_count = existing["statistics"].get("total_scraped")

    stats = compute_report_statistics(normalized_reports, raw_scraped_count=scraped_count)
    top_categories = compute_top_categories(normalized_reports)

    generated_at = existing.get("generated_at")
    if not generated_at or not isinstance(generated_at, str) or not generated_at.strip():
        generated_at = datetime.now(timezone.utc).isoformat()

    raw_pipeline_version = existing.get("pipeline_version")
    pipeline_version = (
        raw_pipeline_version.strip()
        if isinstance(raw_pipeline_version, str) and raw_pipeline_version.strip()
        else "1.0.0"
    )

    payload: Dict[str, Any] = {
        "generated_at": generated_at,
        "pipeline_version": pipeline_version,
        "statistics": stats,
        "total_complaints_today": len(normalized_reports),
        "top_defect_categories": top_categories,
        "reports": normalized_reports,
    }
    return payload


# =============================================================================
# SYNCHRONIZATION & FILE LOCKING ENGINE
# =============================================================================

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


def _validate_and_load_reports_file(path: Union[str, Path]) -> Optional[Tuple[List[Dict[str, Any]], Dict[str, Any]]]:
    """Validate and parse defect report JSON file in a single pass, returning (reports, metadata) or None."""
    if not path or not isinstance(path, (str, os.PathLike)):
        return None
    p = Path(path)
    if is_corrupted_or_quarantined_filename(p) or _is_leaf_symlink(p):
        return None
    try:
        if not p.is_file():
            return None
        raw_bytes, st = _read_regular_file_bytes(p)
        if st.st_size == 0 or not raw_bytes.strip():
            return None
        data = json.loads(raw_bytes.decode("utf-8-sig"), parse_constant=_reject_json_constant)
        if isinstance(data, dict):
            reports = data.get("reports")
            if isinstance(reports, list) and all(isinstance(item, dict) for item in reports):
                meta = {k: v for k, v in data.items() if k != "reports"}
                return reports, meta
        elif isinstance(data, list):
            if all(isinstance(item, dict) for item in data):
                return data, {}
        return None
    except Exception as exc:
        logger.debug("Validation failed for %s: %s", p, exc)
        return None


def validate_reports_file(path: Union[str, Path]) -> bool:
    """Validate that path exists and parses to valid JSON with a 'reports' key or list."""
    return _validate_and_load_reports_file(path) is not None


def load_reports_from_file(path: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Load defect reports and top-level metadata from file."""
    p = Path(path)
    if _is_leaf_symlink(p):
        raise OSError(errno.ELOOP, f"Refusing to load symlink path: {p}")
    raw_bytes, _ = _read_regular_file_bytes(p)
    data = json.loads(raw_bytes.decode("utf-8-sig"), parse_constant=_reject_json_constant)
    if isinstance(data, dict):
        reports = data.get("reports", [])
        meta = {k: v for k, v in data.items() if k != "reports"}
        return ([r for r in reports if isinstance(r, dict)] if isinstance(reports, list) else []), meta
    elif isinstance(data, list):
        return [r for r in data if isinstance(r, dict)], {}
    return [], {}


def _validate_no_null_bytes(path_val: Optional[Union[str, Path]], label: str) -> None:
    """Reject path arguments containing embedded null bytes."""
    if path_val is not None and "\x00" in str(path_val):
        raise ValueError(f"{label} path cannot contain null bytes")


def _is_repo_path(p: Path, repo_root: Path) -> bool:
    """Return True if path p resides inside known repository data/web directories."""
    if "\x00" in str(p) or "\x00" in str(repo_root):
        return False
    try:
        res = p.resolve()
        is_json_file_path = p.suffix == ".json" and not p.is_dir()
        for cand in (
            repo_root / "data",
            repo_root / "ev-stealth-web",
            repo_root / "ev-stealth-web" / "src" / "data",
            repo_root / "ev-stealth-web" / "data",
            repo_root / "ev-stealth-web" / "public" / "data",
            repo_root / "src" / "data",
            repo_root / "public" / "data",
        ):
            if cand.exists():
                cand_res = cand.resolve()
                if res == cand_res or (is_json_file_path and res.parent == cand_res):
                    return True
    except (OSError, RuntimeError, ValueError):
        pass
    return False


def get_default_known_paths(
    root_dir: Optional[Union[str, Path]] = None,
    web_dir: Optional[Union[str, Path]] = None,
) -> Tuple[Path, Path, List[Path]]:
    """Determine root_reports_path, web_reports_path, and public mirrors."""
    _validate_no_null_bytes(root_dir, "root_dir")
    _validate_no_null_bytes(web_dir, "web_dir")
    repo_root = REPO_ROOT

    has_root_dir = bool(root_dir and str(root_dir).strip())
    has_web_dir = bool(web_dir and str(web_dir).strip())
    is_custom_run = has_root_dir or has_web_dir
    is_custom_non_repo_web = False
    is_custom_non_repo_root = False

    # 1. Root reports path
    if has_root_dir:
        rp = Path(str(root_dir).strip())
        root_path = rp if (rp.suffix == ".json" and not rp.is_dir()) else rp / "daily_reports.json"
        is_custom_non_repo_root = not _is_repo_path(root_path.parent, repo_root)
    elif has_web_dir:
        w_base = Path(str(web_dir).strip())
        if _is_repo_path(w_base, repo_root):
            root_path = repo_root / "data" / "daily_reports.json" if (repo_root / "data").is_dir() else Path.cwd() / "data" / "daily_reports.json"
        else:
            is_custom_non_repo_web = True
            custom_root_cand = next(
                (
                    d / "daily_reports.json"
                    for d in (w_base.parent / "data", w_base.parent.parent / "data", w_base.parent.parent.parent / "data")
                    if d.is_dir() and not _is_repo_path(d, repo_root)
                ),
                None,
            )
            if custom_root_cand is not None:
                root_path = custom_root_cand
            elif (w_base / "src" / "data").is_dir():
                root_path = w_base / "src" / "data" / "daily_reports.json"
            else:
                root_path = w_base if (w_base.suffix == ".json" and not w_base.is_dir()) else w_base / "daily_reports.json"
    elif (repo_root / "data").is_dir():
        root_path = repo_root / "data" / "daily_reports.json"
    else:
        root_path = Path.cwd() / "data" / "daily_reports.json"

    # 2. Web reports path (src/data/)
    if has_web_dir:
        w = Path(str(web_dir).strip())
        is_custom_non_repo_web = not _is_repo_path(w, repo_root)
        if w.suffix == ".json" and not w.is_dir():
            web_path = w
        elif (w / "src" / "data").is_dir():
            web_path = w / "src" / "data" / "daily_reports.json"
        else:
            web_path = w / "daily_reports.json"
    elif has_root_dir:
        rp_base = root_path.parent
        if _is_repo_path(rp_base, repo_root):
            if (repo_root / "ev-stealth-web" / "src" / "data").is_dir():
                web_path = repo_root / "ev-stealth-web" / "src" / "data" / "daily_reports.json"
            elif (repo_root / "src" / "data").is_dir():
                web_path = repo_root / "src" / "data" / "daily_reports.json"
            else:
                web_path = root_path
        else:
            custom_web_cand = next(
                (
                    d / "daily_reports.json"
                    for d in (
                        rp_base.parent / "ev-stealth-web" / "src" / "data",
                        rp_base.parent / "src" / "data",
                    )
                    if d.is_dir() and not _is_repo_path(d, repo_root)
                ),
                None,
            )
            web_path = custom_web_cand if custom_web_cand is not None else root_path
    elif (repo_root / "ev-stealth-web" / "src" / "data").is_dir():
        web_path = repo_root / "ev-stealth-web" / "src" / "data" / "daily_reports.json"
    elif (repo_root / "src" / "data").is_dir():
        web_path = repo_root / "src" / "data" / "daily_reports.json"
    else:
        web_path = Path.cwd() / "src" / "data" / "daily_reports.json"

    # 3. Additional targets
    if is_custom_run:
        additional: List[Path] = []
        if has_web_dir:
            w_base = Path(str(web_dir).strip())
            for cand_root in (w_base, w_base.parent, w_base.parent.parent):
                pub_dir = cand_root / "public" / "data"
                if pub_dir.is_dir() and not (is_custom_non_repo_web and _is_repo_path(pub_dir, repo_root)):
                    additional.append(pub_dir / "daily_reports.json")
                data_dir = cand_root / "data"
                if data_dir.is_dir() and not (is_custom_non_repo_web and _is_repo_path(data_dir, repo_root)):
                    additional.append(data_dir / "daily_reports.json")
        if has_root_dir:
            for root_pub_base in (root_path.parent, root_path.parent.parent):
                pub_dir = root_pub_base / "public" / "data"
                if pub_dir.is_dir() and not (is_custom_non_repo_root and _is_repo_path(pub_dir, repo_root)):
                    additional.append(pub_dir / "daily_reports.json")
    else:
        additional = [
            repo_root / "ev-stealth-web" / "data" / "daily_reports.json",
            repo_root / "public" / "data" / "daily_reports.json",
            repo_root / "ev-stealth-web" / "public" / "data" / "daily_reports.json",
        ]

    # Deduplicate paths preserving order (without dereferencing leaf symlinks)
    seen: Set[str] = set()
    for base_p in (root_path, web_path):
        try:
            seen.add(str(_resolve_leaf_target(base_p)))
        except (OSError, RuntimeError, ValueError):
            seen.add(str(base_p.absolute()))
    deduped_additional: List[Path] = []
    for p in additional:
        try:
            res_str = str(_resolve_leaf_target(p))
        except (OSError, RuntimeError, ValueError):
            res_str = str(p.absolute())
        if res_str not in seen:
            seen.add(res_str)
            deduped_additional.append(p)

    return root_path, web_path, deduped_additional


def sync_defect_reports(
    root_dir: Optional[Union[str, Path]] = None,
    web_dir: Optional[Union[str, Path]] = None,
    dry_run: bool = False,
    lock_timeout: float = DEFAULT_LOCK_TIMEOUT,
    stale_timeout: float = DEFAULT_STALE_TIMEOUT,
    quarantine_corrupted: bool = True,
    dedup_only: bool = False,
) -> List[str]:
    """Execute reliable, deduplicated defect report synchronization across all mirrors.
    
    Returns list of paths successfully synchronized.
    """
    _validate_no_null_bytes(root_dir, "root_dir")
    _validate_no_null_bytes(web_dir, "web_dir")
    root_reports_path, web_reports_path, additional_paths = get_default_known_paths(root_dir, web_dir)
    all_target_paths: List[Path] = []
    seen_targets: Set[str] = set()
    for p in [root_reports_path, web_reports_path] + additional_paths:
        try:
            p_key = str(_resolve_leaf_target(p))
        except (OSError, RuntimeError):
            p_key = str(p.absolute())
        if p_key not in seen_targets:
            seen_targets.add(p_key)
            all_target_paths.append(p)

    logger.info("Initiating defect reports synchronization...")
    logger.debug("Primary root: %s", root_reports_path)
    logger.debug("Primary web:  %s", web_reports_path)

    if dry_run:
        logger.info("[DRY-RUN] Defect reports synchronization completed with 0 writes.")
        return []

    safe_lock_timeout_f = _safe_finite_float(lock_timeout, DEFAULT_LOCK_TIMEOUT)
    safe_lock_timeout = max(0.1, safe_lock_timeout_f if safe_lock_timeout_f is not None else DEFAULT_LOCK_TIMEOUT)
    safe_stale_timeout_f = _safe_finite_float(stale_timeout, DEFAULT_STALE_TIMEOUT)
    safe_stale_timeout = max(1.0, safe_stale_timeout_f if safe_stale_timeout_f is not None else DEFAULT_STALE_TIMEOUT)

    # Prepare lock directory
    lock_dir = root_reports_path.parent
    lock_dir.mkdir(parents=True, exist_ok=True)
    sync_lock_path = lock_dir / LOCK_FILE_NAME

    # Clean up stale locks automatically
    if cleanup_stale_lock_files is not None:
        cleanup_stale_lock_files(lock_dir, prefix=(".sync_",), max_age_seconds=safe_stale_timeout)
        if web_reports_path.parent != lock_dir and web_reports_path.parent.is_dir():
            cleanup_stale_lock_files(web_reports_path.parent, prefix=(".sync_",), max_age_seconds=safe_stale_timeout)

    written_paths: List[str] = []

    # Acquire advisory file lock on sync lock + sorted per-target locks
    with contextlib.ExitStack() as lock_stack:
        if FileLock is not None:
            sync_lk = lock_stack.enter_context(
                FileLock(sync_lock_path, timeout=safe_lock_timeout, stale_timeout=safe_stale_timeout)
            )
            if not getattr(sync_lk, "acquired", True):
                msg = f"Timed out acquiring sync lock at {sync_lock_path}; aborting sync_defect_reports."
                logger.warning(msg)
                raise TimeoutError(msg)

            canonical_target_locks = sorted({str(get_lock_path(p)) for p in all_target_paths})
            for tlp in canonical_target_locks:
                tlk = lock_stack.enter_context(
                    FileLock(tlp, timeout=safe_lock_timeout, stale_timeout=safe_stale_timeout)
                )
                if not getattr(tlk, "acquired", True):
                    msg = f"Timed out acquiring target lock at {tlp}; aborting sync_defect_reports."
                    logger.warning(msg)
                    raise TimeoutError(msg)

        # Discover and sort candidate source files (skipping leaf symlinks)
        existing_candidates: List[Path] = []
        for p in all_target_paths:
            if _is_leaf_symlink(p):
                logger.warning("Skipping symlink defect report candidate path: %s", p)
                continue
            if p.is_file():
                existing_candidates.append(p)

        valid_sources: List[Path] = []
        cached_sources: Dict[Path, Tuple[List[Dict[str, Any]], Dict[str, Any], float]] = {}
        for cand in existing_candidates:
            if is_corrupted_or_quarantined_filename(cand) or _is_leaf_symlink(cand):
                continue
            loaded = _validate_and_load_reports_file(cand)
            if loaded is not None:
                reps, meta = loaded
                valid_sources.append(cand)
                try:
                    cached_sources[cand] = (reps, meta, cand.lstat().st_mtime)
                except OSError:
                    cached_sources[cand] = (reps, meta, 0.0)
            elif quarantine_corrupted:
                logger.warning("Quarantining invalid/corrupted defect report file: %s", cand)
                quarantine_corrupted_file(cand)

        if not valid_sources:
            msg = f"No valid candidate defect report files found among {existing_candidates}. Aborting sync."
            logger.error(msg)
            raise FileNotFoundError(msg)

        # Sort candidate sources by report count (descending) and mtime (descending)
        def _source_weight(path: Path) -> Tuple[int, float]:
            entry = cached_sources.get(path)
            if entry is not None:
                return (len(entry[0]), entry[2])
            return (0, 0.0)

        valid_sources.sort(key=_source_weight, reverse=True)
        primary_source = valid_sources[0]
        logger.info("Selected primary defect report source: %s", primary_source)

        # Collect reports from primary source and any auxiliary sources for union deduplication
        all_reports: List[Dict[str, Any]] = []
        combined_meta: Dict[str, Any] = {}

        if primary_source in cached_sources:
            primary_reports, primary_meta, _ = cached_sources[primary_source]
        else:
            primary_reports, primary_meta = load_reports_from_file(primary_source)
        all_reports.extend(primary_reports)
        combined_meta.update(primary_meta)

        # Merge secondary valid sources if they contain unique reports (unless dedup_only=True)
        if not dedup_only:
            for sec_source in valid_sources[1:]:
                try:
                    if sec_source in cached_sources:
                        sec_reports, _, _ = cached_sources[sec_source]
                    else:
                        sec_reports, _ = load_reports_from_file(sec_source)
                    all_reports.extend(sec_reports)
                except Exception as e:
                    logger.warning("Could not read secondary source %s: %s", sec_source, e)

        # Perform comprehensive deduplication
        deduped_reports, removed_dupes = deduplicate_reports(all_reports)
        if removed_dupes > 0:
            logger.info("Deduplicated %d redundant defect reports (retained %d unique).", removed_dupes, len(deduped_reports))
        else:
            logger.info("All %d defect reports are verified unique (0 duplicates).", len(deduped_reports))

        # Build canonical payload conforming to TypeScript types
        canonical_payload = build_canonical_payload(deduped_reports, existing_meta=combined_meta)
        canonical_json_bytes = json.dumps(canonical_payload, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")
        canonical_hash = hashlib.sha256(canonical_json_bytes).hexdigest()

        # Target destinations to update
        candidate_destinations = [primary_source] if dedup_only else all_target_paths
        destinations_to_write: List[Path] = []
        for target in candidate_destinations:
            if _is_leaf_symlink(target):
                logger.warning("Skipping symlink defect report target path: %s", target)
                continue
            # Check if target already has identical SHA-256
            if target.is_file():
                try:
                    target_bytes, _ = _read_regular_file_bytes(target)
                    existing_hash = hashlib.sha256(target_bytes).hexdigest()
                    if existing_hash == canonical_hash:
                        logger.debug("Skipping redundant write for %s (SHA-256 match).", target)
                        continue
                except OSError:
                    pass
            destinations_to_write.append(target)

        # Atomically write canonical payload to all destinations
        source_mtime = (
            primary_source.lstat().st_mtime
            if (not _is_leaf_symlink(primary_source) and primary_source.exists())
            else time.time()
        )
        failed_writes: List[Tuple[Path, Exception]] = []
        for dst in destinations_to_write:
            if _is_leaf_symlink(dst):
                logger.warning("Skipping symlink defect report target path before write: %s", dst)
                continue
            temp_name = None
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile("wb", dir=str(dst.parent), delete=False, prefix=".tmp_sync_") as tf:
                    temp_name = tf.name
                    tf.write(canonical_json_bytes)
                    tf.flush()
                    durable_fsync(tf.fileno())

                try:
                    os.chmod(temp_name, 0o644)
                except OSError:
                    pass

                os.replace(temp_name, dst)
                temp_name = None

                # Maintain uniform timestamp across mirrors
                try:
                    os.utime(dst, (source_mtime, source_mtime))
                except OSError:
                    pass

                # Fsync parent directory to persist directory entry
                dir_fd = -1
                try:
                    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                    dir_fd = os.open(str(dst.parent), dir_flags)
                    durable_fsync(dir_fd)
                except OSError:
                    pass
                finally:
                    if dir_fd >= 0:
                        try:
                            os.close(dir_fd)
                        except OSError:
                            pass

                written_paths.append(str(dst))
                logger.info("  ✓ Successfully synchronized and deduplicated: %s", dst)
            except Exception as exc:
                logger.error("Failed to atomically write defect report to %s: %s", dst, exc)
                failed_writes.append((dst, exc))
            finally:
                if temp_name and os.path.exists(temp_name):
                    try:
                        os.unlink(temp_name)
                    except OSError:
                        pass

        # Verify bitwise parity across existing main targets inside the lock
        if not dedup_only:
            verified_mirrors = [
                p for p in [root_reports_path, web_reports_path]
                if not _is_leaf_symlink(p) and p.is_file()
            ]
            if len(verified_mirrors) == 2:
                b1, _ = _read_regular_file_bytes(verified_mirrors[0])
                b2, _ = _read_regular_file_bytes(verified_mirrors[1])
                h1 = hashlib.sha256(b1).hexdigest()
                h2 = hashlib.sha256(b2).hexdigest()
                if h1 == h2:
                    logger.info("Cryptographic parity verified: root <-> web SHA-256 match (%s).", h1[:12])
                else:
                    logger.warning("Cryptographic parity mismatch: %s != %s", h1[:12], h2[:12])

        if failed_writes:
            details = "; ".join(f"{dst}: {exc}" for dst, exc in failed_writes)
            raise RuntimeError(f"Failed to synchronize defect reports to {len(failed_writes)} target(s): {details}")

    return written_paths


# =============================================================================
# CLI ENTRYPOINT
# =============================================================================

def parse_cli_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Autonomous Defect Reports Synchronization and Deduplication Tool"
    )
    parser.add_argument(
        "--root-dir",
        type=str,
        default=None,
        help="Root data directory containing daily_reports.json (default: repo root data/)",
    )
    parser.add_argument(
        "--web-dir",
        type=str,
        default=None,
        help="Web frontend directory containing src/data/ (default: ev-stealth-web/src/data/)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate synchronization without modifying any files on disk",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_LOCK_TIMEOUT,
        help="Lock acquisition timeout in seconds (default: 15.0)",
    )
    parser.add_argument(
        "--stale-timeout",
        type=float,
        default=DEFAULT_STALE_TIMEOUT,
        help="Stale lock cleanup age threshold in seconds (default: 60.0)",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate schema and deduplication status without writing changes",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose debug logging",
    )
    parsed = parser.parse_args(argv)
    for opt_name, raw_val in (("--root-dir", parsed.root_dir), ("--web-dir", parsed.web_dir)):
        if raw_val is not None and "\x00" in str(raw_val):
            parser.error(f"{opt_name} path cannot contain null bytes")
    return parsed


def main(argv: Optional[List[str]] = None) -> int:
    """CLI execution entrypoint."""
    try:
        args = parse_cli_args(argv)
        if args.verbose:
            logger.setLevel(logging.DEBUG)

        if args.check_only:
            root_p, web_p, additional_paths = get_default_known_paths(args.root_dir, args.web_dir)
            check_paths: List[Path] = []
            seen_check: Set[str] = set()
            for idx_p, p in enumerate([root_p, web_p, *additional_paths]):
                try:
                    p_key = str(_resolve_leaf_target(p))
                except (OSError, RuntimeError):
                    p_key = str(p.absolute())
                if p_key in seen_check:
                    continue
                if idx_p >= 2 and not p.exists() and not p.parent.is_dir():
                    continue
                seen_check.add(p_key)
                check_paths.append(p)

            try:
                from scripts.validate_data import validate_daily_reports as _full_validate_daily_reports
            except ImportError:
                _full_validate_daily_reports = None  # type: ignore

            logger.info("Checking schema, deduplication, and parity of %d target(s)...", len(check_paths))
            mirror_hashes: Dict[Path, str] = {}
            for p in check_paths:
                if _is_leaf_symlink(p):
                    logger.warning("Skipping symlink defect report path in --check-only: %s", p)
                    continue
                if not p.is_file():
                    logger.error("File does not exist: %s", p)
                    return 1
                if _full_validate_daily_reports is not None:
                    valid, schema_errors, _ = _full_validate_daily_reports(p)
                    if not valid:
                        logger.error("Schema validation failed for %s: %s", p, "; ".join(schema_errors[:5]))
                        return 1
                elif not validate_reports_file(p):
                    logger.error("Schema validation failed: %s", p)
                    return 1
                reports, _ = load_reports_from_file(p)
                _deduped, dup_count = deduplicate_reports(reports)
                logger.info("File %s: %d total reports, %d duplicates detected.", p, len(reports), dup_count)
                if dup_count > 0:
                    logger.error("Duplicate defect reports detected in %s (%d duplicates).", p, dup_count)
                    return 1
                raw_bytes, _ = _read_regular_file_bytes(p)
                mirror_hashes[p] = hashlib.sha256(raw_bytes).hexdigest()

            if not mirror_hashes:
                logger.error("No non-symlink defect report targets found to check.")
                return 1

            if len(set(mirror_hashes.values())) > 1:
                summary = ", ".join(f"{p}={h[:12]}" for p, h in mirror_hashes.items())
                logger.error("SHA-256 parity mismatch across mirrors: %s", summary)
                return 1

            logger.info("Check completed successfully. All %d mirror(s) are healthy and in parity.", len(mirror_hashes))
            return 0

        written = sync_defect_reports(
            root_dir=args.root_dir,
            web_dir=args.web_dir,
            dry_run=args.dry_run,
            lock_timeout=args.timeout,
            stale_timeout=args.stale_timeout,
        )
        logger.info("Synchronization completed. Updated files: %d", len(written))
        return 0
    except KeyboardInterrupt:
        logger.warning("Synchronization cancelled by user.")
        return 1
    except SystemExit as se:
        if se.code is None:
            return 0
        return se.code if isinstance(se.code, int) and not isinstance(se.code, bool) else 1
    except Exception as exc:
        logger.exception("Synchronization aborted due to unhandled error: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
