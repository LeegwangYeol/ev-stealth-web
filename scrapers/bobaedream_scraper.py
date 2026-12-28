"""
Bobaedream Community Forum Multi-Board Scraper and Parser.
Searches and extracts posts, comments, and authentic user complaints regarding Chinese EVs.
Handles EUC-KR keyword encoding, session cookie warm-up, multi-board routing, and DOM parsing.
"""

import argparse
import hashlib
import html
import json
import logging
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
    encode_euc_kr_query,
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

logger = logging.getLogger("BobaedreamScraper")

BOBAE_BASE_URL = "https://www.bobaedream.co.kr"
BOBAE_SEARCH_URL = "https://www.bobaedream.co.kr/search"
BOBAE_LIST_URL = "https://www.bobaedream.co.kr/list"

# Board codes and Korean display names
BOBAE_BOARDS = {
    "national": "보배드림 국산차게시판",
    "import": "보배드림 수입차게시판",
    "freeb": "보배드림 자유게시판",
    "battle": "보배드림 시승기/배틀/찍찍",
    "electric": "보배드림 전기차게시판",
    "accident": "보배드림 교통사고/블랙박스",
    "cnews": "보배드림 자동차뉴스/토론",
}

# Keyword dictionary for category classification across all 5 categories
CATEGORY_KEYWORDS = COMMON_CATEGORY_KEYWORDS

# Multi-brand vehicle patterns across Tesla, Hyundai, Kia, Genesis, BYD, Mercedes, BMW, Porsche, Polestar, GM
VEHICLE_PATTERNS = COMMON_VEHICLE_PATTERNS


class BobaedreamScraper:
    """Multi-board scraper and parser for Bobaedream automotive forum."""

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
        # Enforce polite delay with jitter (2.0s - 4.0s) and burst cooldown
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
            min_delay=2.0,
            max_delay=4.0,
            connect_timeout=self.connect_timeout,
            read_timeout=self.read_timeout,
            enable_cache=self.enable_cache,
            cache_fallback=self.cache_fallback,
        )
        self.min_delay = 2.0
        self.max_delay = 4.0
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

    def __enter__(self) -> "BobaedreamScraper":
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
                    if isinstance(data, list):
                        return {str(item): {} for item in data}
            except Exception as e:
                logger.warning(f"Failed to load slang dictionary from {self.slang_path}: {e}")
        return {}

    def ensure_warm_up(self):
        """Warm up session cookie jar on Bobaedream."""
        if not self._warmed_up:
            if self.client and hasattr(self.client, "warm_up_session"):
                self.client.warm_up_session(BOBAE_BASE_URL)
            self._warmed_up = True

    def search_board(
        self,
        board_code: str,
        keyword: str,
        s_key: str = "sub_bod",
        max_pages: int = 1
    ) -> List[Dict[str, Any]]:
        """
        Search a specific Bobaedream board using EUC-KR GET list search.
        URL: https://www.bobaedream.co.kr/list?code={board_code}&s_cate=&s_key={s_key}&search={encoded_kw}&page={page}
        """
        self.ensure_warm_up()
        self._last_search_failed = False
        results = []
        kw_str = _strip_lone_surrogates(str(keyword or ""))
        clean_code = _strip_lone_surrogates(str(board_code or "")).strip() or "national"
        clean_s_key = _strip_lone_surrogates(str(s_key or "")).strip() or "sub_bod"
        safe_code = urllib.parse.quote(clean_code, safe="")
        safe_s_key = urllib.parse.quote(clean_s_key, safe="")
        eff_pages = normalize_max_pages(max_pages, default=1)

        seen_nos = set()
        for page in range(1, eff_pages + 1):
            try:
                encoded_kw = urllib.parse.quote(kw_str.encode("euc-kr"), safe="")
            except UnicodeEncodeError:
                encoded_kw = urllib.parse.quote(kw_str.encode("cp949", errors="replace"), safe="")

            search_url = f"{BOBAE_LIST_URL}?code={safe_code}&s_cate=&s_key={safe_s_key}&search={encoded_kw}&page={page}"
            logger.info(f"Searching Bobaedream [{clean_code}] for '{kw_str}' (Page {page})...")

            try:
                status, text, raw = self.client.request(
                    search_url,
                    method="GET",
                    referer=f"{BOBAE_BASE_URL}/",
                    encoding=None,
                    connect_timeout=self.connect_timeout,
                    read_timeout=self.read_timeout,
                )
            except Exception as e:
                logger.warning(f"Board search request error for [{clean_code}] keyword '{keyword}' on page {page}: {e}")
                self._last_search_failed = True
                break

            if status != 200 or not text:
                logger.warning(f"Board search request failed for [{clean_code}] keyword '{keyword}' on page {page}")
                self._last_search_failed = True
                break

            items = self.parse_board_list(text, clean_code)
            if not items:
                logger.info(f"No more items in [{clean_code}] for '{keyword}' on page {page}")
                break

            new_items = [it for it in items if not it.get("post_no") or it["post_no"] not in seen_nos]
            if not new_items:
                logger.info(f"Page {page} of [{clean_code}] repeated previously seen items. Halting loop.")
                break
            seen_nos.update(it["post_no"] for it in new_items if it.get("post_no"))
            results.extend(new_items)

        logger.info(f"Found {len(results)} items in Bobaedream [{clean_code}] for '{keyword}'.")
        return results

    def parse_board_list(self, html_content: str, board_code: str) -> List[Dict[str, Any]]:
        """Extract post items from a Bobaedream board list view."""
        if not html_content or not isinstance(html_content, str):
            return []
        body_html_region = strip_non_body_html(html_content)
        items = []
        view_href_re = re.compile(r"view(?:\.php)?\?", re.IGNORECASE)

        def _is_board_href(attrs: str) -> bool:
            href_val = extract_tag_attr(attrs, "href").strip()
            return bool(href_val and not any(c.isspace() for c in href_val) and view_href_re.search(href_val))

        matches = extract_all_balanced_tag_contents(
            body_html_region,
            "a",
            _is_board_href,
            include_attrs=True,
            include_unclosed=False,
        )

        seen_nos = set()
        for attrs, raw_title in matches:
            raw_href = extract_tag_attr(attrs, "href").strip()
            full_url = normalize_scraper_url(raw_href, BOBAE_BASE_URL)
            if not full_url or not is_allowed_domain_url(full_url, ("bobaedream.co.kr",)):
                continue
            if not re.search(r"[?&]code=[a-zA-Z0-9_]+", full_url, re.IGNORECASE):
                continue
            no_match = re.search(r"[?&]no=(\d+)", full_url, re.IGNORECASE)
            if not no_match:
                continue
            post_no = no_match.group(1)
            if post_no in seen_nos:
                continue

            clean_title = clean_html_text(raw_title)
            if (
                not clean_title
                or len(clean_title) < 2
                or re.match(r"^(?:\[공지\]|공지(?:\s|$|:|-)|\[필독\])", clean_title)
            ):
                continue

            seen_nos.add(post_no)
            items.append({
                "title": clean_title,
                "url": full_url,
                "board_code": board_code,
                "board_name": BOBAE_BOARDS.get(board_code, f"보배드림 ({board_code})"),
                "post_no": post_no
            })

        return items

    def search(self, keyword: str, max_pages: int = 2) -> List[Dict[str, Any]]:
        """
        Search Bobaedream community-wide using EUC-KR encoded POST form request.
        Returns list of found article items.
        """
        self.ensure_warm_up()
        self._last_search_failed = False
        results = []
        kw_str = _strip_lone_surrogates(str(keyword or ""))
        eff_pages = normalize_max_pages(max_pages, default=1)

        seen_keys = set()
        for page in range(1, eff_pages + 1):
            logger.info(f"Searching Bobaedream community search for '{kw_str}' (Page {page})...")
            post_data = encode_euc_kr_query({
                "keyword": kw_str,
                "searchName": "커뮤니티",
                "page": page,
            })

            try:
                status, text, raw = self.client.request(
                    BOBAE_SEARCH_URL,
                    method="POST",
                    data=post_data,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    referer=BOBAE_BASE_URL + "/",
                    encoding=None,
                    connect_timeout=self.connect_timeout,
                    read_timeout=self.read_timeout,
                )
            except Exception as e:
                logger.warning(f"Search request error for keyword '{keyword}' on page {page}: {e}")
                self._last_search_failed = True
                break

            if status != 200 or not text:
                logger.warning(f"Search request failed for keyword '{keyword}' on page {page}")
                self._last_search_failed = True
                break

            items = self.parse_search_results(text)
            if not items:
                logger.info(f"No more search results for '{keyword}' on page {page}")
                break

            def _item_key(it: Dict[str, Any]) -> str:
                if it.get("post_no"):
                    return f"{it.get('board_code')}:{it.get('post_no')}"
                return str(it.get("url") or "")

            new_items = [it for it in items if _item_key(it) not in seen_keys]
            if not new_items:
                logger.info(f"Search page {page} repeated previously seen items. Halting loop.")
                break
            seen_keys.update(_item_key(it) for it in new_items)
            results.extend(new_items)

        logger.info(f"Found {len(results)} search items for keyword '{keyword}' on Bobaedream.")
        return results

    def parse_search_results(self, html_content: str) -> List[Dict[str, Any]]:
        """Parse search results page HTML and extract post metadata."""
        if not html_content or not isinstance(html_content, str):
            return []
        body_html_region = strip_non_body_html(html_content)
        items = []
        seen_keys = set()
        view_href_re = re.compile(r"view(?:\.php)?\?", re.IGNORECASE)
        dt_blocks = extract_all_balanced_tag_contents(
            body_html_region,
            "dt",
            lambda _attrs: True,
            close_unclosed_at_next=True,
        )

        for dt_inner in dt_blocks:
            dt_trimmed = dt_inner.lstrip()
            dt_anchors = extract_all_balanced_tag_contents(
                dt_trimmed,
                "a",
                lambda attrs: bool(view_href_re.search(extract_tag_attr(attrs, "href"))),
                include_attrs=True,
                include_unclosed=False,
            )
            for a_attrs, raw_title in dt_anchors:
                href = extract_tag_attr(a_attrs, "href").strip()
                clean_title = clean_html_text(raw_title)
                if not clean_title or len(clean_title) < 2:
                    continue

                full_url = normalize_scraper_url(href, BOBAE_BASE_URL)
                if not full_url or not is_allowed_domain_url(full_url, ("bobaedream.co.kr",)):
                    continue
                code_match = re.search(r"[?&]code=([a-zA-Z0-9_-]+)", full_url, re.IGNORECASE)
                no_match = re.search(r"[?&]no=([0-9]+)", full_url, re.IGNORECASE)
                board_code = code_match.group(1) if code_match else "community"
                post_no = no_match.group(1) if no_match else ""
                dedup_key = f"{board_code}:{post_no}" if post_no else full_url
                if dedup_key in seen_keys:
                    break
                seen_keys.add(dedup_key)

                items.append({
                    "title": clean_title,
                    "url": full_url,
                    "board_code": board_code,
                    "board_name": BOBAE_BOARDS.get(board_code, f"보배드림 ({board_code})"),
                    "post_no": post_no
                })
                break

        return items

    def fetch_post_detail(self, post_url: str) -> Dict[str, Any]:
        """Fetch and parse post detail page including author, date, body, and comments."""
        norm_url = normalize_scraper_url(post_url, BOBAE_BASE_URL)
        if not norm_url or not is_allowed_domain_url(norm_url, ("bobaedream.co.kr",)):
            logger.warning(f"Invalid or off-domain Bobaedream post_url provided: {post_url!r}")
            return {}
        self.ensure_warm_up()
        try:
            status, text, raw = self.client.request(
                norm_url,
                method="GET",
                referer=BOBAE_BASE_URL + "/",
                encoding=None,
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
            )
        except Exception as e:
            logger.warning(f"Network error fetching Bobaedream post detail ({norm_url}): {e}")
            if norm_url in self.post_cache:
                logger.warning(f"Falling back to cached post for {norm_url} after request error.")
                return self.post_cache[norm_url]
            return {}

        if status != 200 or not text:
            if norm_url in self.post_cache:
                logger.warning(f"Failed to fetch Bobaedream post detail for {norm_url}; falling back to cached post.")
                return self.post_cache[norm_url]
            logger.warning(f"Failed to fetch post detail: {norm_url}")
            return {}

        is_truncated = getattr(self.client, "last_response_truncated", False) is True
        try:
            detail = self.parse_post_detail(text, norm_url)
            if has_meaningful_post_content(detail):
                has_body_or_comments = bool(
                    str(detail.get("body") or "").strip() or detail.get("comments")
                )
                if not has_body_or_comments:
                    if norm_url in self.post_cache:
                        logger.warning(
                            f"Bodyless/commentless shell response for {norm_url}; falling back to cached post."
                        )
                        return self.post_cache[norm_url]
                    return {}
                if not is_truncated:
                    if self.enable_cache:
                        bounded_cache_set(self.post_cache, norm_url, detail)
                elif norm_url in self.post_cache:
                    logger.warning(
                        f"Truncated Bobaedream response for {norm_url}; falling back to cached post."
                    )
                    return self.post_cache[norm_url]
                return detail
            if norm_url in self.post_cache:
                logger.warning(f"Parsed empty/deleted Bobaedream post detail for {norm_url}; falling back to cached post.")
                return self.post_cache[norm_url]
            return {}
        except Exception as e:
            logger.warning(f"Error parsing Bobaedream post detail ({norm_url}): {e}")
            if norm_url in self.post_cache:
                logger.warning(f"Falling back to cached post for {norm_url} after parse error.")
                return self.post_cache[norm_url]
            return {}

    def parse_post_detail(self, html_content: str, post_url: str) -> Dict[str, Any]:
        """Extract title, metadata, body text, and comments from Bobaedream post HTML."""
        if not html_content or not isinstance(html_content, str):
            return {}
        body_html_region = strip_non_body_html(html_content)

        # Title extraction (O(N))
        title = ""
        for tag_n, cls_list in (("strong", ("title",)), ("dt", ("tit",))):
            cand_html = extract_first_balanced_tag(
                body_html_region,
                tag_n,
                lambda attrs, cl=cls_list: attrs_has_class(attrs, *cl),
            )
            if cand_html:
                cand_title = clean_html_text(cand_html)
                if cand_title:
                    title = cand_title
                    break
        if not title:
            title_area_html = extract_first_balanced_tag(
                body_html_region,
                "div",
                lambda attrs: attrs_has_class(attrs, "titleArea"),
            )
            if title_area_html:
                for h_tag in ("h1", "h2", "h3", "strong", "dt"):
                    cand_html = extract_first_balanced_tag(title_area_html, h_tag, lambda _a: True)
                    if cand_html:
                        cand_title = clean_html_text(cand_html)
                        if cand_title:
                            title = cand_title
                            break
        if not title:
            for h_tag in ("h1", "h2", "h3"):
                cand_html = extract_first_balanced_tag(
                    body_html_region,
                    h_tag,
                    lambda attrs: attrs_has_class(attrs, "title", "tit", "subject", "bbs_title"),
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
                title = re.sub(r"[-|:]\s*보배드림\s*$", "", raw_doc_title).strip()

        # Metadata extraction (author, date, views)
        author = ""
        for cls_name in ("author", "userNick"):
            author_html = extract_first_balanced_tag(
                body_html_region,
                "span",
                lambda attrs, c=cls_name: attrs_has_class(attrs, c),
            )
            if author_html:
                cand_author = clean_html_text(author_html)
                if cand_author:
                    author = cand_author
                    break

        def _extract_bobae_date(fragment: str) -> str:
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
        date_container_html = ""
        for tag_name in ("span", "div", "dd", "td", "p", "li", "time"):
            date_attrs, date_inner = extract_first_balanced_tag(
                body_html_region,
                tag_name,
                lambda attrs: attrs_has_class(attrs, "date", "regdate", "wdate", "write_date"),
                include_attrs=True,
            )
            if date_attrs or date_inner:
                date_container_html = date_inner
                dt_attr = extract_tag_attr(date_attrs, "datetime").strip() if date_attrs else ""
                published_at = _extract_bobae_date(dt_attr) or _extract_bobae_date(clean_html_text(date_inner))
                if published_at:
                    break
        if not published_at:
            t_attrs, t_inner = extract_first_balanced_tag(
                body_html_region,
                "time",
                lambda _attrs: True,
                include_attrs=True,
            )
            if t_attrs or t_inner:
                dt_attr = extract_tag_attr(t_attrs, "datetime").strip() if t_attrs else ""
                published_at = _extract_bobae_date(dt_attr) or _extract_bobae_date(clean_html_text(t_inner))

        count_container_html = ""
        for tag_name in ("span", "div", "dd", "td", "p", "li"):
            count_container_html = extract_first_balanced_tag(
                body_html_region,
                tag_name,
                lambda attrs: attrs_has_class(attrs, "countGroup", "writerInfo"),
            )
            if count_container_html:
                break

        if not published_at and count_container_html:
            published_at = _extract_bobae_date(clean_html_text(count_container_html))
        if not published_at:
            published_at = _extract_bobae_date(clean_html_text(body_html_region))

        count_search_target = count_container_html or date_container_html
        view_count = 0
        view_match = (
            re.search(r'조회수?\s*(?::\s*)?(?:<[^>]+>\s*)*([0-9,]+)', count_search_target)
            if count_search_target
            else None
        )
        if not view_match:
            view_match = re.search(r'조회수?\s*(?::\s*)?(?:<[^>]+>\s*)*([0-9,]+)', body_html_region)
        if view_match:
            try:
                view_count = int(view_match.group(1).replace(",", ""))
            except ValueError:
                pass

        upvote_count = 0
        upvote_match = (
            re.search(r'추천\s*(?::\s*)?(?:<[^>]+>\s*)*([0-9,]+)', count_search_target)
            if count_search_target
            else None
        )
        if not upvote_match:
            upvote_match = re.search(r'추천\s*(?::\s*)?(?:<[^>]+>\s*)*([0-9,]+)', body_html_region)
        if upvote_match:
            try:
                upvote_count = int(upvote_match.group(1).replace(",", ""))
            except ValueError:
                pass

        # Body extraction
        body_text = ""
        for pred in (
            lambda attrs: attrs_has_class(attrs, "bodyCont"),
            lambda attrs: extract_tag_attr(attrs, "id").lower() == "print_area",
            lambda attrs: attrs_has_class(attrs, "content01"),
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

        # Comments extraction (scoped to comment container, with unclosed <dd> HTML4 fallback)
        comments = []
        cmt_cls_re = re.compile(
            r'(?<![\w-])class\s*=\s*(?:"[^"]*comment[^"]*"|\'[^\']*comment[^\']*\'|[^\s>]*comment[^\s>]*)',
            re.IGNORECASE,
        )
        cmt_id_re = re.compile(r'(?<![\w-])id\s*=\s*(?:"cmt_\d+"|\'cmt_\d+\'|cmt_\d+(?=[\s>]|$))', re.IGNORECASE)
        comment_region = extract_first_balanced_tag(
            body_html_region,
            "div",
            lambda attrs: (
                extract_tag_attr(attrs, "id").lower() == "cmt_list"
                or attrs_has_class(attrs, "cmt_list", "comment_list")
            ),
            include_unclosed=True,
        ).strip()
        scoped_comments = bool(comment_region)
        if not comment_region:
            matching_dls = [
                dl_inner
                for dl_inner in extract_all_balanced_tag_contents(body_html_region, "dl", lambda _attrs: True)
                if cmt_cls_re.search(dl_inner) or cmt_id_re.search(dl_inner)
            ]
            if matching_dls:
                comment_region = "\n".join(matching_dls).strip()
                scoped_comments = bool(comment_region)
        if not comment_region:
            comment_region = body_html_region

        def _is_comment_dd(attrs: str) -> bool:
            return bool(cmt_cls_re.search(attrs) or cmt_id_re.search(attrs))

        dd_token_re = re.compile(r"<(/?)dd(?=[\s>/])", re.IGNORECASE)
        dd_stack: List[Tuple[int, int, str, bool]] = []
        closed_matches: List[Tuple[int, int, str]] = []
        target_depth = 0
        pos = 0
        region_len = len(comment_region)
        while pos < region_len:
            dm = dd_token_re.search(comment_region, pos)
            if not dm:
                break
            gt_idx = _find_tag_end(comment_region, dm.end())
            if gt_idx == -1:
                break
            pos = gt_idx + 1
            if dm.group(1):
                if dd_stack:
                    t_start, b_start, _t_attrs, is_target = dd_stack.pop()
                    if is_target:
                        target_depth = max(0, target_depth - 1)
                        closed_matches.append((t_start, gt_idx + 1, comment_region[b_start : dm.start()]))
            else:
                attrs = comment_region[dm.end() : gt_idx]
                if _is_self_closing_attrs(attrs):
                    continue
                is_target = _is_comment_dd(attrs) if target_depth == 0 else False
                if is_target:
                    target_depth += 1
                dd_stack.append((dm.start(), gt_idx + 1, attrs, is_target))

        has_unclosed_target_dd = any(entry[3] for entry in dd_stack)
        if not has_unclosed_target_dd:
            comment_matches = [inner for _, _, inner in closed_matches]
        else:
            closed_spans = [(cs, ce) for cs, ce, _ in closed_matches]
            closed_starts = {cs for cs, _ in closed_spans}
            dd_dt_boundary_re = re.compile(
                r"<(dd|dt)(?=[\s>/])|</(?:dd|dl)\s*>|<footer(?=[\s>/])",
                re.IGNORECASE,
            )
            boundaries: List[Tuple[int, str, int, str]] = []
            pos = 0
            while pos < region_len:
                bm = dd_dt_boundary_re.search(comment_region, pos)
                if not bm:
                    break
                if any(cs < bm.start() < ce for cs, ce in closed_spans):
                    if bm.group(1) is None and not bm.group(0).lower().startswith("<footer"):
                        pos = bm.end()
                    else:
                        gt_skip = _find_tag_end(comment_region, bm.end())
                        pos = (gt_skip + 1) if gt_skip != -1 else bm.end()
                    continue
                if bm.group(1) is None:
                    boundaries.append((bm.start(), "stop", bm.end(), ""))
                    pos = bm.end()
                    continue
                gt_idx = _find_tag_end(comment_region, bm.end())
                if gt_idx == -1:
                    break
                attrs = comment_region[bm.end() : gt_idx]
                boundaries.append((bm.start(), bm.group(1).lower(), gt_idx + 1, attrs))
                pos = gt_idx + 1

            combined_matches: List[Tuple[int, str]] = [
                (cs, inner) for cs, _, inner in closed_matches
            ]
            for idx, (t_start, tag_kind, b_start, attrs) in enumerate(boundaries):
                if t_start in closed_starts:
                    continue
                if tag_kind != "dd" or _is_self_closing_attrs(attrs):
                    continue
                if not _is_comment_dd(attrs):
                    continue
                end_idx = boundaries[idx + 1][0] if idx + 1 < len(boundaries) else region_len
                combined_matches.append((t_start, comment_region[b_start:end_idx]))
            combined_matches.sort(key=lambda item: item[0])
            comment_matches = [inner for _, inner in combined_matches]

        if not comment_matches and scoped_comments:
            comment_matches = extract_all_balanced_tag_contents(
                comment_region,
                "div",
                lambda attrs: any(tok.startswith("comment_memo") for tok in extract_tag_attr(attrs, "class").lower().split()),
                include_unclosed=False,
            )
        if not comment_matches and scoped_comments:
            comment_matches = extract_all_balanced_tag_contents(
                comment_region,
                "li",
                lambda attrs: bool(cmt_cls_re.search(attrs)),
                include_unclosed=False,
            )

        for c_html in comment_matches:
            cleaned_c = clean_html_text(c_html)
            if (
                cleaned_c
                and len(cleaned_c) > 5
                and not cleaned_c.startswith(("신고", "삭제된"))
                and "삭제된 댓글입니다" not in cleaned_c
            ):
                comments.append(cleaned_c)

        if is_deleted_or_blocked_post_html(html_content, has_body_or_comments=bool(len(body_text.strip()) > 50 or comments)):
            return {}
        if not str(title or "").strip() and not str(body_text or "").strip() and not comments:
            return {}

        return {
            "url": post_url,
            "title": title,
            "author": author,
            "published_at": published_at,
            "view_count": view_count,
            "upvote_count": upvote_count,
            "body": body_text,
            "comments": comments
        }

    def classify_text(self, text: str) -> Tuple[str, Optional[str]]:
        """
        Classify text to identify:
        1. Target Vehicle
        2. Category (parking, charging, rain_driving, hill_climbing)
        """
        return classify_ev_text(text, vehicle_patterns=VEHICLE_PATTERNS, category_keywords=CATEGORY_KEYWORDS)

    def extract_complaint_records(
        self,
        post_data: Dict[str, Any],
        board_name: Optional[str] = None
    ) -> List[ComplaintRecord]:
        """
        Convert post and comments into standardized ComplaintRecord objects.
        """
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
        b_name = _strip_lone_surrogates(str(board_name or "보배드림 커뮤니티"))
        published_at = _strip_lone_surrogates(str(post_data.get("published_at") or ""))
        author = _strip_lone_surrogates(str(post_data.get("author") or "").strip()) or "보배드림 유저"

        # Check post body
        combined_post = f"{title}\n{body}"
        veh, cat = self.classify_text(combined_post)
        if cat and len(body) >= 20:
            slang = extract_slang_terms(combined_post, self.slang_dict)
            rec_id = f"BOBAE_{cat.upper()[:4]}_{int(hashlib.sha256(url.encode('utf-8', errors='replace')).hexdigest(), 16) % 100000:05d}"
            severity = self._determine_severity(cat, combined_post)
            topic = self._extract_defect_topic(cat, combined_post)
            rec = ComplaintRecord(
                id=rec_id,
                platform="bobaedream",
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
                    "author_type": "bobae_user",
                    "author_badge": author,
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
                rec_id = f"BOBAE_{c_cat.upper()[:4]}_{int(hashlib.sha256((url + str(idx)).encode('utf-8', errors='replace')).hexdigest(), 16) % 100000:05d}"
                severity = self._determine_severity(c_cat, comment_clean)
                topic = self._extract_defect_topic(c_cat, comment_clean)
                rec = ComplaintRecord(
                    id=rec_id,
                    platform="bobaedream",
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
                        "author_type": "bobae_commenter",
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
            platforms=("bobaedream",),
            seed_filenames=("raw_bobae_emerging.json", "compiled_complaints.json"),
            default_board_name="보배드림",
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
    parser = argparse.ArgumentParser(description="Bobaedream Multi-Board Community Scraper")
    parser.add_argument("--boards", nargs="+", default=["national", "import", "freeb", "battle", "electric", "accident"], help="Board codes")
    parser.add_argument("--keywords", nargs="+", default=["BYD", "아토3", "씰", "T4K", "중국 전기차", "마사다"], help="Search keywords")
    parser.add_argument("--limit", type=int, default=5, help="Max posts to parse per board/keyword")
    default_output = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data",
        "bobaedream_complaints.json",
    )
    parser.add_argument("--output", type=str, default=default_output, help="Output JSON path")
    args = parser.parse_args()

    eff_limit = max(0, int(args.limit))
    with BobaedreamScraper() as scraper:
        all_records = []
        seen_urls = set()
        consecutive_failures = 0

        for b_code in args.boards:
            if consecutive_failures >= 5 or scraper.client.is_circuit_open(BOBAE_BASE_URL):
                logger.warning("Halting scrape loop due to consecutive failures / open circuit breaker.")
                break
            for kw in args.keywords:
                if consecutive_failures >= 5 or scraper.client.is_circuit_open(BOBAE_BASE_URL):
                    break
                logger.info(f"Searching Bobaedream [{b_code}] for keyword: {kw}")
                items = scraper.search_board(b_code, kw, max_pages=1)
                if not items:
                    if scraper.client.is_circuit_open(BOBAE_BASE_URL):
                        consecutive_failures = 5
                        break
                    if getattr(scraper, "_last_search_failed", False):
                        consecutive_failures += 1
                    else:
                        consecutive_failures = 0
                else:
                    consecutive_failures = 0
                for item in items[:eff_limit]:
                    item_url = item.get("url")
                    if not item_url:
                        continue
                    item_post_no = str(item.get("post_no") or "").strip()
                    item_board = str(item.get("board_code") or b_code).strip()
                    canon_url = normalize_scraper_url(item_url, BOBAE_BASE_URL) or item_url
                    dedup_key = f"{item_board}:{item_post_no}" if item_post_no else canon_url
                    if dedup_key in seen_urls or canon_url in seen_urls:
                        continue
                    seen_urls.add(dedup_key)
                    seen_urls.add(canon_url)
                    post_data = scraper.fetch_post_detail(canon_url)
                    if post_data:
                        records = scraper.extract_complaint_records(post_data, board_name=BOBAE_BOARDS.get(b_code, f"보배드림 ({b_code})"))
                        all_records.extend(records)

        if not all_records and scraper.cache_fallback:
            logger.warning("No records harvested from live Bobaedream site. Falling back to seed datasets.")
            all_records = scraper.load_seed_records(limit=eff_limit * len(args.boards))

        save_complaints_json(all_records, args.output)
        print(f"Collected {len(all_records)} records from Bobaedream.")


if __name__ == "__main__":
    main()
