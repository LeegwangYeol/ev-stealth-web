"""
DC Inside Major/Minor Gallery Scraper and Comment Parser.
Searches and extracts posts, comments, and authentic user complaints regarding Chinese EVs.
Covers electriccar, car_new1, commercialvehicle, and ev galleries with anti-bot headers,
rate limiting, and AJAX comment post-fetching.
"""

import argparse
import hashlib
import html
import json
import logging
import math
import os
import random
import re
import sys
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple, Union

# Ensure parent directory is in path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scrapers.common_utils import (
    COMMON_CATEGORY_KEYWORDS,
    COMMON_VEHICLE_PATTERNS,
    ComplaintRecord,
    SafeHttpClient,
    _find_tag_end,
    _is_self_closing_attrs,
    _strip_lone_surrogates,
    attrs_has_class,
    bounded_cache_set,
    classify_ev_text,
    clean_html_text,
    determine_complaint_severity,
    extract_all_balanced_tag_contents,
    extract_balanced_tag_content,
    extract_defect_topic,
    extract_first_balanced_tag,
    extract_meta_content,
    extract_slang_terms,
    extract_tag_attr,
    has_meaningful_post_content,
    is_allowed_domain_url,
    normalize_max_pages,
    is_deleted_or_blocked_post_html,
    load_platform_seed_records,
    normalize_scraper_url,
    polite_delay,
    resolve_timeout_pair,
    robust_decode,
    safe_non_negative_int,
    save_complaints_json,
    strip_non_body_html,
)

logger = logging.getLogger("DCInsideScraper")


def _is_truthy_flag(value: Any) -> bool:
    """Interpret boolean, numeric, and string flags without treating '0'/'N'/'false' as True."""
    if value is None or isinstance(value, bool):
        return bool(value)
    if isinstance(value, (int, float)):
        return math.isfinite(value) and value != 0
    if isinstance(value, str):
        norm = value.strip().lower()
        return norm not in ("", "0", "n", "no", "false", "none", "null")
    return bool(value)

DC_BASE_URL = "https://gall.dcinside.com"
DC_MOBILE_BASE_URL = "https://m.dcinside.com"

GALLERIES = {
    "electriccar": {"name": "전기차 마이너 갤러리", "is_minor": True},
    "electricvehicle": {"name": "전기차 갤러리", "is_minor": True},
    "tesla": {"name": "테슬라 마이너 갤러리", "is_minor": True},
    "car_new1": {"name": "자동차 갤러리", "is_minor": False},
    "commercialvehicle": {"name": "상용차 마이너 갤러리", "is_minor": True},
    "ev": {"name": "EV 마이너 갤러리", "is_minor": True},
}

# Keyword dictionary for category classification across all 5 categories
CATEGORY_KEYWORDS = COMMON_CATEGORY_KEYWORDS

# Multi-brand vehicle patterns across Tesla, Hyundai, Kia, Genesis, BYD, Mercedes, BMW, Porsche, Polestar, GM
VEHICLE_PATTERNS = COMMON_VEHICLE_PATTERNS


class DCInsideScraper:
    """Scraper and parser for DC Inside major and minor galleries."""

    def __init__(
        self,
        client: Optional[SafeHttpClient] = None,
        slang_path: Optional[str] = None,
        timeout: Union[float, Tuple[float, float]] = (5.0, 15.0),
        connect_timeout: Optional[float] = None,
        read_timeout: Optional[float] = None,
        enable_cache: bool = True,
        cache_fallback: bool = True,
    ):
        # Enforce polite delay with randomized jitter (1.5s - 3.5s) and cooldown
        self._owns_client = client is None
        self.timeout = timeout
        self.connect_timeout, self.read_timeout = resolve_timeout_pair(
            timeout=timeout,
            connect_timeout=connect_timeout,
            read_timeout=read_timeout,
        )
        self.enable_cache = enable_cache
        self.cache_fallback = cache_fallback
        self.client = client or SafeHttpClient(
            min_delay=1.5,
            max_delay=3.5,
            connect_timeout=self.connect_timeout,
            read_timeout=self.read_timeout,
            enable_cache=self.enable_cache,
            cache_fallback=self.cache_fallback,
        )
        self.min_delay = 1.5
        self.max_delay = 3.5
        self.slang_path = slang_path or os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "slang_dict.json"
        )
        self.slang_dict = self._load_slang_dict()
        self.post_cache: Dict[str, Dict[str, Any]] = {}
        self._warmed_up = False
        self._last_search_failed = False

    def close(self, force: bool = False) -> None:
        """Release HTTP client resources if owned by this scraper."""
        if (self._owns_client or force) and self.client is not None and hasattr(self.client, "close"):
            try:
                self.client.close()
            except Exception as e:
                logger.warning(f"Error closing HTTP client: {e}")

    def __del__(self) -> None:
        try:
            if getattr(self, "_owns_client", False):
                self.close()
        except Exception:
            pass

    def __enter__(self) -> "DCInsideScraper":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        self.close()
        return False

    def sleep_polite(self):
        """Randomized sleep with jitter between requests."""
        polite_delay(self.min_delay, self.max_delay)

    def _load_slang_dict(self) -> Dict[str, Any]:
        if os.path.exists(self.slang_path):
            try:
                with open(self.slang_path, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
                        if isinstance(data, dict):
                            return data
                        elif isinstance(data, list):
                            return {str(item): {} for item in data}
            except Exception as e:
                logger.warning(f"Failed to load slang dictionary from {self.slang_path}: {e}")
        return {}

    def ensure_warm_up(self):
        """Warm up session cookie jar on DC Inside."""
        if not self._warmed_up:
            if self.client and hasattr(self.client, "warm_up_session"):
                self.client.warm_up_session(DC_BASE_URL)
            self._warmed_up = True

    def search_gallery(
        self,
        gallery_id: str,
        keyword: str,
        max_pages: int = 1
    ) -> List[Dict[str, Any]]:
        """
        Search a DC Inside gallery for a keyword.
        Supports both major and minor galleries.
        """
        self.ensure_warm_up()
        self._last_search_failed = False
        gid_clean = _strip_lone_surrogates(str(gallery_id or "").strip())
        if not gid_clean:
            return []
        safe_gid = urllib.parse.quote(gid_clean, safe="")
        is_minor = GALLERIES.get(gid_clean, {}).get("is_minor", True)
        board_prefix = "mgallery/board" if is_minor else "board"
        encoded_kw = urllib.parse.quote(_strip_lone_surrogates(str(keyword or "")), safe="")
        eff_pages = normalize_max_pages(max_pages, default=1)
        results = []
        seen_pids = set()

        for page in range(1, eff_pages + 1):
            search_url = (
                f"{DC_BASE_URL}/{board_prefix}/lists/?"
                f"id={safe_gid}&s_type=search_subject_memo&s_keyword={encoded_kw}&page={page}"
            )
            logger.info(f"Searching DC Inside [{gid_clean}] for '{keyword}' (Page {page})...")

            try:
                status, text, raw = self.client.request(
                    search_url,
                    method="GET",
                    referer=f"{DC_BASE_URL}/",
                    encoding="utf-8",
                    connect_timeout=self.connect_timeout,
                    read_timeout=self.read_timeout,
                )
            except Exception as e:
                logger.warning(f"Search request error on DC Inside [{gid_clean}] page {page}: {e}")
                self._last_search_failed = True
                break

            if status != 200 or not text:
                logger.warning(f"Search request failed on DC Inside [{gid_clean}] page {page}")
                self._last_search_failed = True
                break

            items = self.parse_gallery_list(text, gid_clean)
            if not items:
                logger.info(f"No more items found for keyword '{keyword}' in {gid_clean}")
                break

            new_items = [it for it in items if not it.get("post_id") or it["post_id"] not in seen_pids]
            if not new_items:
                logger.info(f"Search page {page} of [{gid_clean}] repeated previously seen items. Halting loop.")
                break
            seen_pids.update(it["post_id"] for it in new_items if it.get("post_id"))
            results.extend(new_items)

        logger.info(f"Found {len(results)} items for '{keyword}' in DC Inside [{gid_clean}].")
        return results

    def parse_gallery_list(self, html_content: str, gallery_id: str) -> List[Dict[str, Any]]:
        """Extract post IDs, titles, authors, and URLs from gallery list HTML."""
        if not html_content or not isinstance(html_content, str):
            return []
        body_html_region = strip_non_body_html(html_content)
        items = []
        is_minor = GALLERIES.get(gallery_id, {}).get("is_minor", True)
        board_prefix = "mgallery/board" if is_minor else "board"

        # Match table rows in DC desktop list view using balanced <tr>/</tr> tracking (handles nested tables)
        # <tr class="ub-content us-post" data-no="12345">
        # <td class="gall_tit ub-word"><a href="...">제목</a>
        rows = extract_all_balanced_tag_contents(
            body_html_region,
            "tr",
            lambda attrs: extract_tag_attr(attrs, "data-no").strip().isdigit(),
            include_attrs=True,
        )

        seen_nos = set()
        for tr_attrs, row_body in rows:
            if "ub-notice" in tr_attrs.lower():
                continue
            post_no = extract_tag_attr(tr_attrs, "data-no").strip()
            if not post_no.isdigit():
                continue
            if post_no in seen_nos:
                continue
            tit_cell = extract_first_balanced_tag(
                row_body,
                "td",
                lambda attrs: attrs_has_class(attrs, "gall_tit"),
            )
            if not tit_cell:
                continue
            anchors = extract_all_balanced_tag_contents(
                tit_cell,
                "a",
                lambda attrs: bool(extract_tag_attr(attrs, "href").strip()),
                include_attrs=True,
                include_unclosed=False,
            )
            if not anchors:
                continue
            selected_url = ""
            selected_title = ""
            fallback_candidate: Optional[Tuple[str, str]] = None
            post_view_re = re.compile(
                r"/(?:(?:mgallery|mini)/)?board/(?:view\b|[a-zA-Z0-9_-]+/\d+)",
                re.IGNORECASE,
            )
            for a_attrs, raw_title in anchors:
                if attrs_has_class(a_attrs, "reply_num", "reply_numbox"):
                    continue
                href = extract_tag_attr(a_attrs, "href").strip()
                cand_url = normalize_scraper_url(href, DC_BASE_URL)
                if not cand_url or not is_allowed_domain_url(cand_url, ("dcinside.com",)):
                    continue
                cand_title = clean_html_text(raw_title)
                if not cand_title:
                    continue
                if (
                    post_view_re.search(cand_url)
                    or "no=" in cand_url.lower()
                    or re.search(rf"/{re.escape(post_no)}(?:[/?#]|$)", cand_url)
                ):
                    selected_url = cand_url
                    selected_title = cand_title
                    break
                if fallback_candidate is None:
                    fallback_candidate = (cand_url, cand_title)

            if not selected_url and fallback_candidate is not None:
                selected_url, selected_title = fallback_candidate

            clean_title = selected_title
            full_url = selected_url
            if (
                not full_url
                or not clean_title
                or re.match(r"^(?:\[공지\]|공지(?:\s|$|:|-)|\[필독\])", clean_title)
            ):
                continue
            seen_nos.add(post_no)
            safe_gid = urllib.parse.quote(_strip_lone_surrogates(str(gallery_id or "").strip()), safe="")
            mobile_url = f"{DC_MOBILE_BASE_URL}/board/{safe_gid}/{post_no}"

            items.append({
                "post_id": post_no,
                "title": clean_title,
                "desktop_url": full_url,
                "mobile_url": mobile_url,
                "gallery_id": gallery_id,
                "gallery_name": GALLERIES.get(gallery_id, {}).get("name", f"디시인사이드 {gallery_id}")
            })

        return items

    def fetch_comments_ajax(
        self,
        gallery_id: str,
        post_id: str,
        e_s_n_o: str = "",
        is_minor: bool = True
    ) -> List[str]:
        """
        Fetch comments using DC Inside internal AJAX comment endpoint.
        URL: https://gall.dcinside.com/[mgallery/]board/comment/
        """
        if not e_s_n_o or not gallery_id or not post_id:
            return []

        gid_str = _strip_lone_surrogates(str(gallery_id).strip())
        pid_str = _strip_lone_surrogates(str(post_id).strip())
        safe_gid = urllib.parse.quote(gid_str, safe="")
        safe_pid = urllib.parse.quote(pid_str, safe="")
        prefix = "mgallery/board" if is_minor else "board"
        ajax_url = f"{DC_BASE_URL}/{prefix}/comment/"
        referer = f"{DC_BASE_URL}/{prefix}/view/?id={safe_gid}&no={safe_pid}"

        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Referer": referer,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Accept": "application/json, text/javascript, */*; q=0.01"
        }

        form_data = {
            "id": gid_str,
            "no": pid_str,
            "cmt_id": gid_str,
            "cmt_no": pid_str,
            "e_s_n_o": e_s_n_o,
            "comment_page": "1"
        }

        try:
            status, text, raw = self.client.request(
                ajax_url,
                method="POST",
                data=form_data,
                headers=headers,
                encoding="utf-8",
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
            )

            if status == 200 and text:
                try:
                    data = json.loads(text)
                except (json.JSONDecodeError, ValueError) as jde:
                    logger.debug(f"JSON decode notice for DC comments ({gallery_id}/{post_id}): {jde}")
                    return []

                comments_data = []
                if isinstance(data, dict):
                    comments_data = data.get("comments") or data.get("comment_list") or data.get("data") or []
                    if isinstance(comments_data, dict):
                        comments_data = list(comments_data.values())
                elif isinstance(data, list):
                    comments_data = data

                if not isinstance(comments_data, list):
                    return []

                def _extract_comment_entry(entry: Dict[str, Any]) -> Optional[str]:
                    if (
                        str(entry.get("del_yn") or "").strip().upper() == "Y"
                        or _is_truthy_flag(entry.get("is_delete"))
                    ):
                        return None
                    memo = entry.get("memo") or entry.get("comment_memo") or entry.get("msg") or entry.get("content") or ""
                    cleaned = _strip_lone_surrogates(clean_html_text(str(memo)))
                    if (
                        cleaned
                        and len(cleaned) > 5
                        and not cleaned.startswith(("보이스리플", "[보이스리플]", "(보이스리플)"))
                        and "삭제된 댓글입니다" not in cleaned
                        and "댓글이 삭제되었습니다" not in cleaned
                    ):
                        return cleaned
                    return None

                comments = []
                for c in comments_data:
                    if not isinstance(c, dict):
                        continue
                    extracted = _extract_comment_entry(c)
                    if extracted:
                        comments.append(extracted)
                    sub_items = c.get("sub_comments") or c.get("replies")
                    if isinstance(sub_items, dict):
                        sub_items = list(sub_items.values())
                    if isinstance(sub_items, list):
                        for sub in sub_items:
                            if not isinstance(sub, dict):
                                continue
                            sub_extracted = _extract_comment_entry(sub)
                            if sub_extracted:
                                comments.append(sub_extracted)
                return comments
        except Exception as e:
            logger.debug(f"AJAX comment fetch notice for DC {gallery_id}/{post_id}: {e}")

        return []

    def fetch_post_detail(self, gallery_id: str, post_id: str) -> Dict[str, Any]:
        """Fetch post detail with fallback between desktop view, mobile view, and cached data."""
        gid_clean = _strip_lone_surrogates(str(gallery_id or "").strip())
        pid_clean = _strip_lone_surrogates(str(post_id or "").strip())
        if not gid_clean or not pid_clean:
            return {}
        safe_gid = urllib.parse.quote(gid_clean, safe="")
        safe_pid = urllib.parse.quote(pid_clean, safe="")
        cache_key = f"{gid_clean}_{pid_clean}"
        self.ensure_warm_up()
        is_minor = GALLERIES.get(gid_clean, {}).get("is_minor", True)
        board_prefix = "mgallery/board" if is_minor else "board"
        desktop_url = f"{DC_BASE_URL}/{board_prefix}/view/?id={safe_gid}&no={safe_pid}"

        desktop_salvaged: Optional[Dict[str, Any]] = None
        try:
            status, text, raw = self.client.request(
                desktop_url,
                method="GET",
                referer=f"{DC_BASE_URL}/{board_prefix}/lists/?id={safe_gid}",
                encoding="utf-8",
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
            )
            desktop_truncated = getattr(self.client, "last_response_truncated", False) is True

            if status == 200 and text:
                try:
                    post_data = self.parse_post_detail(text, desktop_url, gid_clean, pid_clean, is_desktop=True)
                except Exception as e:
                    logger.warning(f"Error parsing DC desktop post detail ({desktop_url}): {e}")
                    post_data = {}
                if post_data:
                    # Try fetching AJAX comments if e_s_n_o exists
                    e_s_n_o = post_data.get("e_s_n_o", "")
                    if e_s_n_o and len(post_data.get("comments", [])) == 0:
                        ajax_comments = self.fetch_comments_ajax(gid_clean, pid_clean, e_s_n_o=e_s_n_o, is_minor=is_minor)
                        if ajax_comments:
                            post_data["comments"] = ajax_comments
                    desktop_has_body_or_comments = bool(
                        str(post_data.get("body") or "").strip() or post_data.get("comments")
                    )
                    if desktop_has_body_or_comments and has_meaningful_post_content(post_data):
                        if not desktop_truncated:
                            if self.enable_cache:
                                bounded_cache_set(self.post_cache, cache_key, post_data)
                            return post_data
                        desktop_salvaged = post_data
        except Exception as e:
            logger.warning(f"Error fetching DC desktop post ({desktop_url}): {e}")

        # Fallback to mobile view
        mobile_url = f"{DC_MOBILE_BASE_URL}/board/{safe_gid}/{safe_pid}"
        headers = {
            "Referer": f"{DC_MOBILE_BASE_URL}/board/{safe_gid}",
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Mobile/15E148 Safari/604.1"
        }
        try:
            status, text, raw = self.client.request(
                mobile_url,
                method="GET",
                headers=headers,
                encoding="utf-8",
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
            )
            mobile_truncated = getattr(self.client, "last_response_truncated", False) is True

            if status == 200 and text:
                try:
                    res = self.parse_post_detail(text, mobile_url, gid_clean, pid_clean, is_desktop=False)
                    mobile_has_body_or_comments = bool(
                        str(res.get("body") or "").strip() or res.get("comments")
                    )
                    if mobile_has_body_or_comments and has_meaningful_post_content(res):
                        if not mobile_truncated:
                            if self.enable_cache:
                                bounded_cache_set(self.post_cache, cache_key, res)
                            return res
                        if desktop_salvaged is None:
                            desktop_salvaged = res
                except Exception as e:
                    logger.warning(f"Error parsing DC mobile post detail ({mobile_url}): {e}")
        except Exception as e:
            logger.warning(f"Error fetching DC mobile post ({mobile_url}): {e}")

        if cache_key in self.post_cache:
            logger.warning(f"Remote DC post unreachable ({gallery_id}/{post_id}); falling back to cached post.")
            return self.post_cache[cache_key]

        if desktop_salvaged is not None:
            return desktop_salvaged

        logger.warning(f"Failed to fetch DC post {gallery_id}/{post_id}")
        return {}

    @staticmethod
    def _extract_headtext_sibling_span(html_str: str) -> str:
        """Extract inner HTML of the <span> immediately following <span class='...title_headtext...'>...</span> in O(N)."""
        if not html_str or "title_headtext" not in html_str.lower():
            return ""
        span_token_re = re.compile(r"<(/?)span(?=[\s>/])", re.IGNORECASE)
        pos = 0
        n = len(html_str)
        while pos < n:
            m = span_token_re.search(html_str, pos)
            if not m:
                break
            gt_idx = _find_tag_end(html_str, m.end())
            if gt_idx == -1:
                break
            pos = gt_idx + 1
            if m.group(1):
                continue
            attrs = html_str[m.end() : gt_idx]
            if _is_self_closing_attrs(attrs) or not attrs_has_class(attrs, "title_headtext"):
                continue
            depth = 1
            head_end = -1
            while pos < n:
                im = span_token_re.search(html_str, pos)
                if not im:
                    return ""
                igt = _find_tag_end(html_str, im.end())
                if igt == -1:
                    return ""
                pos = igt + 1
                if im.group(1):
                    depth -= 1
                    if depth == 0:
                        head_end = pos
                        break
                elif not _is_self_closing_attrs(html_str[im.end() : igt]):
                    depth += 1
            if head_end == -1:
                return ""
            idx = head_end
            while idx < n and html_str[idx].isspace():
                idx += 1
            if idx + 5 <= n and html_str[idx : idx + 5].lower() == "<span" and (
                idx + 5 == n or html_str[idx + 5] in " \t\r\n>/"
            ):
                return extract_first_balanced_tag(html_str[idx:], "span", lambda _a: True)
        return ""

    @staticmethod
    def _extract_esno_input(html_str: str) -> str:
        """Extract value of <input id/name='e_s_n_o'> in O(N) time."""
        if not html_str or "e_s_n_o" not in html_str.lower():
            return ""
        input_re = re.compile(r"<input(?=[\s>/])", re.IGNORECASE)
        pos = 0
        n = len(html_str)
        while pos < n:
            m = input_re.search(html_str, pos)
            if not m:
                break
            gt_idx = _find_tag_end(html_str, m.end())
            if gt_idx == -1:
                break
            attrs = html_str[m.end() : gt_idx]
            pos = gt_idx + 1
            if (
                extract_tag_attr(attrs, "id").strip().lower() == "e_s_n_o"
                or extract_tag_attr(attrs, "name").strip().lower() == "e_s_n_o"
            ):
                val = extract_tag_attr(attrs, "value")
                if val:
                    return _strip_lone_surrogates(html.unescape(val))
        return ""

    def parse_post_detail(
        self,
        html_content: str,
        post_url: str,
        gallery_id: str,
        post_id: str,
        is_desktop: bool = True
    ) -> Dict[str, Any]:
        """Extract title, metadata, body text, e_s_n_o, and comments from DC Inside HTML."""
        if not html_content or not isinstance(html_content, str):
            return {}
        body_html_region = strip_non_body_html(html_content)

        # Title extraction (O(N))
        title = ""
        for title_tag in ("span", "div", "h3", "h4"):
            cand_html = extract_first_balanced_tag(
                body_html_region,
                title_tag,
                lambda attrs: attrs_has_class(attrs, "title_subject"),
            )
            if cand_html:
                cand_title = clean_html_text(cand_html)
                if cand_title:
                    title = cand_title
                    break
        if not title:
            cand_html = self._extract_headtext_sibling_span(body_html_region)
            if cand_html:
                title = clean_html_text(cand_html)
        if not title:
            for title_tag in ("h2", "h3", "h4", "span", "div"):
                cand_html = extract_first_balanced_tag(
                    body_html_region,
                    title_tag,
                    lambda attrs: attrs_has_class(attrs, "gallview-tit", "tit"),
                )
                if cand_html:
                    cand_title = clean_html_text(cand_html)
                    if cand_title:
                        title = cand_title
                        break
        if not title:
            title = extract_meta_content(html_content, "og:title")
        if not title:
            raw_doc_title = clean_html_text(extract_first_balanced_tag(html_content, "title", lambda _a: True))
            if raw_doc_title:
                title = re.sub(
                    r"[-|:](?=[^-\n|:]*(?:갤러리|디시인사이드|dcinside))[^-\n|:]*$",
                    "",
                    raw_doc_title,
                    flags=re.IGNORECASE,
                ).strip()

        # Author / IP Badge extraction
        author_badge = ""
        author_type = "dc_fixed_nick"
        w_attrs, writer_region = extract_first_balanced_tag(
            body_html_region,
            "td",
            lambda attrs: attrs_has_class(attrs, "gall_writer"),
            include_attrs=True,
        )
        if not w_attrs:
            w_attrs, writer_region = extract_first_balanced_tag(
                body_html_region,
                "div",
                lambda attrs: attrs_has_class(attrs, "gall_writer"),
                include_attrs=True,
            )
        writer_open = bool(w_attrs)
        if writer_region:
            nick_html = extract_first_balanced_tag(
                writer_region,
                "span",
                lambda attrs: attrs_has_class(attrs, "nickname"),
            )
            if nick_html:
                author_badge = clean_html_text(nick_html)
            if not author_badge:
                data_nick = extract_tag_attr(w_attrs, "data-nick").strip()
                if data_nick:
                    author_badge = clean_html_text(data_nick)
        ip_search_region = writer_region if writer_open else body_html_region.split("writing_view_box", 1)[0]
        ip_inner = extract_first_balanced_tag(
            ip_search_region,
            "span",
            lambda attrs: attrs_has_class(attrs, "ip"),
        )
        ip_clean = clean_html_text(ip_inner) if ip_inner else ""
        ip_match = re.match(r"^\s*\(([0-9.*]+)\)\s*$", ip_clean) if ip_clean else None
        if ip_match:
            if ip_match.group(1) not in author_badge:
                author_badge = f"{author_badge or 'ㅇㅇ'} ({ip_match.group(1)})"
            author_type = "dc_masked_ip"
        elif not author_badge:
            ginfo_html = extract_first_balanced_tag(
                body_html_region,
                "span",
                lambda attrs: attrs_has_class(attrs, "ginfo"),
            )
            user_html = (
                extract_first_balanced_tag(
                    ginfo_html,
                    "span",
                    lambda attrs: attrs_has_class(attrs, "user"),
                )
                if ginfo_html
                else ""
            )
            if user_html:
                author_badge = clean_html_text(user_html)
            else:
                author_badge = "ㅇㅇ"

        # Timestamp & View count extraction
        def _parse_dc_full_date(fragment: str) -> str:
            if not fragment:
                return ""
            for m4 in re.finditer(
                r"(?<!\d)(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})(?:[T\s]+(\d{2}:\d{2}(?::\d{2})?))?",
                fragment,
            ):
                y, mo, da, tm = m4.groups()
                if 1 <= int(mo) <= 12 and 1 <= int(da) <= 31:
                    base = f"{y}-{int(mo):02d}-{int(da):02d}"
                    return f"{base} {tm}" if tm else base
            for m2 in re.finditer(
                r"(?<!\d)(\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})(?:[T\s]+(\d{2}:\d{2}(?::\d{2})?))?",
                fragment,
            ):
                y2, mo, da, tm = m2.groups()
                if 1 <= int(mo) <= 12 and 1 <= int(da) <= 31:
                    base = f"20{y2}-{int(mo):02d}-{int(da):02d}"
                    return f"{base} {tm}" if tm else base
            return ""

        published_at = ""
        partial_date = ""
        for date_tag in ("span", "td", "div", "li", "p", "time"):
            date_attrs, date_inner = extract_first_balanced_tag(
                body_html_region,
                date_tag,
                lambda attrs: attrs_has_class(attrs, "gall_date"),
                include_attrs=True,
            )
            if date_attrs or date_inner:
                title_attr_val = extract_tag_attr(date_attrs, "title").strip() if date_attrs else ""
                dt_attr_val = extract_tag_attr(date_attrs, "datetime").strip() if date_attrs else ""
                raw_date = title_attr_val or dt_attr_val or date_inner
                cleaned_date = clean_html_text(raw_date)
                published_at = _parse_dc_full_date(cleaned_date)
                if not published_at and cleaned_date:
                    partial_date = cleaned_date.replace(".", "-").replace("/", "-")
                if published_at or partial_date:
                    break
        if not published_at:
            for info_tag in ("ul", "div", "span"):
                ginfo2_html = extract_first_balanced_tag(
                    body_html_region,
                    info_tag,
                    lambda attrs: attrs_has_class(attrs, "ginfo2", "ginfo"),
                )
                if ginfo2_html:
                    published_at = _parse_dc_full_date(clean_html_text(ginfo2_html))
                    if published_at:
                        break
        if not published_at:
            header_region = body_html_region.split("writing_view_box", 1)[0]
            published_at = _parse_dc_full_date(clean_html_text(header_region))
        if not published_at:
            published_at = partial_date or _parse_dc_full_date(clean_html_text(body_html_region))

        view_count = 0
        count_html = extract_first_balanced_tag(
            body_html_region,
            "span",
            lambda attrs: attrs_has_class(attrs, "gall_count"),
        )
        view_match = re.search(r'조회수?\s*(?::\s*)?([0-9,]+)', clean_html_text(count_html)) if count_html else None
        if view_match:
            try:
                view_count = int(view_match.group(1).replace(",", ""))
            except ValueError:
                pass

        upvote_count = 0
        reply_num_html = extract_first_balanced_tag(
            body_html_region,
            "span",
            lambda attrs: attrs_has_class(attrs, "gall_reply_num"),
        )
        upvote_match = re.search(r'추천\s*(?::\s*)?([0-9,]+)', clean_html_text(reply_num_html)) if reply_num_html else None
        if not upvote_match:
            up_num_html = extract_first_balanced_tag(
                body_html_region,
                "p",
                lambda attrs: attrs_has_class(attrs, "up_num"),
            )
            if up_num_html:
                upvote_match = re.search(r'([0-9,]+)', clean_html_text(up_num_html))
        if upvote_match:
            try:
                upvote_count = int(upvote_match.group(1).replace(",", ""))
            except ValueError:
                pass

        # e_s_n_o token for comment AJAX (handles arbitrary attribute ordering and quotes in O(N))
        e_s_n_o = self._extract_esno_input(body_html_region)

        # Body extraction
        body_text = ""
        for pred in (
            lambda attrs: attrs_has_class(attrs, "writing_view_box"),
            lambda attrs: attrs_has_class(attrs, "write_div"),
            lambda attrs: any(tok.startswith("thum-txt") for tok in extract_tag_attr(attrs, "class").lower().split()),
        ):
            inner_html = extract_first_balanced_tag(
                body_html_region,
                "div",
                pred,
                include_unclosed=True,
            )
            if inner_html:
                body_text = clean_html_text(inner_html)
                if body_text:
                    break

        # Comments extraction from DOM (scoped to comment container when present)
        comments = []
        comment_region = ""
        for c_tag in ("div", "ul"):
            for cand_region in extract_all_balanced_tag_contents(
                body_html_region,
                c_tag,
                lambda attrs: (
                    extract_tag_attr(attrs, "id").strip().lower() in ("comment_wrap", "cmt_list")
                    or attrs_has_class(
                        attrs,
                        "comment_wrap",
                        "view_comment",
                        "comment_box",
                        "cmt_list",
                        "all-comment-list",
                        "comment-list",
                        "reply_box",
                    )
                ),
                include_unclosed=True,
            ):
                cand_lower = cand_region.lower()
                if cand_region.strip() and ("<p" in cand_lower or "<dd" in cand_lower):
                    comment_region = cand_region
                    break
            if comment_region:
                break

        search_scope = comment_region or body_html_region
        comment_matches = extract_all_balanced_tag_contents(
            search_scope,
            "p",
            lambda attrs: attrs_has_class(attrs, "usertxt"),
            include_unclosed=False,
        )
        if not comment_matches:
            comment_matches = extract_all_balanced_tag_contents(
                search_scope,
                "dd",
                lambda attrs: attrs_has_class(attrs, "usertxt"),
                include_unclosed=False,
            )
        if not comment_matches:
            if comment_region:
                txt_scope = comment_region
            else:
                # Avoid pulling generic <p class="txt"> from post body or footer when unscoped
                txt_scope = body_html_region
                for body_pred in (
                    lambda attrs: attrs_has_class(attrs, "writing_view_box"),
                    lambda attrs: attrs_has_class(attrs, "write_div"),
                    lambda attrs: any(
                        tok.startswith("thum-txt") for tok in extract_tag_attr(attrs, "class").lower().split()
                    ),
                ):
                    body_block = extract_first_balanced_tag(txt_scope, "div", body_pred, include_unclosed=True)
                    if body_block:
                        txt_scope = txt_scope.replace(body_block, " ", 1)
                footer_block = extract_first_balanced_tag(txt_scope, "footer", lambda _a: True, include_unclosed=True)
                if footer_block:
                    txt_scope = txt_scope.replace(footer_block, " ", 1)
            comment_matches = extract_all_balanced_tag_contents(
                txt_scope,
                "p",
                lambda attrs: attrs_has_class(attrs, "txt"),
                include_unclosed=False,
            )

        for c_html in comment_matches:
            cleaned_c = clean_html_text(c_html)
            if (
                cleaned_c
                and len(cleaned_c) > 5
                and not cleaned_c.startswith(("보이스리플", "[보이스리플]", "(보이스리플)"))
                and "삭제된 댓글입니다" not in cleaned_c
                and "댓글이 삭제되었습니다" not in cleaned_c
            ):
                comments.append(cleaned_c)

        if is_deleted_or_blocked_post_html(html_content, has_body_or_comments=bool(len(body_text.strip()) > 50 or comments)):
            return {}

        return {
            "url": post_url,
            "gallery_id": gallery_id,
            "post_id": post_id,
            "title": title,
            "author_badge": author_badge,
            "author_type": author_type,
            "published_at": published_at,
            "view_count": view_count,
            "upvote_count": upvote_count,
            "e_s_n_o": e_s_n_o,
            "body": body_text,
            "comments": comments
        }

    def classify_text(self, text: str) -> Tuple[str, Optional[str]]:
        """Classify text into target vehicle and category."""
        return classify_ev_text(text, vehicle_patterns=VEHICLE_PATTERNS, category_keywords=CATEGORY_KEYWORDS)

    def extract_complaint_records(
        self,
        post_data: Dict[str, Any],
        board_name: Optional[str] = None
    ) -> List[ComplaintRecord]:
        """Convert parsed post data into ComplaintRecord objects."""
        if not post_data or not isinstance(post_data, dict):
            return []
        records = []
        url = _strip_lone_surrogates(str(post_data.get("url") or "").strip())
        title = _strip_lone_surrogates(str(post_data.get("title") or "").strip())
        body = _strip_lone_surrogates(str(post_data.get("body") or "").strip())
        if not url or not title:
            return []
        raw_comments = post_data.get("comments")
        comments = raw_comments if isinstance(raw_comments, list) else []
        gallery_id = _strip_lone_surrogates(str(post_data.get("gallery_id") or "electriccar"))
        b_name = _strip_lone_surrogates(str(board_name or f"디시인사이드 {GALLERIES.get(gallery_id, {}).get('name', gallery_id)}"))
        author_badge = _strip_lone_surrogates(str(post_data.get("author_badge") or "").strip()) or "ㅇㅇ"
        author_type = _strip_lone_surrogates(str(post_data.get("author_type") or "").strip()) or "dc_fixed_nick"
        published_at = _strip_lone_surrogates(str(post_data.get("published_at") or ""))

        # Check post body
        combined_post = f"{title}\n{body}"
        veh, cat = self.classify_text(combined_post)
        if cat and len(body) >= 20:
            slang = extract_slang_terms(combined_post, self.slang_dict)
            rec_id = f"DC_{cat.upper()[:4]}_{int(hashlib.sha256(url.encode('utf-8', errors='replace')).hexdigest(), 16) % 100000:05d}"
            severity = self._determine_severity(cat, combined_post)
            topic = self._extract_defect_topic(cat, combined_post)
            rec = ComplaintRecord(
                id=rec_id,
                platform="dcinside",
                board_name=b_name,
                post_url=url,
                post_title=title,
                target_vehicle=veh,
                category=cat,
                defect_topic=topic,
                raw_quote=body[:600],
                slang_terms=slang,
                severity=severity,
                platform_metadata={
                    "author_type": author_type,
                    "author_badge": author_badge,
                    "view_count": safe_non_negative_int(post_data.get("view_count"), 0),
                    "upvote_count": safe_non_negative_int(post_data.get("upvote_count"), 0),
                    "comment_count": len(comments),
                    "published_at": published_at,
                }
            )
            valid, _ = rec.validate()
            if valid:
                records.append(rec)

        # Check individual comments
        for idx, comment in enumerate(comments):
            if not isinstance(comment, str):
                continue
            comment_clean = _strip_lone_surrogates(comment.strip())
            c_veh, c_cat = self.classify_text(comment_clean)
            if c_cat and len(comment_clean) >= 15:
                c_slang = extract_slang_terms(comment_clean, self.slang_dict)
                rec_id = f"DC_{c_cat.upper()[:4]}_{int(hashlib.sha256((url + str(idx)).encode('utf-8', errors='replace')).hexdigest(), 16) % 100000:05d}"
                severity = self._determine_severity(c_cat, comment_clean)
                topic = self._extract_defect_topic(c_cat, comment_clean)
                rec = ComplaintRecord(
                    id=rec_id,
                    platform="dcinside",
                    board_name=b_name,
                    post_url=url,
                    post_title=f"[댓글] {title}",
                    target_vehicle=c_veh if c_veh != "BYD EV General" else veh,
                    category=c_cat,
                    defect_topic=topic,
                    raw_quote=comment_clean,
                    slang_terms=c_slang,
                    severity=severity,
                    platform_metadata={
                        "author_type": "dc_fluid_nick",
                        "author_badge": "댓글 작성자",
                        "view_count": 0,
                        "upvote_count": 0,
                        "comment_count": 0,
                        "published_at": published_at,
                    }
                )
                valid, _ = rec.validate()
                if valid:
                    records.append(rec)

        return records

    def load_seed_records(self, limit: Optional[int] = None) -> List[ComplaintRecord]:
        """Load fallback records from seed dataset when live scraping is unavailable or restricted."""
        return load_platform_seed_records(
            platforms=("dcinside",),
            seed_filenames=("raw_dcinside_emerging.json", "compiled_complaints.json"),
            default_board_name="디시인사이드",
            limit=limit,
        )

    @staticmethod
    def _determine_severity(category: str, text: str) -> str:
        """Heuristic severity assessment."""
        return determine_complaint_severity(category, text)

    @staticmethod
    def _extract_defect_topic(category: str, text: str) -> str:
        """Derive technical defect topic string matching inventory."""
        return extract_defect_topic(category, text)


def main():
    parser = argparse.ArgumentParser(description="DC Inside Gallery Scraper")
    parser.add_argument("--galleries", nargs="+", default=["electriccar", "car_new1", "commercialvehicle", "ev"], help="Galleries to search")
    parser.add_argument("--keywords", nargs="+", default=["BYD", "아토3", "씰", "T4K", "중국 전기차", "마사다"], help="Search keywords")
    parser.add_argument("--limit", type=int, default=5, help="Max posts per gallery/keyword")
    default_output = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data",
        "dcinside_complaints.json",
    )
    parser.add_argument("--output", type=str, default=default_output, help="Output JSON path")
    args = parser.parse_args()

    eff_limit = max(0, int(args.limit))
    with DCInsideScraper() as scraper:
        all_records = []
        seen_post_keys = set()
        consecutive_failures = 0

        for gall in args.galleries:
            if consecutive_failures >= 5 or scraper.client.is_circuit_open(DC_BASE_URL):
                logger.warning("Halting scrape loop due to consecutive failures / open circuit breaker.")
                break
            for kw in args.keywords:
                if consecutive_failures >= 5 or scraper.client.is_circuit_open(DC_BASE_URL):
                    break
                items = scraper.search_gallery(gall, kw, max_pages=1)
                if not items:
                    if scraper.client.is_circuit_open(DC_BASE_URL):
                        consecutive_failures = 5
                        break
                    if getattr(scraper, "_last_search_failed", False):
                        consecutive_failures += 1
                    else:
                        consecutive_failures = 0
                else:
                    consecutive_failures = 0
                for item in items[:eff_limit]:
                    pid = item.get("post_id")
                    if not pid:
                        continue
                    dedup_key = f"{gall}:{pid}"
                    if dedup_key in seen_post_keys:
                        continue
                    seen_post_keys.add(dedup_key)
                    post_data = scraper.fetch_post_detail(gall, pid)
                    if post_data:
                        records = scraper.extract_complaint_records(post_data)
                        all_records.extend(records)

        if not all_records and scraper.cache_fallback:
            logger.warning("No records harvested from live DCInside site. Falling back to seed datasets.")
            all_records = scraper.load_seed_records(limit=eff_limit * len(args.galleries))

        save_complaints_json(all_records, args.output)
        print(f"Collected {len(all_records)} records from DC Inside.")


if __name__ == "__main__":
    main()
