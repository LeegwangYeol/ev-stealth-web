"""JSON Writer and Report Formatter for Daily EV Monitoring Pipeline.

Outputs structured JSON reports matching PROJECT.md § Interface Contracts to:
/Users/a7890/src/my-e-car/ev-stealth-web/src/data/daily_reports.json

Authoritative source:
- /Users/a7890/src/my-e-car/.agents/orchestrator_daily_monitor/PROJECT.md § Interface Contracts
- /Users/a7890/src/my-e-car/.agents/spec_miner_nlp_workflow/specifications.md § 3.3
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import Decimal
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Any, Dict, Iterable, List, Optional, Union

from models.complaint import (
    DEFECT_CATEGORY_KO_MAP,
    ComplaintRecord,
    DailyReportPayload,
    DailyReportStatistics,
    normalize_category,
)


_CURRENT_DIR = Path(__file__).resolve().parent
_CANDIDATE_PATHS = [
    _CURRENT_DIR.parent / "ev-stealth-web" / "src" / "data" / "daily_reports.json",
    _CURRENT_DIR.parent / "src" / "data" / "daily_reports.json",
    _CURRENT_DIR.parent / "data" / "daily_reports.json",
]
DEFAULT_OUTPUT_PATH = str(
    next((p for p in _CANDIDATE_PATHS if p.parent.exists()), _CANDIDATE_PATHS[0])
)


def _safe_float(val: Any, default: float = 0.0) -> float:
    """Safely convert value to float, returning default on None, ValueError, TypeError, NaN, or Inf."""
    try:
        if isinstance(default, Decimal):
            safe_default = 0.0 if (default.is_nan() or default.is_infinite()) else float(default)
        else:
            f_def = float(default)
            safe_default = 0.0 if (math.isnan(f_def) or math.isinf(f_def)) else f_def
        if safe_default == 0.0:
            safe_default = 0.0
    except (ValueError, TypeError, OverflowError):
        safe_default = 0.0

    if val is None or isinstance(val, bool):
        return safe_default
    try:
        clean_val = val.strip().replace(",", "") if isinstance(val, str) else val
        f_val = float(clean_val)
        if math.isnan(f_val) or math.isinf(f_val):
            return safe_default
        return 0.0 if f_val == 0.0 else f_val
    except (ValueError, TypeError, OverflowError):
        return safe_default


_DATE_4DIGIT_RE = re.compile(r"(\d{4})\s*[./\-]\s*(\d{1,2})\s*[./\-]\s*(\d{1,2})")
_DATE_KO_RE = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일?")
_DATE_2DIGIT_RE = re.compile(r"(?:^|[^\d])(\d{2})\s*[./\-]\s*(\d{1,2})\s*[./\-]\s*(\d{1,2})(?!\d)")


def _validate_ymd(y: int, m: int, d: int) -> Optional[str]:
    """Validate calendar date bounds and return YYYY-MM-DD, or None if invalid."""
    if not (1900 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31):
        return None
    try:
        return datetime(y, m, d).strftime("%Y-%m-%d")
    except ValueError:
        return None


def _extract_record_date(record: Optional[Mapping[str, Any]]) -> str:
    """Extract normalized YYYY-MM-DD date string from a complaint record dict."""
    if not isinstance(record, (dict, Mapping)):
        return ""
    for field in ("date", "created_at", "timestamp"):
        val = record.get(field)
        if val is None or val == "" or isinstance(val, bool):
            continue
        if isinstance(val, datetime):
            validated = _validate_ymd(val.year, val.month, val.day)
            if validated:
                return validated
            continue
        elif isinstance(val, date):
            validated = _validate_ymd(val.year, val.month, val.day)
            if validated:
                return validated
            continue
        elif isinstance(val, (int, float)):
            try:
                ts = float(val)
                if math.isfinite(ts):
                    if 1_000_000_000 <= ts <= 2_500_000_000:
                        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
                    if 1_000_000_000_000 <= ts <= 2_500_000_000_000:
                        return datetime.fromtimestamp(ts / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")
            except (ValueError, OverflowError, OSError):
                pass
            continue
        val_str = str(val).strip()
        if not val_str:
            continue
        match_4 = _DATE_4DIGIT_RE.search(val_str) or _DATE_KO_RE.search(val_str)
        if match_4:
            validated = _validate_ymd(int(match_4.group(1)), int(match_4.group(2)), int(match_4.group(3)))
            if validated:
                return validated
        match_2 = _DATE_2DIGIT_RE.search(val_str)
        if match_2:
            yy = int(match_2.group(1))
            y = (2000 + yy) if yy < 70 else (1900 + yy)
            validated = _validate_ymd(y, int(match_2.group(2)), int(match_2.group(3)))
            if validated:
                return validated
        if len(val_str) >= 10 and val_str[4] in ("-", "/") and val_str[7] in ("-", "/"):
            candidate = val_str[:10].replace("/", "-")
            try:
                dt = datetime.strptime(candidate, "%Y-%m-%d")
                validated = _validate_ymd(dt.year, dt.month, dt.day)
                if validated:
                    return validated
            except ValueError:
                pass
        try:
            dt = datetime.fromisoformat(val_str.replace("Z", "+00:00"))
            validated = _validate_ymd(dt.year, dt.month, dt.day)
            if validated:
                return validated
        except Exception:
            pass
    return ""


def format_daily_report_payload(
    complaints: Iterable[Union[ComplaintRecord, Dict[str, Any]]],
    total_scraped: Optional[int] = None,
    pipeline_version: str = "1.0.0",
    generated_at: Optional[str] = None,
) -> DailyReportPayload:
    """Transform complaint records into a validated DailyReportPayload object."""
    if generated_at is None or not str(generated_at).strip():
        generated_at = datetime.now(timezone.utc).isoformat()

    if complaints is None or not isinstance(complaints, Iterable) or isinstance(complaints, (str, bytes, bytearray)):
        complaints = []

    target_date_str = ""
    gen_str = str(generated_at).strip() if generated_at is not None else ""
    if gen_str:
        if len(gen_str) >= 10 and gen_str[4] in ("-", "/") and gen_str[7] in ("-", "/"):
            candidate = gen_str[:10].replace("/", "-")
            try:
                target_date_str = datetime.strptime(candidate, "%Y-%m-%d").strftime("%Y-%m-%d")
            except ValueError:
                pass
        if not target_date_str:
            try:
                target_date_str = datetime.fromisoformat(gen_str.replace("Z", "+00:00")).strftime("%Y-%m-%d")
            except Exception:
                pass
    if not target_date_str:
        target_date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    _ko_cat_map: Dict[str, str] = {
        **DEFECT_CATEGORY_KO_MAP,
        "COLD_WEATHER": "저온/동절기",
    }

    report_dicts: List[Dict[str, Any]] = []
    total_negativity: float = 0.0
    critical_count = 0
    category_counts: Counter[str] = Counter()
    dated_records = 0
    today_matches = 0

    for item in complaints:
        if isinstance(item, ComplaintRecord):
            # Only include authentic defects in daily reports
            if not item.is_authentic_defect:
                continue
            record_dict = item.to_admin_report_dict()
            neg_score = max(0.0, min(1.0, _safe_float(item.negativity_score, 0.5)))
            if neg_score == 0.0:
                neg_score = 0.0
            is_critical = str(item.severity_tier or "").strip().upper() == "CRITICAL" or _safe_float(getattr(item, "severity_index", 0.0), 0.0) >= 8.0
            category = item.defect_category
            extracted_date = _extract_record_date(record_dict)
        elif isinstance(item, (dict, Mapping)):
            # Check is_authentic_defect if provided
            raw_auth = item.get("is_authentic_defect", True)
            if isinstance(raw_auth, str):
                is_auth = raw_auth.strip().lower() not in ("false", "0", "no", "n", "")
            else:
                is_auth = bool(raw_auth)
            if not is_auth:
                continue
            record_dict = dict(item)

            def _non_empty_str(val: Any) -> str:
                if val is None or isinstance(val, bool):
                    return ""
                s_val = str(val).strip()
                return "" if (not s_val or s_val == "None") else s_val

            # Normalize required daily_reports.json string fields & aliases
            src_val = _non_empty_str(record_dict.get("source")) or _non_empty_str(record_dict.get("platform")) or "community"
            record_dict["source"] = src_val

            url_val = _non_empty_str(record_dict.get("url")) or _non_empty_str(record_dict.get("post_url"))
            record_dict["url"] = url_val
            if url_val and not _non_empty_str(record_dict.get("post_url")):
                record_dict["post_url"] = url_val

            title_val = _non_empty_str(record_dict.get("title")) or _non_empty_str(record_dict.get("post_title")) or "Untitled Defect Report"
            record_dict["title"] = title_val

            model_val = _non_empty_str(record_dict.get("vehicle_model")) or _non_empty_str(record_dict.get("target_vehicle")) or "전기차"
            record_dict["vehicle_model"] = model_val

            vq_val = _non_empty_str(record_dict.get("verbatim_quote"))
            rq_val = _non_empty_str(record_dict.get("raw_quote"))
            quote_val = vq_val or rq_val
            record_dict["verbatim_quote"] = quote_val
            record_dict["raw_quote"] = rq_val or quote_val

            extracted_date = _extract_record_date(record_dict)
            if not _non_empty_str(record_dict.get("date")):
                record_dict["date"] = extracted_date or target_date_str

            raw_cat_str = _non_empty_str(record_dict.get("defect_category")) or _non_empty_str(record_dict.get("category"))
            if not raw_cat_str:
                category = "BUILD_QUALITY"
            elif raw_cat_str.upper() == "COLD_WEATHER":
                category = "COLD_WEATHER"
            elif raw_cat_str.upper() in _ko_cat_map:
                category = raw_cat_str.upper()
            else:
                norm_cat = normalize_category(raw_cat_str, default="")
                clean_raw_cat = re.sub(r"[\r\n\x00]+", " ", raw_cat_str).strip()
                category = norm_cat if norm_cat else (clean_raw_cat or "BUILD_QUALITY")
            record_dict["defect_category"] = category

            ko_val = _non_empty_str(record_dict.get("defect_category_ko"))
            if ko_val:
                ko_val = re.sub(r"[\r\n\x00]+", " ", ko_val).strip()
            if not ko_val:
                ko_val = _ko_cat_map.get(category.upper(), "기타 결함")
            record_dict["defect_category_ko"] = ko_val

            if not _non_empty_str(record_dict.get("summary")):
                record_dict["summary"] = f"[{model_val}] {ko_val}: {title_val}"

            # Ensure deterministic ID if missing/blank/non-finite
            raw_id = record_dict.get("id")
            if (
                raw_id is None
                or isinstance(raw_id, bool)
                or (isinstance(raw_id, float) and not math.isfinite(raw_id))
                or not str(raw_id).strip()
            ):
                raw_pid = record_dict.get("post_id")
                if (
                    raw_pid is not None
                    and not isinstance(raw_pid, bool)
                    and not (isinstance(raw_pid, float) and not math.isfinite(raw_pid))
                    and str(raw_pid).strip()
                ):
                    record_dict["id"] = str(raw_pid).strip()
                else:
                    basis = f"{src_val}|{url_val}|{title_val}|{quote_val[:80]}"
                    record_dict["id"] = f"defect_{hashlib.sha256(basis.encode('utf-8', errors='replace')).hexdigest()[:10]}"

            # Coerce slang_tags to list[str]
            raw_tags = record_dict.get("slang_tags")
            if raw_tags is None:
                raw_tags = record_dict.get("slang_terms_detected")
            if raw_tags is None:
                raw_tags = record_dict.get("slang_terms")
            if isinstance(raw_tags, (list, tuple, set)):
                record_dict["slang_tags"] = [
                    str(t).strip() for t in raw_tags if t is not None and not isinstance(t, bool) and str(t).strip()
                ]
            elif isinstance(raw_tags, str):
                record_dict["slang_tags"] = [s.strip() for s in raw_tags.split(",") if s.strip()]
            else:
                record_dict["slang_tags"] = []

            raw_neg = record_dict.get("negativity_score")
            if raw_neg is None:
                raw_neg = record_dict.get("sentiment_score")
            neg_score = max(0.0, min(1.0, _safe_float(raw_neg, 0.5)))
            if neg_score == 0.0:
                neg_score = 0.0
            record_dict["negativity_score"] = neg_score
            record_dict["sentiment_score"] = neg_score

            sev_idx = _safe_float(record_dict.get("severity_index"), 0.0)
            if "severity_index" in record_dict:
                record_dict["severity_index"] = sev_idx
            if "sentiment_polarity" in record_dict:
                record_dict["sentiment_polarity"] = _safe_float(record_dict.get("sentiment_polarity"), 0.0)
            if "confidence_score" in record_dict:
                record_dict["confidence_score"] = _safe_float(record_dict.get("confidence_score"), 0.0)
            if isinstance(record_dict.get("dsi_breakdown"), Mapping):
                cleaned_dsi: Dict[str, Any] = {}
                for k, v in record_dict["dsi_breakdown"].items():
                    if isinstance(v, (int, float, Decimal)) or v is None:
                        cleaned_dsi[k] = _safe_float(v, 0.0)
                    elif isinstance(v, str) and v.strip().lower() in (
                        "nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"
                    ):
                        cleaned_dsi[k] = 0.0
                    else:
                        cleaned_dsi[k] = v
                record_dict["dsi_breakdown"] = cleaned_dsi
            raw_sev = _non_empty_str(record_dict.get("severity")) or _non_empty_str(record_dict.get("severity_tier"))
            if raw_sev:
                sev_upper = raw_sev.upper()
            elif sev_idx >= 8.0:
                sev_upper = "CRITICAL"
            elif sev_idx >= 6.0:
                sev_upper = "HIGH"
            elif sev_idx >= 4.0:
                sev_upper = "MEDIUM"
            else:
                sev_upper = "LOW"
            record_dict["severity"] = sev_upper
            is_critical = (sev_upper == "CRITICAL" or sev_idx >= 8.0)
        else:
            continue

        if extracted_date:
            dated_records += 1
            if extracted_date == target_date_str:
                today_matches += 1

        report_dicts.append(record_dict)
        total_negativity += neg_score
        if is_critical:
            critical_count += 1
        category_counts[category] += 1

    total_filtered = len(report_dicts)
    computed_total_scraped = int(max(0, _safe_float(total_scraped, total_filtered))) if total_scraped is not None else total_filtered
    avg_neg = (total_negativity / total_filtered) if total_filtered > 0 else 0.0

    # Build category breakdown
    top_categories = []
    for cat, count in category_counts.most_common():
        ratio = round(count / total_filtered, 3) if total_filtered > 0 else 0.0
        top_categories.append({
            "category": cat,
            "count": count,
            "ratio": ratio,
        })

    avg_neg_rounded = round(avg_neg, 2)
    if avg_neg_rounded == 0.0:
        avg_neg_rounded = 0.0

    statistics = DailyReportStatistics(
        total_scraped=computed_total_scraped,
        total_filtered_defects=total_filtered,
        avg_negativity_score=avg_neg_rounded,
        critical_defect_count=critical_count,
    )

    if dated_records == 0 and total_filtered > 0:
        total_today = total_filtered
    else:
        undated_count = total_filtered - dated_records
        total_today = today_matches + undated_count

    return DailyReportPayload(
        generated_at=generated_at,
        pipeline_version=pipeline_version,
        statistics=statistics,
        reports=report_dicts,
        total_complaints_today=total_today,
        top_defect_categories=top_categories,
    )


def write_daily_reports(
    complaints: Iterable[Union[ComplaintRecord, Dict[str, Any]]],
    output_path: str = DEFAULT_OUTPUT_PATH,
    total_scraped: Optional[int] = None,
    pipeline_version: str = "1.0.0",
    generated_at: Optional[str] = None,
    merge_existing: bool = True,
    quarantine_corrupted: bool = True,
    mode: Optional[int] = None,
    preserve_permissions: bool = True,
) -> str:
    """Format and atomically write daily reports JSON to the destination path.

    Deduplicates by ID/URL and merges newly discovered defects with existing
    historical reports when merge_existing is True and output_path exists.
    Protected by inter-process FileLock to eliminate race conditions across multiple
    sync processes. Guarantees POSIX crash durability (flush, fsync, directory fsync, 0o644).
    Quarantines corrupted preexisting files when quarantine_corrupted is True.
    Preserves existing file permissions when output_path already exists.
    Returns the absolute path written.
    """
    from tracker.atomic_writer import (
        FileLock,
        _json_default,
        _resolve_leaf_target,
        atomic_write_json,
        get_lock_path,
    )

    if not output_path or not str(output_path).strip():
        raise ValueError("output_path cannot be empty")
    if "\x00" in str(output_path):
        raise ValueError("output_path cannot contain null bytes")

    raw_dest = Path(output_path)
    if os.path.islink(raw_dest):
        raise OSError(errno.ELOOP, f"Refusing to follow symlink target path: {raw_dest}")
    dest_path = _resolve_leaf_target(raw_dest)
    if os.path.islink(dest_path):
        raise OSError(errno.ELOOP, f"Refusing to follow symlink target path: {dest_path}")
    if dest_path.is_dir():
        raise IsADirectoryError(f"Target path is an existing directory: {dest_path}")
    dir_path = dest_path.parent
    dir_path.mkdir(parents=True, exist_ok=True)
    lock_file = get_lock_path(dest_path)

    with FileLock(lock_file, fail_on_timeout=True) as lock:
        if not getattr(lock, "acquired", True):
            raise TimeoutError(f"Failed to acquire file lock for {dest_path}")
        if os.path.islink(dest_path):
            raise OSError(errno.ELOOP, f"Refusing to follow symlink target path: {dest_path}")
        if complaints is None or not isinstance(complaints, Iterable) or isinstance(complaints, (str, bytes, bytearray)):
            items_to_write: List[Union[ComplaintRecord, Dict[str, Any]]] = []
        else:
            items_to_write = list(complaints)

        existing_reports: List[Dict[str, Any]] = []
        existing_total_scraped = 0
        if merge_existing and dest_path.exists():
            try:
                existing_data = read_daily_reports(
                    str(dest_path),
                    quarantine_corrupted=quarantine_corrupted,
                )
                if isinstance(existing_data, dict):
                    raw_reports = existing_data.get("reports")
                    existing_reports = [r for r in raw_reports if isinstance(r, dict)] if isinstance(raw_reports, list) else []
                    stats = existing_data.get("statistics")
                    if isinstance(stats, dict):
                        raw_ts = stats.get("total_scraped")
                        if raw_ts is not None:
                            existing_total_scraped = int(max(0, _safe_float(raw_ts, len(existing_reports))))
                        else:
                            existing_total_scraped = len(existing_reports)
                    else:
                        existing_total_scraped = len(existing_reports)
                else:
                    existing_reports = []
                    existing_total_scraped = 0
            except Exception:
                existing_reports = []
                existing_total_scraped = 0

        # Extract new complaint dicts to index by id and url
        new_payload = format_daily_report_payload(
            complaints=items_to_write,
            total_scraped=total_scraped,
            pipeline_version=pipeline_version,
            generated_at=generated_at,
        )
        new_reports = new_payload.reports

        seen_ids = set()
        seen_urls = set()
        merged_reports: List[Dict[str, Any]] = []

        def _safe_dedup_key(raw_key: Any) -> Optional[str]:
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

        for nr in new_reports:
            nid = _safe_dedup_key(nr.get("id"))
            nurl = _safe_dedup_key(nr.get("url"))
            if (nid and nid in seen_ids) or (nurl and nurl in seen_urls):
                continue
            if nid:
                seen_ids.add(nid)
            if nurl:
                seen_urls.add(nurl)
            merged_reports.append(nr)

        for er in existing_reports:
            if not isinstance(er, dict):
                continue
            eid = _safe_dedup_key(er.get("id"))
            eurl = _safe_dedup_key(er.get("url"))
            if (eid and eid in seen_ids) or (eurl and eurl in seen_urls):
                continue
            if eid:
                seen_ids.add(eid)
            if eurl:
                seen_urls.add(eurl)
            merged_reports.append(er)

        safe_existing_total = int(max(0, existing_total_scraped if existing_total_scraped is not None else len(existing_reports)))
        if total_scraped is not None:
            try:
                safe_new_scraped = int(max(0, _safe_float(total_scraped, len(new_reports))))
            except Exception:
                safe_new_scraped = len(new_reports)
            combined_total_scraped = safe_existing_total + safe_new_scraped
        else:
            combined_total_scraped = max(safe_existing_total, len(merged_reports))
        items_to_write = merged_reports
        total_scraped = combined_total_scraped

        # Fast path: reuse existing payload if no historical merge was performed
        if not existing_reports and len(merged_reports) == len(new_reports) and new_payload.statistics.total_scraped == combined_total_scraped:
            payload = new_payload
        else:
            payload = format_daily_report_payload(
                complaints=items_to_write,
                total_scraped=total_scraped,
                pipeline_version=pipeline_version,
                generated_at=new_payload.generated_at,
            )

        data = payload.to_dict()

        # Atomically write daily report payload using crash-durable atomic_write_json
        atomic_write_json(
            data,
            dest_path,
            indent=2,
            ensure_ascii=False,
            default=_json_default,
            mode=mode,
            preserve_permissions=preserve_permissions,
            temp_prefix=".tmp_daily_",
        )

        return str(output_path)


def _reject_json_constant(constant: str) -> Any:
    """Reject non-standard JSON constants (NaN, Infinity, -Infinity)."""
    raise ValueError(f"Non-standard JSON constant: {constant}")


def read_daily_reports(
    path: str = DEFAULT_OUTPUT_PATH,
    quarantine_corrupted: bool = False,
) -> Dict[str, Any]:
    """Read and parse daily reports JSON from file defensively.

    If quarantine_corrupted is True and the file exists but has corrupt JSON or schema,
    quarantines the file to .corrupt_<timestamp>.json and returns empty data dict.
    Protected by advisory FileLock to prevent race conditions during concurrent sync.
    """
    if not path or not str(path).strip() or "\x00" in str(path):
        return {"reports": [], "statistics": {}}

    from tracker.atomic_writer import (
        FileLock,
        _resolve_leaf_target,
        get_lock_path,
        is_corrupted_or_quarantined_filename,
        quarantine_corrupted_file,
    )

    try:
        raw_p = Path(path)
        if os.path.islink(raw_p):
            return {"reports": [], "statistics": {}}
        p = _resolve_leaf_target(raw_p)
        if os.path.islink(p):
            return {"reports": [], "statistics": {}}
        if not p.exists() or p.is_dir():
            return {"reports": [], "statistics": {}}
    except (TypeError, OSError, ValueError, RuntimeError):
        return {"reports": [], "statistics": {}}

    if is_corrupted_or_quarantined_filename(p):
        return {"reports": [], "statistics": {}}

    def _read_data() -> Dict[str, Any]:
        if os.path.islink(p):
            raise OSError(errno.ELOOP, f"Refusing to follow symlink path: {p}")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        fd = os.open(str(p), flags)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise OSError(errno.EINVAL, f"Path is not a regular file: {p}")
            with os.fdopen(fd, "r", encoding="utf-8-sig") as f:
                fd = -1
                data = json.load(f, parse_constant=_reject_json_constant)
        finally:
            if fd != -1:
                try:
                    os.close(fd)
                except OSError:
                    pass
        if not isinstance(data, dict):
            raise ValueError(f"Expected dict root payload, got {type(data).__name__}")
        if "reports" in data and not isinstance(data["reports"], list):
            raise ValueError("Invalid schema: 'reports' must be a list")
        return data

    if quarantine_corrupted:
        lock_file = get_lock_path(p)
        with FileLock(lock_file, timeout=5.0, fail_on_timeout=False) as lock:
            if os.path.islink(p) or not p.exists() or p.is_dir():
                return {"reports": [], "statistics": {}}
            try:
                return _read_data()
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    return {"reports": [], "statistics": {}}
                if getattr(lock, "acquired", False):
                    quarantine_corrupted_file(p)
                return {"reports": [], "statistics": {}}
            except (json.JSONDecodeError, ValueError, TypeError, RecursionError):
                if getattr(lock, "acquired", False):
                    quarantine_corrupted_file(p)
                return {"reports": [], "statistics": {}}
    else:
        try:
            return _read_data()
        except (json.JSONDecodeError, OSError, ValueError, TypeError, RecursionError):
            return {"reports": [], "statistics": {}}
