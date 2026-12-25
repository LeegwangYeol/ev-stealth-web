"""
DCInside Gallery Crawler & AJAX Comment Harvester.
Supports UTF-8 search queries across car_new1 (Major) and electriccar (Mini/Minor) galleries,
list parsing from ub-content table rows, post body extraction from write_div,
session token (e_s_n_o) extraction, and AJAX comment extraction from /board/comment/.
Returns structured raw post dictionaries adhering to PROJECT.md § Interface Contracts.
"""

from __future__ import annotations

from collections import OrderedDict
import datetime
import html
import json
import logging
import math
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple, Union

from crawlers.base_crawler import (
    BaseCrawler,
    _extract_attr_value,
    _extract_balanced_elements_from_masked,
    _extract_balanced_from_masked,
    _extract_meta_content,
    _find_tag_end,
    _has_class_token,
    _has_unsafe_authority,
    _is_safe_client_url,
    _is_self_closing_attrs,
    _iter_open_tags,
    _iter_tag_elements,
    _mask_comments_and_scripts,
    _normalize_limit,
    _normalize_pages,
    _positive_float,
    _sanitize_referer,
    _slice_to_last_close_tag,
    _strip_elements_by_class,
    _strip_lone_surrogates,
    _unescape_url_entities,
)
from utils.http_client import SafeHttpClient, clean_html_text, robust_decode

logger = logging.getLogger("DCInsideCrawler")

DC_BASE_URL = "https://gall.dcinside.com"
DC_MOBILE_BASE_URL = "https://m.dcinside.com"

# Gallery directory with route prefixes
DC_GALLERIES: Dict[str, Dict[str, str]] = {
    "car_new1": {
        "name": "자동차 갤러리",
        "type": "major",
        "prefix": "board",
    },
    "electriccar": {
        "name": "전기차 미니 갤러리",
        "type": "mini",
        "prefix": "mini/board",
    },
    "tesla": {
        "name": "테슬라 마이너 갤러리",
        "type": "minor",
        "prefix": "mgallery/board",
    },
    "ioniq": {
        "name": "아이오닉 마이너 갤러리",
        "type": "minor",
        "prefix": "mgallery/board",
    },
    "byd": {
        "name": "BYD 마이너 갤러리",
        "type": "minor",
        "prefix": "mgallery/board",
    },
}

# Pre-compiled regular expressions for maximum throughput and memory efficiency
RE_POST_NO = re.compile(r"[?&]no=(\d+)", re.IGNORECASE)
RE_POST_PATH_NO = re.compile(r"/(?:board|mgallery/board|mini/board)/[\w\-]+/(\d+)", re.IGNORECASE)
RE_POST_NUMERIC = re.compile(r"/(\d{4,})(?:[/?#]|$)", re.IGNORECASE)


_RE_TD_OPEN = re.compile(r"<td(?=[\s>/])", re.IGNORECASE)
_RE_TD_TOKEN = re.compile(r"<(/?)td(?=[\s>/])", re.IGNORECASE)
_RE_FALLBACK_VIEW_PATH = re.compile(r"(?:^|/)view/?$", re.IGNORECASE)
_RE_FALLBACK_QUERY_NO = re.compile(r"(?:^|&)no=(\d+)", re.IGNORECASE)
_RE_FALLBACK_PATH_NO = re.compile(
    r"(?:/(?:board|mgallery(?:/board)?|mini(?:/board)?)/[\w\-]+/|/view/)(\d+)",
    re.IGNORECASE,
)

_RE_CF_TITLE = re.compile(r"<title>\s*Just\s+a\s+moment\.\.\.\s*</title>", re.IGNORECASE)
_RE_ACCESS_ERROR_TITLE = re.compile(
    r"<title>\s*(?:403\s+Forbidden|429\s+Too\s+Many\s+Requests|Access\s+Denied)\s*</title>",
    re.IGNORECASE,
)
_RE_ABNORMAL_ACCESS = re.compile(r"(?:비정상적인|잘못된)\s*(?:접근|요청)입니다", re.IGNORECASE)
_RE_IP_BLOCKED = re.compile(r"(?:접근이\s*차단되었습니다|(?:차단된|제한된)\s*(?:아이피|IP)|매니저가\s*차단)", re.IGNORECASE)
_RE_CAPTCHA_CHALLENGE = re.compile(r"(?:자동\s*방지\s*문자|보안\s*문자를\s*입력|reCAPTCHA|hCaptcha)", re.IGNORECASE)
_RE_MAINTENANCE = re.compile(r"(?:서비스\s*점검\s*중|시스템\s*점검\s*중)", re.IGNORECASE)

_DELETED_PATTERNS: Tuple[Tuple[bool, re.Pattern[str]], ...] = tuple(
    (pat.startswith("alert"), re.compile(pat, re.IGNORECASE))
    for pat in (
        r"alert\s*\(\s*['\"][^'\"]*삭제된\s*게시물",
        r"alert\s*\(\s*['\"][^'\"]*삭제된\s*글",
        r"alert\s*\(\s*['\"][^'\"]*존재하지\s*않는\s*게시물",
        r"alert\s*\(\s*['\"][^'\"]*삭제되었거나\s*존재하지\s*않는",
        r"alert\s*\(\s*['\"][^'\"]*해당\s*게시물이\s*(?:없|삭제)",
        r"alert\s*\(\s*['\"][^'\"]*게시글이\s*삭제",
        r"삭제된\s*게시물입니다",
        r"존재하지\s*않는\s*게시물입니다",
        r"삭제되었거나\s*없는\s*게시물입니다",
        r"해당\s*게시물이\s*없습니다",
        r"요청하신\s*게시물을\s*찾을\s*수\s*없습니다",
        r"관리자에\s*의해\s*삭제된\s*게시글",
        r"작성자에\s*의해\s*삭제된\s*게시글",
    )
)

_RESTRICTED_PATTERNS: Tuple[Tuple[bool, re.Pattern[str]], ...] = tuple(
    (pat.startswith("alert"), re.compile(pat, re.IGNORECASE))
    for pat in (
        r"alert\s*\(\s*['\"][^'\"]*비밀글입니다",
        r"alert\s*\(\s*['\"][^'\"]*접근\s*권한",
        r"alert\s*\(\s*['\"][^'\"]*로그인\s*(?:[이후]\s*)?(?:필요|이용|하십시오|하세요)",
        r"alert\s*\(\s*['\"][^'\"]*성인\s*인증",
        r"로그인이\s*필요한\s*서비스입니다",
        r"로그인\s*후\s*이용\s*(?:가능|바랍니다|하십시오)",
        r"접근\s*권한이\s*없습니다",
        r"성인\s*인증이\s*필요한\s*게시물입니다",
        r"해당\s*갤러리는\s*접근이\s*제한되었습니다",
        r"폐쇄된\s*갤러리입니다",
        r"존재하지\s*않는\s*갤러리입니다",
        r"글쓰기(?:와\s*댓글)?이\s*제한된",
    )
)

_RE_TS_MIN_AGO = re.compile(r"(\d+)\s*분\s*전")
_RE_TS_HR_AGO = re.compile(r"(\d+)\s*시간\s*전")
_RE_TS_DAY_AGO = re.compile(r"(\d+)\s*일\s*전")
_RE_TS_TIME_SEARCH = re.compile(r"(?:(오전|오후|AM|PM)\s*)?(\d{1,2}):(\d{2})(?::(\d{2}))?", re.IGNORECASE)
_RE_TS_KR_DATE = re.compile(
    r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일(?:(?:\s*\([월화수목금토일A-Za-z]+\))?\s*(?:(오전|오후|AM|PM)\s*)?(\d{1,2}):(\d{2})(?::(\d{2}))?)?",
    re.IGNORECASE,
)
_RE_TS_FULL_DATE = re.compile(
    r"(?<!\d)(\d{4})[./\-\s]+(\d{1,2})[./\-\s]+(\d{1,2})\.?(?:(?:[\sT]*\([월화수목금토일A-Za-z]+\))?[\sT]*(?:(오전|오후|AM|PM)\s*)?(\d{1,2}):(\d{2})(?::(\d{2}))?)?",
    re.IGNORECASE,
)
_RE_TS_YYMMDD_DATE = re.compile(
    r"^(?<!\d)(\d{2})[./\-](\d{1,2})[./\-](\d{1,2})\.?(?:(?:[\sT]*\([월화수목금토일A-Za-z]+\))?[\sT]*(?:(오전|오후|AM|PM)\s*)?(\d{1,2}):(\d{2})(?::(\d{2}))?)?$",
    re.IGNORECASE,
)
_RE_TS_AMPM_TIME = re.compile(r"^(오전|오후|AM|PM)\s*(\d{1,2}):(\d{2})(?::(\d{2}))?$", re.IGNORECASE)
_RE_TS_TIME_ONLY = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
_RE_TS_MONTH_DAY = re.compile(
    r"^(\d{1,2})[./\-](\d{1,2})(?:(?:[\sT]*\([월화수목금토일A-Za-z]+\))?[\sT]*(?:(오전|오후|AM|PM)\s*)?(\d{1,2}):(\d{2})(?::(\d{2}))?)?$",
    re.IGNORECASE,
)


def _extract_td_inner_by_class(row_html: str, class_token: str) -> Optional[str]:
    """Extract inner HTML of the first <td> with class_token in strict O(N) time with balanced nested <td> support."""
    if not row_html or not class_token:
        return None
    masked = _mask_comments_and_scripts(row_html)
    pos = 0
    n = len(masked)
    while pos < n:
        m = _RE_TD_OPEN.search(masked, pos)
        if not m:
            return None
        gt_idx = _find_tag_end(masked, m.end())
        if gt_idx == -1:
            return None
        attrs = masked[m.end() : gt_idx]
        body_start = gt_idx + 1
        if _is_self_closing_attrs(attrs) or not _has_class_token(attrs, class_token):
            pos = body_start
            continue
        depth = 1
        scan_pos = body_start
        while scan_pos < n:
            tm = _RE_TD_TOKEN.search(masked, scan_pos)
            if not tm:
                return None
            t_gt = _find_tag_end(masked, tm.end())
            if t_gt == -1:
                return None
            t_attrs = masked[tm.end() : t_gt]
            scan_pos = t_gt + 1
            if tm.group(1):
                depth -= 1
                if depth == 0:
                    return row_html[body_start:tm.start()]
            elif not _is_self_closing_attrs(t_attrs):
                depth += 1
        return None
    return None


def extract_container_content(html_str: str, tag_name: str, class_name: str) -> str:
    """
    Extract the inner content of an HTML container by tracking balanced tag depth.
    Resilient against nested tags of the same name, self-closing tags, unclosed child tags,
    and closing tags inside HTML comments or scripts in O(N) time.
    """
    if not html_str or not isinstance(html_str, str) or not tag_name or not class_name:
        return ""

    masked = _mask_comments_and_scripts(html_str)
    matches = _extract_balanced_from_masked(
        html_str,
        masked,
        tag_name,
        lambda attrs: _has_class_token(attrs, class_name),
        find_all=False,
    )
    return matches[0] if matches else ""


def _is_unconditionally_blocked(html_content: Optional[str]) -> Tuple[bool, str]:
    """Check only unconditional WAF/HTTP block signals (Cloudflare challenge and HTTP error titles)."""
    if not html_content or not isinstance(html_content, str) or not html_content.strip():
        return True, "empty_content"
    if (
        _RE_CF_TITLE.search(html_content)
        or "cf-browser-verification" in html_content
        or "__cf_chl_" in html_content
        or "challenges.cloudflare.com" in html_content
    ):
        return True, "cloudflare_challenge"
    if _RE_ACCESS_ERROR_TITLE.search(html_content):
        return True, "access_denied"
    return False, ""


def is_deleted_or_restricted(html_content: Optional[str]) -> Tuple[bool, str]:
    """
    Check if DCInside HTML indicates the post is deleted, non-existent,
    restricted, member-only, or blocked by anti-scraping / WAF.
    Returns (True, reason) if inaccessible, else (False, "").
    """
    if not html_content or not isinstance(html_content, str) or not html_content.strip():
        return True, "empty_content"

    # 1. Unconditional Cloudflare challenge & explicit HTTP error title blocks
    is_uncond, uncond_reason = _is_unconditionally_blocked(html_content)
    if is_uncond:
        return True, uncond_reason

    # 2. Check if page has actual substantial article body:
    # If a page contains a large article container (> 50 chars), only alert(...) or explicit error titles indicate blocking/deletion
    masked_html = _mask_comments_and_scripts(html_content)
    has_large_body = False
    for body_cls in ("write_div", "writing_view_box", "gallview-contents", "thum-txt", "thum-txtin"):
        found = _extract_balanced_from_masked(
            html_content,
            masked_html,
            "div",
            lambda attrs, tok=body_cls: _has_class_token(attrs, tok),
            find_all=True,
        )
        if any(len(clean_html_text(f)) > 50 for f in found):
            has_large_body = True
            break

    if not has_large_body:
        if _RE_ABNORMAL_ACCESS.search(masked_html):
            return True, "abnormal_access_blocked"
        if _RE_IP_BLOCKED.search(masked_html):
            return True, "ip_blocked"
        if _RE_CAPTCHA_CHALLENGE.search(masked_html):
            return True, "captcha_challenge"
        if _RE_MAINTENANCE.search(masked_html):
            return True, "service_maintenance"

    # Deleted or Non-existent posts
    for is_alert, pat_re in _DELETED_PATTERNS:
        if has_large_body and not is_alert:
            continue
        target_str = html_content if is_alert else masked_html
        if pat_re.search(target_str):
            return True, "deleted_post"

    # 3. Secret / Restricted / Member-only posts
    for is_alert, pat_re in _RESTRICTED_PATTERNS:
        if has_large_body and not is_alert:
            continue
        target_str = html_content if is_alert else masked_html
        if pat_re.search(target_str):
            return True, "restricted_post"

    return False, ""


def _normalize_iso_timestamp(raw_date_str: Optional[str]) -> str:
    """Normalize timestamp into ISO-8601 string with UTC timezone."""
    if not raw_date_str or not isinstance(raw_date_str, str):
        return datetime.datetime.now(datetime.timezone.utc).isoformat()

    raw = raw_date_str.strip()
    if not raw:
        return datetime.datetime.now(datetime.timezone.utc).isoformat()

    now = datetime.datetime.now(datetime.timezone.utc)

    # 1. Try ISO-8601 parsing directly if format matches
    if "T" in raw or (raw.count("-") >= 2 and ":" in raw):
        try:
            clean_iso = re.sub(r"[zZ]$", "+00:00", raw)
            dt = datetime.datetime.fromisoformat(clean_iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt.astimezone(datetime.timezone.utc).isoformat()
        except (ValueError, TypeError, OverflowError):
            pass

    # 2. Relative times: "방금", "10분 전", "1시간 전", "어제", "그저께"
    if "방금" in raw:
        return now.isoformat()
    rel_min = _RE_TS_MIN_AGO.search(raw)
    if rel_min:
        try:
            return (now - datetime.timedelta(minutes=int(rel_min.group(1)))).isoformat()
        except (ValueError, OverflowError):
            return now.isoformat()
    rel_hour = _RE_TS_HR_AGO.search(raw)
    if rel_hour:
        try:
            return (now - datetime.timedelta(hours=int(rel_hour.group(1)))).isoformat()
        except (ValueError, OverflowError):
            return now.isoformat()
    rel_day = _RE_TS_DAY_AGO.search(raw)
    if rel_day:
        try:
            return (now - datetime.timedelta(days=int(rel_day.group(1)))).isoformat()
        except (ValueError, OverflowError):
            return now.isoformat()
    if raw == "그저께":
        return (now - datetime.timedelta(days=2)).isoformat()
    if "어제" in raw:
        yesterday = now - datetime.timedelta(days=1)
        time_part = _RE_TS_TIME_SEARCH.search(raw)
        if time_part:
            try:
                meridiem = time_part.group(1).upper() if time_part.group(1) else None
                h = int(time_part.group(2))
                if meridiem in ("오후", "PM") and h < 12:
                    h += 12
                elif meridiem in ("오전", "AM") and h == 12:
                    h = 0
                m = int(time_part.group(3))
                s = int(time_part.group(4)) if time_part.group(4) else 0
                return yesterday.replace(hour=h, minute=m, second=s, microsecond=0).isoformat()
            except (ValueError, OverflowError):
                return yesterday.isoformat()
        return yesterday.isoformat()

    # 2b. Korean format with 년, 월, 일: "2026년 9월 8일 (화) 오후 02:15"
    kr_date = _RE_TS_KR_DATE.search(raw)
    if kr_date:
        try:
            y = int(kr_date.group(1))
            m = int(kr_date.group(2))
            d = int(kr_date.group(3))
            meridiem = kr_date.group(4).upper() if kr_date.group(4) else None
            h = int(kr_date.group(5)) if kr_date.group(5) is not None else 12
            if meridiem in ("오후", "PM") and h < 12:
                h += 12
            elif meridiem in ("오전", "AM") and h == 12:
                h = 0
            mi = int(kr_date.group(6)) if kr_date.group(6) is not None else 0
            s = int(kr_date.group(7)) if kr_date.group(7) is not None else 0
            dt = datetime.datetime(y, m, d, h, mi, s, tzinfo=datetime.timezone.utc)
            return dt.isoformat()
        except (ValueError, OverflowError):
            return now.isoformat()

    # 3. Full timestamp: "2026-09-08 10:11:21" or "2026.09.08 (화) 오후 10:11" or "2026.9.8"
    full_match = _RE_TS_FULL_DATE.search(raw)
    if full_match:
        try:
            year = int(full_match.group(1))
            month = int(full_match.group(2))
            day = int(full_match.group(3))
            meridiem = full_match.group(4).upper() if full_match.group(4) else None
            hour = int(full_match.group(5)) if full_match.group(5) is not None else 12
            if meridiem in ("오후", "PM") and hour < 12:
                hour += 12
            elif meridiem in ("오전", "AM") and hour == 12:
                hour = 0
            minute = int(full_match.group(6)) if full_match.group(6) is not None else 0
            second = int(full_match.group(7)) if full_match.group(7) is not None else 0
            dt = datetime.datetime(year, month, day, hour, minute, second, tzinfo=datetime.timezone.utc)
            return dt.isoformat()
        except (ValueError, OverflowError):
            return now.isoformat()

    # 4. Case: "YY/MM/DD" or "YY.MM.DD"
    yymmdd_match = _RE_TS_YYMMDD_DATE.match(raw)
    if yymmdd_match:
        try:
            yy = int(yymmdd_match.group(1))
            year = 2000 + yy if yy < 70 else 1900 + yy
            month = int(yymmdd_match.group(2))
            day = int(yymmdd_match.group(3))
            meridiem = yymmdd_match.group(4).upper() if yymmdd_match.group(4) else None
            hour = int(yymmdd_match.group(5)) if yymmdd_match.group(5) is not None else 12
            if meridiem in ("오후", "PM") and hour < 12:
                hour += 12
            elif meridiem in ("오전", "AM") and hour == 12:
                hour = 0
            minute = int(yymmdd_match.group(6)) if yymmdd_match.group(6) is not None else 0
            second = int(yymmdd_match.group(7)) if yymmdd_match.group(7) is not None else 0
            dt = datetime.datetime(year, month, day, hour, minute, second, tzinfo=datetime.timezone.utc)
            return dt.isoformat()
        except (ValueError, OverflowError):
            return now.isoformat()

    # 5. Time only: "10:11" or "10:11:20" or "오후 02:15"
    ampm_time = _RE_TS_AMPM_TIME.match(raw)
    if ampm_time:
        try:
            meridiem = ampm_time.group(1).upper()
            hour = int(ampm_time.group(2))
            minute = int(ampm_time.group(3))
            second = int(ampm_time.group(4)) if ampm_time.group(4) else 0
            if meridiem in ("오후", "PM") and hour < 12:
                hour += 12
            elif meridiem in ("오전", "AM") and hour == 12:
                hour = 0
            dt = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
            return dt.isoformat()
        except (ValueError, OverflowError):
            return now.isoformat()

    time_match = _RE_TS_TIME_ONLY.match(raw)
    if time_match:
        try:
            hour = int(time_match.group(1))
            minute = int(time_match.group(2))
            second = int(time_match.group(3)) if time_match.group(3) is not None else 0
            dt = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
            return dt.isoformat()
        except (ValueError, OverflowError):
            return now.isoformat()

    # 6. Month-day: "09.08" or "09.08 10:11"
    md_match = _RE_TS_MONTH_DAY.match(raw)
    if md_match:
        try:
            month = int(md_match.group(1))
            day = int(md_match.group(2))
            meridiem = md_match.group(3).upper() if md_match.group(3) else None
            hour = int(md_match.group(4)) if md_match.group(4) is not None else 12
            if meridiem in ("오후", "PM") and hour < 12:
                hour += 12
            elif meridiem in ("오전", "AM") and hour == 12:
                hour = 0
            minute = int(md_match.group(5)) if md_match.group(5) is not None else 0
            second = int(md_match.group(6)) if md_match.group(6) is not None else 0
            # Year rollover guard: roll back year if month/day would land meaningfully in the future
            year = now.year - 1 if (now.month == 1 and month >= 11) else now.year
            try:
                dt = datetime.datetime(year, month, day, hour, minute, second, tzinfo=datetime.timezone.utc)
            except ValueError:
                if month == 2 and day == 29:
                    dt = None
                    for offset in range(1, 9):
                        try:
                            dt = datetime.datetime(now.year - offset, month, day, hour, minute, second, tzinfo=datetime.timezone.utc)
                            break
                        except ValueError:
                            continue
                    if dt is None:
                        raise
                else:
                    raise
            if year == now.year and dt > now + datetime.timedelta(days=1):
                if month == 2 and day == 29:
                    rolled = None
                    for offset in range(1, 9):
                        try:
                            rolled = dt.replace(year=now.year - offset)
                            break
                        except ValueError:
                            continue
                    if rolled is None:
                        raise ValueError("No valid leap year found")
                    dt = rolled
                else:
                    dt = dt.replace(year=now.year - 1)
            return dt.isoformat()
        except (ValueError, OverflowError):
            return now.isoformat()

    return now.isoformat()


class DCInsideCrawler(BaseCrawler):
    """
    Crawler for DCInside galleries.
    Handles UTF-8 search queries, gallery pagination across car_new1 and electriccar,
    ub-content list parsing, write_div post body extraction, and AJAX comment extraction
    using e_s_n_o session tokens.
    """

    def __init__(
        self,
        client: Optional[SafeHttpClient] = None,
        min_delay: float = 1.5,
        max_delay: float = 3.5,
        max_retries: int = 3,
        timeout: Union[float, Tuple[float, float]] = 15.0,
        connect_timeout: Optional[float] = None,
        read_timeout: Optional[float] = None,
        enable_cache: bool = True,
        cache_fallback: bool = True,
    ):
        self.min_delay = min_delay
        self.max_delay = max_delay
        owns_client = client is None
        if client is None:
            client = SafeHttpClient(
                min_delay=min_delay,
                max_delay=max_delay,
                max_retries=max_retries,
                timeout=timeout,
                connect_timeout=connect_timeout,
                read_timeout=read_timeout,
                enable_cache=enable_cache,
                cache_fallback=cache_fallback,
            )
        try:
            super().__init__(
                client=client,
                timeout=timeout,
                connect_timeout=connect_timeout,
                read_timeout=read_timeout,
                base_url=DC_BASE_URL,
                enable_cache=enable_cache,
                cache_fallback=cache_fallback,
            )
        except Exception:
            if owns_client and hasattr(client, "close"):
                try:
                    client.close()
                except Exception:
                    pass
            raise
        self._owns_client = owns_client
        self.platform = "dcinside"

    def load_seed_posts(self, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """Load fallback records for DCInside from seed data files."""
        return self.load_seed_fallback(platform_name="dcinside", limit=limit)

    def is_deleted_or_restricted(self, html_content: Optional[str]) -> Tuple[bool, str]:
        """Proxy check for deleted, restricted, or blocked pages."""
        return is_deleted_or_restricted(html_content)

    def ensure_warm_up(self, base_url: Optional[Union[str, bool]] = None, force: bool = False) -> bool:
        """Warm up session cookies on DCInside base URL if not already done."""
        if isinstance(base_url, bool):
            force = base_url
            base_url = None
        target_url = (base_url.strip() if isinstance(base_url, str) and base_url.strip() else None) or DC_BASE_URL
        if (not self._warmed_up or force) and target_url:
            target_clean = target_url.strip()
            is_safe, reason = _is_safe_client_url(self.client, target_clean)
            if not is_safe:
                logger.warning(f"Blocked unsafe DCInside warm-up URL {target_clean!r}: {reason}")
                return False
            success = True
            try:
                if self.client and hasattr(self.client, "warm_up_session"):
                    res = self.client.warm_up_session(target_clean)
                    success = bool(res) if res is not None else True
            except Exception as e:
                logger.warning(f"DCInside warm_up_session notice: {e}")
                success = False
            self._warmed_up = True
            return success
        return self._warmed_up

    def get_gallery_prefix(self, gallery_id: str) -> str:
        """Determine URL route prefix for the gallery (board, mini/board, mgallery/board)."""
        gid = str(gallery_id or "").strip().lower()
        info = DC_GALLERIES.get(gid)
        if info:
            return info["prefix"]
        # Default heuristic: fallback to mgallery/board for unknown minor galleries
        return "board" if gid == "car_new1" else "mgallery/board"

    def build_list_url(self, gallery_id: str, page: int = 1) -> str:
        """Build standard gallery list URL."""
        prefix = self.get_gallery_prefix(gallery_id)
        gid = urllib.parse.quote(_strip_lone_surrogates(str(gallery_id or "").strip()), safe="")
        eff_page = _normalize_pages(page, default=1, max_pages=100000)
        return f"{DC_BASE_URL}/{prefix}/lists/?id={gid}&page={eff_page}"

    def build_search_url(self, gallery_id: str, keyword: str, page: int = 1) -> str:
        """Build UTF-8 encoded search URL."""
        prefix = self.get_gallery_prefix(gallery_id)
        gid = urllib.parse.quote(_strip_lone_surrogates(str(gallery_id or "").strip()), safe="")
        eff_page = _normalize_pages(page, default=1, max_pages=100000)
        kw_str = _strip_lone_surrogates(str(keyword)) if keyword is not None else ""
        encoded_kw = urllib.parse.quote(kw_str, safe="")
        return (
            f"{DC_BASE_URL}/{prefix}/lists/?"
            f"id={gid}&s_type=search_subject_memo&s_keyword={encoded_kw}&page={eff_page}"
        )

    def build_post_url(self, gallery_id: str, post_id: str) -> str:
        """Build canonical desktop view URL for a post."""
        prefix = self.get_gallery_prefix(gallery_id)
        gid = urllib.parse.quote(_strip_lone_surrogates(str(gallery_id or "").strip()), safe="")
        pid = urllib.parse.quote(_strip_lone_surrogates(str(post_id or "").strip()), safe="")
        return f"{DC_BASE_URL}/{prefix}/view/?id={gid}&no={pid}"

    def parse_gallery_list(self, html_content: str, gallery_id: str) -> List[Dict[str, Any]]:
        """
        Extract post items from DCInside gallery list HTML.
        Specifically searches for table rows with class ub-content:
          <tr class="ub-content us-post" data-no="11503496">
            ...
            <td class="gall_tit ub-word"><a href="...">제목</a></td>
            <td class="gall_date" title="2026-09-08 10:11:21">10:11</td>
          </tr>
        Resilient against attribute order, single/double quotes, and malformed tags.
        """
        if not html_content or not isinstance(html_content, str):
            return []

        # Check unconditional block signals up front; defer heuristic body-text block checks
        # until after row extraction so thread titles quoting block phrases do not trip WAF detection.
        is_uncond_blocked, uncond_reason = _is_unconditionally_blocked(html_content)
        if is_uncond_blocked:
            if uncond_reason == "cloudflare_challenge":
                logger.warning(f"DCInside list page blocked by anti-scraping: {uncond_reason}")
            return []

        scan_html = _mask_comments_and_scripts(html_content)
        tr_scan_html = _slice_to_last_close_tag(scan_html, "</tr")
        items: List[Dict[str, Any]] = []
        seen_nos = set()

        # Scan top-level <tr> rows having ub-content class non-overlappingly in strict O(N) time
        matches: List[Tuple[str, str]] = []
        if tr_scan_html:
            matches = _extract_balanced_elements_from_masked(
                tr_scan_html,
                tr_scan_html,
                "tr",
                lambda attrs: _has_class_token(attrs, "ub-content"),
                find_all=True,
            )

        for tr_attrs, row_html in matches:
            no_m = re.search(r'\bdata-no=["\']?(\d+)["\']?', tr_attrs, re.IGNORECASE)
            post_no = no_m.group(1) if no_m else ""

            gall_num_inner = _extract_td_inner_by_class(row_html, "gall_num")
            gall_num_text = clean_html_text(gall_num_inner).strip() if gall_num_inner is not None else ""

            # Check if post_no can be extracted from gall_num cell or href inside row
            if not post_no:
                if gall_num_text.isdigit():
                    post_no = gall_num_text
                else:
                    href_no = RE_POST_NO.search(row_html) or RE_POST_NO.search(_unescape_url_entities(row_html)) or RE_POST_PATH_NO.search(row_html)
                    if href_no:
                        post_no = href_no.group(1)

            if not post_no or post_no in seen_nos:
                continue

            # Detect genuine notice row: class ub-notice or gall_num having "공지" / "설문" / "AD"
            is_notice = (
                "ub-notice" in tr_attrs.lower()
                or "ub-notice" in row_html[:200].lower()
                or gall_num_text.upper() in ("공지", "설문", "AD")
            )
            if is_notice:
                continue

            # Extract title & href from gall_tit cell
            tit_cell_html = _extract_td_inner_by_class(row_html, "gall_tit") or row_html

            # Find all anchor tags inside gall_tit in O(N) time
            anchors = [(a_attrs, a_inner) for _, a_attrs, a_inner in _iter_tag_elements(tit_cell_html, tit_cell_html, "a", allow_nesting=False)]
            raw_href = ""
            raw_title = ""

            def _is_valid_list_href(href_str: str) -> bool:
                if not href_str:
                    return True
                if any(ord(c) < 32 or ord(c) == 127 for c in href_str):
                    return False
                try:
                    scheme = urllib.parse.urlsplit(href_str).scheme.lower()
                except ValueError:
                    return False
                return not scheme or scheme in ("http", "https")

            if anchors:
                best_anchor = None
                # Prefer anchor linking directly to post view (containing view, no=, or post_no)
                for a_attrs, a_inner in anchors:
                    raw_attr_href = _extract_attr_value(a_attrs, "href") or ""
                    href_val = _unescape_url_entities(raw_attr_href.strip()).strip()
                    a_attrs_lower = a_attrs.lower()
                    if "reply_num" in a_attrs_lower or "reply_numbox" in a_attrs_lower:
                        continue
                    if not _is_valid_list_href(href_val):
                        continue
                    if "view" in href_val or "no=" in href_val or (post_no and post_no in href_val):
                        stripped_inner = _strip_elements_by_class(a_inner, ("span", "em", "a"), "reply_num")
                        if clean_html_text(stripped_inner).strip():
                            best_anchor = (href_val, a_inner)
                            break

                if not best_anchor:
                    # Pick non-reply anchor with longest text
                    candidates = []
                    for a_attrs, a_inner in anchors:
                        a_attrs_lower = a_attrs.lower()
                        if "reply_num" in a_attrs_lower or "reply_numbox" in a_attrs_lower:
                            continue
                        raw_attr_href = _extract_attr_value(a_attrs, "href") or ""
                        href_val = _unescape_url_entities(raw_attr_href.strip()).strip()
                        if not _is_valid_list_href(href_val):
                            continue
                        candidates.append((href_val, a_inner))
                    if candidates:
                        best_anchor = max(candidates, key=lambda c: len(clean_html_text(c[1])))

                if best_anchor:
                    raw_href, raw_title = best_anchor

            if not raw_title:
                continue

            # Strip nested reply count elements from title
            raw_title = _strip_elements_by_class(raw_title, ("span", "em", "a"), "reply_num")
            clean_title = clean_html_text(raw_title)

            # Extra HTML entity unescape if entities remain
            if clean_title and "&" in clean_title and re.search(r"&[a-zA-Z#0-9]+;", clean_title):
                clean_title = html.unescape(clean_title)
            clean_title = _strip_lone_surrogates(clean_title.replace("\xa0", " ")).strip()

            # Skip empty or notice titles (e.g. starting with [공지])
            if not clean_title or len(clean_title) < 2 or clean_title.startswith("[공지]") or clean_title.startswith("공지:"):
                continue

            seen_nos.add(post_no)

            # Extract full title date if present (handle arbitrary attribute order in O(N) time)
            raw_date = ""
            for _, _, _, td_attrs in _iter_open_tags(row_html, "td"):
                if _has_class_token(td_attrs, "gall_date"):
                    t_attr = _extract_attr_value(td_attrs, "title") or _extract_attr_value(td_attrs, "datetime")
                    if t_attr and t_attr.strip():
                        raw_date = t_attr.strip()
                        break
            if not raw_date:
                date_inner = _extract_td_inner_by_class(row_html, "gall_date")
                if date_inner:
                    raw_date = clean_html_text(date_inner)

            created_at_iso = _normalize_iso_timestamp(raw_date)
            full_url = self.build_post_url(gallery_id, post_no)

            items.append({
                "post_id": post_no,
                "gallery_id": _strip_lone_surrogates(str(gallery_id or "")),
                "url": full_url,
                "title": clean_title,
                "created_at": created_at_iso,
            })

        # Fallback if ub-content wasn't strictly found (e.g. mobile or alternative layout)
        if not items and not matches:
            a_scan_html = _slice_to_last_close_tag(scan_html, "</a")
            if a_scan_html:
                for _, a_attrs, raw_title in _iter_tag_elements(a_scan_html, a_scan_html, "a", allow_nesting=False):
                    a_attrs_lower = a_attrs.lower()
                    if "reply_num" in a_attrs_lower or "reply_numbox" in a_attrs_lower:
                        continue
                    raw_attr_href = _extract_attr_value(a_attrs, "href") or ""
                    full_href = _unescape_url_entities(raw_attr_href.strip()).strip()
                    if not full_href or any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in full_href):
                        continue
                    try:
                        parsed_href = urllib.parse.urlsplit(full_href)
                        _ = parsed_href.port
                    except ValueError:
                        continue
                    alt_scheme = parsed_href.scheme.lower()
                    if alt_scheme and alt_scheme not in ("http", "https"):
                        continue
                    if full_href.startswith("//") or full_href.lower().startswith(("http://", "https://")):
                        cand_url = f"https:{full_href}" if full_href.startswith("//") else full_href
                        try:
                            parsed_alt = urllib.parse.urlsplit(cand_url)
                            _ = parsed_alt.port
                        except ValueError:
                            continue
                        if _has_unsafe_authority(parsed_alt):
                            continue
                        alt_host = (parsed_alt.hostname or "").lower().rstrip(".")
                        if not (alt_host == "dcinside.com" or alt_host.endswith(".dcinside.com")):
                            continue
                    no_m = None
                    if parsed_href.query and _RE_FALLBACK_VIEW_PATH.search(parsed_href.path):
                        no_m = _RE_FALLBACK_QUERY_NO.search(parsed_href.query)
                    if not no_m and parsed_href.path:
                        no_m = _RE_FALLBACK_PATH_NO.search(parsed_href.path)
                    if not no_m:
                        continue
                    post_no = no_m.group(1)
                    if post_no in seen_nos:
                        continue
                    # Strip reply numbers
                    raw_title = _strip_elements_by_class(raw_title, ("span", "em", "a"), "reply_num")
                    clean_title = clean_html_text(raw_title)
                    if clean_title and "&" in clean_title and re.search(r"&[a-zA-Z#0-9]+;", clean_title):
                        clean_title = html.unescape(clean_title)
                    clean_title = _strip_lone_surrogates(clean_title.replace("\xa0", " ")).strip()
                    if not clean_title or len(clean_title) < 2 or clean_title.startswith("[공지]") or clean_title.startswith("공지:"):
                        continue
                    seen_nos.add(post_no)
                    items.append({
                        "post_id": post_no,
                        "gallery_id": _strip_lone_surrogates(str(gallery_id or "")),
                        "url": self.build_post_url(gallery_id, post_no),
                        "title": clean_title,
                        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    })

        if not items:
            is_blocked, reason = is_deleted_or_restricted(html_content)
            if is_blocked and reason in (
                "cloudflare_challenge",
                "abnormal_access_blocked",
                "ip_blocked",
                "captcha_challenge",
                "access_denied",
            ):
                logger.warning(f"DCInside list page blocked by anti-scraping: {reason}")
                return []

        return items

    def extract_esno_token(self, html_content: str) -> Optional[str]:
        """
        Extract the e_s_n_o session token required for DCInside AJAX comments.
        Handles arbitrary attribute order (<input value="..." id="e_s_n_o">) in O(N) time.
        """
        if not html_content or not isinstance(html_content, str):
            return None
        if "e_s_n_o" not in html_content.lower():
            return None

        masked_html = _mask_comments_and_scripts(html_content)
        for _, _, _, attrs in _iter_open_tags(masked_html, "input"):
            input_id = (_extract_attr_value(attrs, "id") or "").strip().lower()
            input_name = (_extract_attr_value(attrs, "name") or "").strip().lower()
            if input_id == "e_s_n_o" or input_name == "e_s_n_o":
                val = _extract_attr_value(attrs, "value")
                if val:
                    return _strip_lone_surrogates(html.unescape(val))

        match = re.search(r'e_s_n_o\s*[:=]\s*["\']([^"\']+)["\']', html_content)
        return _strip_lone_surrogates(match.group(1)) if match else None

    def fetch_ajax_comments(
        self,
        gallery_id: str,
        post_id: str,
        e_s_n_o: str,
        post_url: str,
        timeout: Optional[Union[float, Tuple[float, float]]] = None,
    ) -> List[str]:
        """
        Fetch dynamic comments via DCInside internal AJAX comment endpoint:
        POST https://gall.dcinside.com/{prefix}/comment/
        """
        if not e_s_n_o or not str(e_s_n_o).strip() or post_id is None or str(post_id).strip() == "" or not gallery_id:
            return []

        prefix = self.get_gallery_prefix(gallery_id)
        ajax_url = f"{DC_BASE_URL}/{prefix}/comment/"
        is_safe, reason = _is_safe_client_url(self.client, ajax_url)
        if not is_safe:
            logger.warning(f"SSRF defense blocked DC AJAX comment URL {ajax_url!r}: {reason}")
            return []

        form_data = {
            "id": str(gallery_id),
            "no": str(post_id),
            "cmt_id": str(gallery_id),
            "cmt_no": str(post_id),
            "e_s_n_o": str(e_s_n_o),
            "comment_page": "1",
        }

        eff_referer = _sanitize_referer(post_url) or f"{DC_BASE_URL}/"
        eff_timeout = self._resolve_timeout_arg(timeout)
        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Referer": eff_referer,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Accept": "application/json, text/javascript, */*; q=0.01",
        }

        try:
            if not self.client:
                return []
            resp = self.client.post(
                ajax_url,
                data=form_data,
                headers=headers,
                referer=eff_referer,
                timeout=eff_timeout,
            )
            if resp and isinstance(resp, (tuple, list)) and len(resp) >= 2:
                status, text = resp[0], resp[1]
                if isinstance(text, (bytes, bytearray, memoryview)):
                    text = robust_decode(text)
                if status == 200 and text:
                    return self.parse_comment_json(text)
        except Exception as e:
            logger.warning(f"Failed to fetch DC AJAX comments ({gallery_id}/{post_id}): {e}")

        return []

    def parse_comment_json(self, json_text: str) -> List[str]:
        """Parse comment strings from DCInside comment API JSON response."""
        comments: List[str] = []
        if not json_text or not isinstance(json_text, str):
            return comments

        try:
            data = json.loads(json_text)
            # Response may contain a list of comments under 'comments', 'comment_list', 'data' or direct list
            items = []
            if isinstance(data, dict):
                items = data.get("comments") or data.get("comment_list") or data.get("data") or []
                if isinstance(items, dict):
                    items = list(items.values())
            elif isinstance(data, list):
                items = data

            if not isinstance(items, list):
                return comments

            def _is_deleted_comment(entry: Dict[str, Any]) -> bool:
                if str(entry.get("del_yn") or "").strip().upper() == "Y":
                    return True
                is_del = entry.get("is_delete")
                if isinstance(is_del, bool):
                    return is_del
                if isinstance(is_del, int):
                    return is_del != 0
                if isinstance(is_del, float):
                    return math.isfinite(is_del) and is_del != 0
                if isinstance(is_del, str):
                    return is_del.strip().lower() in ("1", "y", "yes", "true")
                return False

            def _extract_valid_comment(entry: Dict[str, Any]) -> Optional[str]:
                if _is_deleted_comment(entry):
                    return None
                memo = str(entry.get("memo") or entry.get("comment_memo") or entry.get("msg") or entry.get("content") or "")
                cleaned = clean_html_text(memo)
                if cleaned and "&" in cleaned and re.search(r"&[a-zA-Z#0-9]+;", cleaned):
                    cleaned = html.unescape(cleaned)
                cleaned = _strip_lone_surrogates(cleaned)
                if (
                    cleaned
                    and len(cleaned) >= 2
                    and not cleaned.strip().startswith(("보이스리플", "[보이스리플]", "(보이스리플)"))
                    and "삭제된 댓글입니다" not in cleaned
                ):
                    return cleaned
                return None

            for item in items:
                if not isinstance(item, dict):
                    continue
                valid_text = _extract_valid_comment(item)
                if valid_text:
                    comments.append(valid_text)

                # Check sub_comments or replies
                sub_items = item.get("sub_comments") or item.get("replies")
                if isinstance(sub_items, dict):
                    sub_items = list(sub_items.values())
                if isinstance(sub_items, list):
                    for sub in sub_items:
                        if not isinstance(sub, dict):
                            continue
                        sub_valid = _extract_valid_comment(sub)
                        if sub_valid:
                            comments.append(sub_valid)
        except Exception as e:
            logger.debug(f"JSON comment parse notice: {e}")

        return comments

    @staticmethod
    def _extract_balanced_comments(masked_html: str) -> List[str]:
        """Extract inner HTML of comment containers (p/dd/span/div) using balanced tag depth in O(N) time."""
        return _extract_balanced_from_masked(
            masked_html,
            masked_html,
            ("p", "dd", "span", "div"),
            lambda attrs: any(_has_class_token(attrs, tok) for tok in ("usertxt", "txt", "comment_memo")),
            find_all=True,
        )

    def parse_post_detail(
        self,
        html_content: str,
        post_url: str,
        gallery_id: str = "car_new1",
        post_id: str = "",
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """
        Extract article title, author, date, write_div content, and comments.
        Returns a dictionary adhering to PROJECT.md § Interface Contracts:
        {
          "platform": "dcinside",
          "post_id": str,
          "url": str,
          "title": str,
          "content": str,
          "comments": list[str],
          "created_at": str (ISO-8601)
        }
        """
        # 1. Post ID - zero falsy guard and multi-format URL inspection
        norm_post_url = _unescape_url_entities(str(post_url)) if post_url else ""
        eff_post_id = str(post_id).strip() if post_id is not None else ""
        if not eff_post_id and norm_post_url:
            no_match = RE_POST_NO.search(norm_post_url)
            if not no_match:
                no_match = RE_POST_PATH_NO.search(norm_post_url)
            if not no_match:
                no_match = RE_POST_NUMERIC.search(norm_post_url)
            eff_post_id = no_match.group(1) if no_match else ""

        # Auto-detect gallery_id from URL if left default or blank
        eff_gallery_id = str(gallery_id or "").strip().lower()
        if (not eff_gallery_id or eff_gallery_id == "car_new1") and norm_post_url:
            gid_m = re.search(r"[?&]id=([a-zA-Z0-9_-]+)", norm_post_url, re.IGNORECASE)
            if not gid_m:
                gid_m = re.search(r"/(?:board|mgallery/board|mini/board)/([a-zA-Z0-9_-]+)/\d+", norm_post_url, re.IGNORECASE)
            if gid_m:
                eff_gallery_id = gid_m.group(1).lower()
        if not eff_gallery_id:
            eff_gallery_id = "car_new1"

        safe_post_url = _strip_lone_surrogates(str(post_url) if post_url is not None else "")
        if not html_content or not isinstance(html_content, str) or not html_content.strip():
            return {
                "platform": "dcinside",
                "post_id": _strip_lone_surrogates(eff_post_id),
                "url": safe_post_url,
                "title": "",
                "content": "",
                "comments": [],
                "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "author": "",
                "gallery_id": _strip_lone_surrogates(eff_gallery_id),
                "is_deleted": True,
                "status": "empty_content",
            }

        # Check for deleted / secret / restricted / Cloudflare challenge page
        is_blocked, block_reason = is_deleted_or_restricted(html_content)
        if is_blocked:
            return {
                "platform": "dcinside",
                "post_id": _strip_lone_surrogates(eff_post_id),
                "url": safe_post_url,
                "title": "",
                "content": "",
                "comments": [],
                "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "author": "",
                "gallery_id": _strip_lone_surrogates(eff_gallery_id),
                "is_deleted": block_reason == "deleted_post",
                "is_restricted": block_reason in ("restricted_post", "cloudflare_challenge", "abnormal_access_blocked", "ip_blocked", "captcha_challenge"),
                "status": block_reason,
            }

        # Mask comments/scripts for DOM metadata extraction (keep raw html_content for e_s_n_o token)
        masked_html = _mask_comments_and_scripts(html_content)

        # 2. Title - resilient against attribute order, tag structures, empty leading tags, and multi-class declarations (O(N))
        title = ""
        title_tags = ("span", "div", "h1", "h2", "h3", "h4", "h5", "h6", "p")
        for raw_cand in _extract_balanced_from_masked(
            html_content, masked_html, title_tags, lambda a: _has_class_token(a, "title_subject"), find_all=True
        ):
            candidate = clean_html_text(raw_cand)
            if candidate:
                title = candidate
                break
        if not title and "title_headtext" in masked_html.lower():
            sib_open_re = re.compile(r"\s*<(span|div|h[1-6]|p)(?=[\s>])", re.IGNORECASE)
            for htag, _, body_start, attrs in _iter_open_tags(masked_html, title_tags):
                if _is_self_closing_attrs(attrs) or not _has_class_token(attrs, "title_headtext"):
                    continue
                htag_token_re = re.compile(rf"<(/?){re.escape(htag)}(?=[\s>/])", re.IGNORECASE)
                depth = 1
                scan_pos = body_start
                after_head = -1
                n_masked = len(masked_html)
                while scan_pos < n_masked:
                    tm = htag_token_re.search(masked_html, scan_pos)
                    if not tm:
                        break
                    t_gt = _find_tag_end(masked_html, tm.end())
                    if t_gt == -1:
                        break
                    t_attrs = masked_html[tm.end() : t_gt]
                    scan_pos = t_gt + 1
                    if tm.group(1):
                        depth -= 1
                        if depth == 0:
                            after_head = scan_pos
                            break
                    elif not _is_self_closing_attrs(t_attrs):
                        depth += 1
                if after_head != -1:
                    sib_m = sib_open_re.match(masked_html, after_head)
                    if sib_m:
                        sib_slice_orig = html_content[after_head:]
                        sib_slice_masked = masked_html[after_head:]
                        sib_cands = _extract_balanced_from_masked(
                            sib_slice_orig, sib_slice_masked, sib_m.group(1), lambda _a: True, find_all=False
                        )
                        if sib_cands:
                            candidate = clean_html_text(sib_cands[0])
                            if candidate:
                                title = candidate
                break
        if not title:
            for raw_cand in _extract_balanced_from_masked(
                html_content,
                masked_html,
                ("h1", "h2", "h3", "h4", "h5", "h6", "div", "span"),
                lambda a: _has_class_token(a, "tit") or _has_class_token(a, "gallview-tit-box"),
                find_all=True,
            ):
                candidate = clean_html_text(raw_cand)
                if candidate:
                    title = candidate
                    break
        if not title:
            og_title = _extract_meta_content(masked_html, ("og:title",))
            if og_title:
                candidate = clean_html_text(og_title)
                if candidate:
                    title = candidate
        if not title:
            for _, _, raw_t in _iter_tag_elements(html_content, masked_html, "title", allow_nesting=False):
                clean_t = clean_html_text(raw_t)
                # Strip gallery suffix non-greedily without deleting title subtitles with dashes
                clean_t = re.sub(
                    r"[-|:](?=[^-\n|:]*(?:갤러리|디시인사이드|dcinside))[^-\n|:]*$",
                    "",
                    clean_t,
                    flags=re.IGNORECASE,
                ).strip()
                if clean_t:
                    title = clean_t
                    break

        if title and "&" in title and re.search(r"&[a-zA-Z#0-9]+;", title):
            title = html.unescape(title)
        title = _strip_lone_surrogates(title.replace("\xa0", " ")).strip()

        # 3. Author & Date
        author = ""
        writer_divs = _extract_balanced_from_masked(
            html_content, masked_html, "div", lambda a: _has_class_token(a, "gall_writer"), find_all=False
        )
        writer_tds = (
            _extract_balanced_from_masked(
                html_content, masked_html, "td", lambda a: _has_class_token(a, "gall_writer"), find_all=False
            )
            if not writer_divs
            else []
        )
        writer_scope_html = (writer_divs[0] if writer_divs else "") or (writer_tds[0] if writer_tds else "")

        def _find_author_in_scope(scope_html: str, masked_scope: str) -> str:
            if not scope_html:
                return ""
            for raw_nick in _extract_balanced_from_masked(
                scope_html, masked_scope, "span", lambda a: _has_class_token(a, "nickname"), find_all=True
            ):
                cand = clean_html_text(raw_nick)
                if cand:
                    return cand
            for _, _, _, attrs in _iter_open_tags(masked_scope, ("span", "div", "td", "li", "a")):
                dn = _extract_attr_value(attrs, "data-nick")
                if dn:
                    cand = clean_html_text(dn)
                    if cand:
                        return cand
            return ""

        if writer_scope_html:
            masked_writer = _mask_comments_and_scripts(writer_scope_html)
            author = _find_author_in_scope(writer_scope_html, masked_writer)
        if not author:
            author = _find_author_in_scope(html_content, masked_html)
        if not author:
            for raw_w in _extract_balanced_from_masked(
                html_content, masked_html, "span", lambda a: _has_class_token(a, "writer"), find_all=True
            ):
                cand = clean_html_text(raw_w)
                if cand:
                    author = cand
                    break

        ip_search_scope = writer_scope_html or masked_html.split("write_div", 1)[0].split("gallview-contents", 1)[0]
        ip_masked = _mask_comments_and_scripts(ip_search_scope) if writer_scope_html else ip_search_scope
        for raw_ip in _extract_balanced_from_masked(
            ip_search_scope, ip_masked, "span", lambda a: _has_class_token(a, "ip"), find_all=False
        ):
            ip_text = clean_html_text(raw_ip).strip()
            ip_m = re.fullmatch(r"\(([0-9.*]+)\)", ip_text)
            if ip_m and ip_m.group(1) not in author:
                author = f"{author or 'ㅇㅇ'} ({ip_m.group(1)})"

        raw_date = ""
        partial_date = ""
        date_tags = ("span", "td", "div", "li", "em", "p", "time")
        has_year_re = re.compile(r"(?<!\d)\d{2,4}[.\-/]\d{1,2}[.\-/]\d{1,2}(?!\d)")
        for _, _, _, attrs in _iter_open_tags(masked_html, date_tags):
            if _has_class_token(attrs, "gall_date"):
                t_val = _extract_attr_value(attrs, "title") or _extract_attr_value(attrs, "datetime")
                if t_val and t_val.strip():
                    cand_attr = clean_html_text(t_val)
                    if has_year_re.search(cand_attr):
                        raw_date = cand_attr
                        break
                    if not partial_date:
                        partial_date = cand_attr
        if not raw_date:
            for raw_d in _extract_balanced_from_masked(
                html_content, masked_html, date_tags, lambda a: _has_class_token(a, "gall_date"), find_all=True
            ):
                cand_date = clean_html_text(raw_d)
                if cand_date:
                    if has_year_re.search(cand_date):
                        raw_date = cand_date
                        break
                    if not partial_date:
                        partial_date = cand_date
        if not raw_date:
            for info_block in _extract_balanced_from_masked(
                html_content,
                masked_html,
                ("ul", "div", "span"),
                lambda a: _has_class_token(a, "ginfo2") or _has_class_token(a, "ginfo"),
                find_all=True,
            ):
                info_text = clean_html_text(info_block)
                for pat in (
                    r"(?<![\d.\-/])((\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})(?!\d)(?![.\-/]\d)(?:[\sT]+\d{1,2}:\d{2}(?::\d{2})?)?)",
                    r"(?<![\d.\-/])((\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})(?!\d)(?![.\-/]\d)(?:[\sT]+\d{1,2}:\d{2}(?::\d{2})?)?)",
                ):
                    for m_full in re.finditer(pat, info_text):
                        mo = int(m_full.group(3))
                        da = int(m_full.group(4))
                        if 1 <= mo <= 12 and 1 <= da <= 31:
                            raw_date = m_full.group(1)
                            break
                    if raw_date:
                        break
                if raw_date:
                    break
        if not raw_date:
            raw_date = partial_date
        if not raw_date:
            generic_date = re.search(r'(\d{4}[.\-/]\d{2}[.\-/]\d{2}(?:[\sT]+\d{2}:\d{2}(?::\d{2})?)?)', masked_html)
            if generic_date:
                raw_date = generic_date.group(1)

        created_at_iso = _normalize_iso_timestamp(raw_date)

        # 4. Article body from write_div (using balanced container extraction in O(N) time)
        content = ""
        for body_cls in ("write_div", "writing_view_box", "gallview-contents", "thum-txt", "thum-txtin"):
            extracted = _extract_balanced_from_masked(
                html_content,
                masked_html,
                "div",
                lambda a, tok=body_cls: _has_class_token(a, tok),
                find_all=True,
            )
            for raw_body in extracted:
                cand_body = clean_html_text(raw_body)
                if cand_body:
                    content = cand_body
                    break
            if content:
                break

        if not content:
            thum_partial = _extract_balanced_from_masked(
                html_content,
                masked_html,
                "div",
                lambda a: any(tok.startswith("thum-txt") for tok in (_extract_attr_value(a, "class") or "").lower().split()),
                find_all=True,
            )
            for raw_thum in thum_partial:
                cand_thum = clean_html_text(raw_thum)
                if cand_thum:
                    content = cand_thum
                    break

        if not content:
            og_desc = _extract_meta_content(masked_html, ("og:description",))
            if og_desc:
                content = clean_html_text(og_desc)

        if content and "&" in content and re.search(r"&[a-zA-Z#0-9]+;", content):
            content = html.unescape(content)
        content = _strip_lone_surrogates(content.replace("\xa0", " ")).strip()

        # 5. Dynamic AJAX comments using e_s_n_o
        comments: List[str] = []
        timeout = self._resolve_timeout_arg(
            kwargs.get("timeout"),
            kwargs.get("connect_timeout"),
            kwargs.get("read_timeout"),
        )
        e_s_n_o = self.extract_esno_token(html_content)
        if e_s_n_o and eff_post_id:
            comments = self.fetch_ajax_comments(eff_gallery_id, eff_post_id, e_s_n_o, post_url=post_url, timeout=timeout)

        # Fallback to static comments in DOM if AJAX comments were empty
        if not comments:
            for c_html in self._extract_balanced_comments(masked_html):
                cleaned = clean_html_text(c_html)
                if cleaned and "&" in cleaned and re.search(r"&[a-zA-Z#0-9]+;", cleaned):
                    cleaned = html.unescape(cleaned)
                cleaned = _strip_lone_surrogates(cleaned.replace("\xa0", " ")).strip()
                if cleaned and len(cleaned) >= 2 and not cleaned.startswith(("보이스리플", "[보이스리플]", "(보이스리플)")):
                    comments.append(cleaned)

        return {
            "platform": "dcinside",
            "post_id": _strip_lone_surrogates(eff_post_id),
            "url": safe_post_url,
            "title": title,
            "content": content,
            "comments": comments,
            "created_at": created_at_iso,
            "author": _strip_lone_surrogates(author),
            "gallery_id": _strip_lone_surrogates(eff_gallery_id),
        }

    def fetch_post(
        self,
        post_url: str,
        gallery_id: str = "car_new1",
        post_id: Optional[str] = None,
        referer: Optional[str] = None,
        **kwargs: Any,
    ) -> Optional[Dict[str, Any]]:
        """Fetch and parse a single post from DCInside with relative URL normalization and network safety."""
        if not post_url or not isinstance(post_url, str) or not post_url.strip():
            logger.warning(f"Invalid DCInside post_url provided: {post_url!r}")
            return None

        # LSP compliance: if gallery_id is passed a URL (as in base crawler fetch_post(url, referer)), handle gracefully
        if isinstance(gallery_id, str) and gallery_id.strip().lower().startswith(("http://", "https://")):
            if referer is None:
                referer = gallery_id
            gallery_id = "car_new1"

        base_url = kwargs.get("base_url")
        eff_base_url = base_url.strip() if isinstance(base_url, str) and base_url.strip() else DC_BASE_URL
        # Defensively normalize relative URLs and semicolon-terminated HTML entities
        eff_url = self._normalize_fetch_url(post_url, base_url=eff_base_url)
        if not eff_url:
            logger.warning(f"Unsafe or invalid DCInside post_url provided: {post_url!r}")
            return None

        is_safe, reason = _is_safe_client_url(self.client, eff_url)
        if not is_safe:
            logger.warning(f"SSRF defense blocked DCInside post_url {eff_url!r}: {reason}")
            return None

        if not self.client:
            return None

        self.ensure_warm_up(base_url)
        eff_referer = _sanitize_referer(referer) or f"{DC_BASE_URL}/"
        timeout = self._resolve_timeout_arg(
            kwargs.get("timeout"),
            kwargs.get("connect_timeout"),
            kwargs.get("read_timeout"),
        )

        is_truncated = False
        try:
            resp = self.client.get(eff_url, referer=eff_referer, timeout=timeout)
            if not resp or not isinstance(resp, (tuple, list)) or len(resp) < 2:
                status, text = 0, ""
            else:
                status, text = resp[0], resp[1]
                is_truncated = getattr(self.client, "last_response_truncated", False) is True
        except Exception as e:
            logger.warning(f"Network error fetching DCInside post {eff_url}: {e}")
            status, text = 0, ""

        effective_post_id = str(post_id).strip() if post_id is not None else ""
        if not effective_post_id and eff_url:
            m_no = RE_POST_NO.search(eff_url)
            if not m_no:
                m_no = RE_POST_PATH_NO.search(eff_url)
            if not m_no:
                m_no = RE_POST_NUMERIC.search(eff_url)
            if m_no:
                effective_post_id = m_no.group(1)

        effective_gallery_id = str(gallery_id or "").strip().lower()
        if (not effective_gallery_id or effective_gallery_id == "car_new1") and eff_url:
            m_gid = re.search(r"[?&]id=([a-zA-Z0-9_-]+)", eff_url, re.IGNORECASE)
            if not m_gid:
                m_gid = re.search(r"/(?:board|mgallery/board|mini/board)/([a-zA-Z0-9_-]+)/\d+", eff_url, re.IGNORECASE)
            if m_gid:
                effective_gallery_id = m_gid.group(1).lower()
        if not effective_gallery_id:
            effective_gallery_id = "car_new1"

        if isinstance(text, (bytes, bytearray, memoryview)):
            text = robust_decode(text)

        if status != 200 or not isinstance(text, str) or not text.strip():
            # If rate-limited (HTTP 429) or circuit breaker fast-fail (HTTP 503 / OPEN), degrade without hammering mobile endpoint
            if status in (429, 503) or self.is_circuit_open(eff_url):
                logger.warning(f"Rate-limited or circuit-open (HTTP {status}) fetching DCInside post: {eff_url}. Degrading gracefully.")
                return self._fallback_cached_post(eff_url)

            # Try fallback to mobile view URL on desktop 404/empty or layout anomalies
            eff_host = (urllib.parse.urlsplit(eff_url).hostname or "").lower().rstrip(".")
            is_dc_desktop = (eff_host == "dcinside.com" or eff_host.endswith(".dcinside.com")) and eff_host != "m.dcinside.com"
            if effective_post_id and is_dc_desktop:
                # Canonical mobile route: m.dcinside.com/board/{gallery_id}/{post_id}
                safe_gid = urllib.parse.quote(_strip_lone_surrogates(effective_gallery_id), safe="")
                safe_pid = urllib.parse.quote(_strip_lone_surrogates(effective_post_id), safe="")
                mobile_url = f"{DC_MOBILE_BASE_URL}/board/{safe_gid}/{safe_pid}"
                m_safe, m_safe_reason = _is_safe_client_url(self.client, mobile_url)
                if not m_safe:
                    logger.warning(f"SSRF defense blocked DCInside mobile fallback URL {mobile_url!r}: {m_safe_reason}")
                    return self._fallback_cached_post(eff_url)
                try:
                    m_resp = self.client.get(
                        mobile_url,
                        referer=f"{DC_MOBILE_BASE_URL}/",
                        headers={
                            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Mobile/15E148 Safari/604.1"
                        },
                        timeout=timeout,
                    )
                    if m_resp and isinstance(m_resp, (tuple, list)) and len(m_resp) >= 2:
                        m_status, m_text = m_resp[0], m_resp[1]
                        m_is_truncated = getattr(self.client, "last_response_truncated", False) is True
                        if isinstance(m_text, (bytes, bytearray, memoryview)):
                            m_text = robust_decode(m_text)
                        if m_status == 429:
                            logger.warning(f"Rate-limited (HTTP 429) on DCInside mobile fallback ({mobile_url}).")
                            return self._fallback_cached_post(eff_url)
                        if m_status == 200 and isinstance(m_text, str) and m_text.strip():
                            m_blocked, m_reason = is_deleted_or_restricted(m_text)
                            if m_blocked:
                                logger.warning(f"DCInside mobile post {mobile_url} is unavailable ({m_reason})")
                                return None
                            try:
                                m_detail = self.parse_post_detail(
                                    m_text,
                                    eff_url,
                                    gallery_id=effective_gallery_id,
                                    post_id=effective_post_id,
                                    **kwargs,
                                )
                                if not isinstance(m_detail, dict):
                                    return None
                                if (
                                    m_detail.get("is_deleted")
                                    or m_detail.get("is_restricted")
                                    or m_detail.get("status")
                                    in (
                                        "deleted_post",
                                        "restricted_post",
                                        "cloudflare_challenge",
                                        "abnormal_access_blocked",
                                        "ip_blocked",
                                        "captcha_challenge",
                                        "access_denied",
                                        "service_maintenance",
                                    )
                                ):
                                    return None
                                if m_is_truncated:
                                    cached = self._fallback_cached_post(eff_url)
                                    if cached is not None:
                                        logger.warning(
                                            f"Truncated response for DCInside mobile post {eff_url}; falling back to cached post."
                                        )
                                        return cached
                                else:
                                    self._store_cached_post(eff_url, m_detail)
                                return m_detail
                            except Exception as e:
                                logger.warning(f"Error parsing DCInside mobile post detail ({eff_url}) on corrupt HTML: {e}")
                                return self._fallback_cached_post(eff_url)
                except Exception as e:
                    logger.warning(f"Network error on DCInside mobile fallback ({mobile_url}): {e}")

            logger.warning(f"Failed to fetch DCInside post: {eff_url} (status: {status})")
            return self._fallback_cached_post(eff_url)

        # Check for deleted / restricted / Cloudflare challenge page
        is_blocked, block_reason = is_deleted_or_restricted(text)
        if is_blocked:
            logger.warning(f"DCInside post {eff_url} is unavailable ({block_reason})")
            return None

        try:
            detail = self.parse_post_detail(
                text,
                eff_url,
                gallery_id=effective_gallery_id,
                post_id=effective_post_id or "",
                **kwargs,
            )
            if not isinstance(detail, dict):
                return None
            if (
                detail.get("is_deleted")
                or detail.get("is_restricted")
                or detail.get("status")
                in (
                    "deleted_post",
                    "restricted_post",
                    "cloudflare_challenge",
                    "abnormal_access_blocked",
                    "ip_blocked",
                    "captcha_challenge",
                    "access_denied",
                    "service_maintenance",
                )
            ):
                return None
            if is_truncated:
                cached = self._fallback_cached_post(eff_url)
                if cached is not None:
                    logger.warning(
                        f"Truncated response for DCInside post {eff_url}; falling back to cached post."
                    )
                    return cached
            else:
                self._store_cached_post(eff_url, detail)
            return detail
        except Exception as e:
            logger.warning(f"Error parsing DCInside post detail ({eff_url}) on corrupt HTML: {e}")
            return self._fallback_cached_post(eff_url)

    def _crawl_gallery_pages(
        self,
        gallery_id: str,
        url_builder: Any,
        pages: int = 1,
        limit: Optional[int] = None,
        action_label: str = "Crawling",
    ) -> List[Dict[str, Any]]:
        """Shared pagination loop for DCInside gallery listing and keyword search."""
        eff_limit = _normalize_limit(limit)
        if eff_limit is not None and eff_limit <= 0:
            return []
        if not self.client:
            return []

        self.ensure_warm_up()
        results: List[Dict[str, Any]] = []
        seen_pids: OrderedDict[str, None] = OrderedDict()
        MAX_SEEN_TRACK = 10000
        consecutive_failures = 0
        MAX_CONSECUTIVE_FAILURES = 5
        eff_pages = _normalize_pages(pages, default=1)

        for page in range(1, eff_pages + 1):
            url = url_builder(page)
            is_safe, reason = _is_safe_client_url(self.client, url)
            if not is_safe:
                logger.warning(f"SSRF defense blocked DCInside list URL {url!r}: {reason}")
                break
            logger.info(f"{action_label} DCInside [{gallery_id}] (Page {page}): {url}")
            try:
                resp = self.client.get(
                    url,
                    referer=f"{DC_BASE_URL}/",
                    timeout=(self.connect_timeout, self.read_timeout),
                )
                if not resp or not isinstance(resp, (tuple, list)) or len(resp) < 2:
                    logger.warning(f"Failed to fetch list for DC [{gallery_id}] page {page}")
                    break
                status, text = resp[0], resp[1]
            except Exception as e:
                logger.warning(f"Network dropout fetching list for DC [{gallery_id}] page {page}: {e}")
                break

            if isinstance(text, (bytes, bytearray, memoryview)):
                text = robust_decode(text)

            if status != 200 or not isinstance(text, str) or not text.strip():
                logger.warning(f"Failed to fetch list for DC [{gallery_id}] page {page} (status: {status})")
                break

            is_uncond_blocked, uncond_reason = _is_unconditionally_blocked(text)
            if is_uncond_blocked:
                logger.warning(f"DCInside list page unavailable ({uncond_reason}) on page {page}")
                break

            items = self.parse_gallery_list(text, gallery_id)
            if not items:
                is_blocked, block_reason = is_deleted_or_restricted(text)
                if is_blocked and block_reason in (
                    "cloudflare_challenge",
                    "abnormal_access_blocked",
                    "ip_blocked",
                    "captcha_challenge",
                    "access_denied",
                    "service_maintenance",
                ):
                    logger.warning(f"DCInside list page unavailable ({block_reason}) on page {page}")
                else:
                    logger.info(f"No more items in DCInside [{gallery_id}] page {page}")
                break

            page_keys = {str(it.get("post_id") or it.get("url") or "") for it in items}
            page_keys.discard("")
            if page_keys and page_keys.issubset(seen_pids.keys()):
                logger.info(f"Page {page} of DCInside [{gallery_id}] repeated previously seen posts. Halting pagination loop.")
                break

            halt_crawl = False

            for item in items:
                pid = item.get("post_id", "")
                dedup_key = str(pid or item.get("url") or "")
                if dedup_key and dedup_key in seen_pids:
                    continue
                if dedup_key:
                    if len(seen_pids) >= MAX_SEEN_TRACK:
                        seen_pids.popitem(last=False)
                    seen_pids[dedup_key] = None

                post = self.fetch_post(item.get("url", ""), gallery_id=gallery_id, post_id=pid, referer=url)
                if post:
                    results.append(post)
                    consecutive_failures = 0
                    if eff_limit and len(results) >= eff_limit:
                        return results
                else:
                    consecutive_failures += 1
                    if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                        logger.warning(
                            f"Encountered {consecutive_failures} consecutive fetch failures on DC [{gallery_id}]. "
                            f"Halting crawl to prevent rate-limit bans."
                        )
                        halt_crawl = True
                        break

            if halt_crawl:
                break

        return results

    def crawl_gallery(
        self,
        gallery_id: str,
        pages: int = 1,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Crawl recent posts from a gallery without keyword search.
        Target galleries: car_new1, electriccar.
        """
        return self._crawl_gallery_pages(
            gallery_id=gallery_id,
            url_builder=lambda p: self.build_list_url(gallery_id, page=p),
            pages=pages,
            limit=limit,
            action_label="Crawling",
        )

    def search_gallery(
        self,
        gallery_id: str,
        keyword: str,
        pages: int = 1,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Search a DCInside gallery with a UTF-8 encoded query.
        """
        return self._crawl_gallery_pages(
            gallery_id=gallery_id,
            url_builder=lambda p: self.build_search_url(gallery_id, keyword, page=p),
            pages=pages,
            limit=limit,
            action_label=f"Searching '{keyword}' on",
        )

    def crawl_posts_by_keyword(
        self,
        keyword: str,
        galleries: Optional[Any] = None,
        max_pages: int = 1,
        limit: Optional[int] = None,
        **kwargs: Any,
    ) -> List[Dict[str, Any]]:
        """
        Search across target galleries (car_new1, electriccar) for a given keyword.
        """
        if isinstance(galleries, (int, float)) and not isinstance(galleries, bool):
            if limit is None:
                limit = galleries
            galleries = None

        raw_pages = kwargs.get("pages")
        eff_pages = raw_pages if (max_pages == 1 and raw_pages is not None) else max_pages

        eff_limit = _normalize_limit(limit)
        if eff_limit is not None and eff_limit <= 0:
            return []

        if isinstance(galleries, str):
            target_galleries = [galleries]
        elif galleries is not None:
            try:
                target_galleries = list(galleries)
            except TypeError:
                target_galleries = ["car_new1", "electriccar"]
        else:
            target_galleries = ["car_new1", "electriccar"]
        all_posts: List[Dict[str, Any]] = []
        seen_keys = set()

        for gall in target_galleries:
            if not isinstance(gall, str) or not gall.strip():
                continue
            remaining_limit = (eff_limit - len(all_posts)) if eff_limit is not None else None
            gall_posts = self.search_gallery(gall, keyword, pages=eff_pages, limit=remaining_limit)
            for p in gall_posts:
                pid = str(p.get("post_id") or "")
                gid = str(p.get("gallery_id") or gall)
                if pid:
                    key = (gid, pid)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                all_posts.append(p)
                if eff_limit and len(all_posts) >= eff_limit:
                    return all_posts[:eff_limit]

        return all_posts


# Standard alias matching alternate naming conventions
DcInsideCrawler = DCInsideCrawler
