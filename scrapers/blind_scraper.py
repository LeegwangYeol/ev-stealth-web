"""
Blind Korea Automotive Discussion Scraper and Parser.
Searches and extracts posts, comments, and authentic verified-insider complaints regarding Chinese EVs.
Parses Next.js SSR JSON state (__NEXT_DATA__), OpenGraph metadata, and DOM structures with corporate badge tracking.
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

logger = logging.getLogger("BlindScraper")


def _is_deleted_next_post(obj: Dict[str, Any]) -> bool:
    """Return True if a Blind __NEXT_DATA__ article/post dict indicates deletion or removal."""
    for key in ("isDeleted", "deleted", "is_deleted", "is_delete"):
        val = obj.get(key)
        if isinstance(val, bool) and val:
            return True
        if isinstance(val, (int, float)) and math.isfinite(val) and val != 0:
            return True
        if isinstance(val, str) and val.strip().lower() in ("1", "y", "yes", "true"):
            return True
    status = str(obj.get("status") or obj.get("articleStatus") or "").strip().lower()
    return status in ("deleted", "removed", "blocked")

BLIND_BASE_URL = "https://www.teamblind.com"
BLIND_KR_URL = "https://www.teamblind.com/kr"
BLIND_AUTO_TOPIC_URL = "https://www.teamblind.com/kr/topics/자동차"
MAX_TOPIC_PAGES = 1000

_RE_NEXT_OPEN = re.compile(r"<!--|<script(?=[\s>/])", re.IGNORECASE)
_RE_NEXT_CLOSE_SCRIPT = re.compile(r"</script\s*>", re.IGNORECASE)
_RE_BLIND_POST_HREF = re.compile(
    r"^(?:(?:https?:)?//(?:www\.)?teamblind\.com)?/kr/post/.+",
    re.IGNORECASE,
)

# Keyword dictionary for category classification across all 5 categories
CATEGORY_KEYWORDS = COMMON_CATEGORY_KEYWORDS

# Multi-brand vehicle patterns across Tesla, Hyundai, Kia, Genesis, BYD, Mercedes, BMW, Porsche, Polestar, GM
VEHICLE_PATTERNS = COMMON_VEHICLE_PATTERNS


class BlindScraper:
    """Scraper and parser for public Blind automotive topic posts and permalinks."""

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

    def __enter__(self) -> "BlindScraper":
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
        """Warm up session cookie jar on Blind."""
        if not self._warmed_up:
            if self.client and hasattr(self.client, "warm_up_session"):
                self.client.warm_up_session(BLIND_KR_URL)
            self._warmed_up = True

    def build_google_dork_query(self, keyword: str, category: Optional[str] = None) -> str:
        """
        Build Google Dorking search query string for targeting Blind posts.
        e.g., site:teamblind.com/kr/post "BYD" ("충전" OR "주차" OR "빗길" OR "등판")
        """
        category_filters = {
            "parking": '("주차" OR "어라운드뷰" OR "왜곡" OR "센서" OR "지하주차장")',
            "charging": '("충전" OR "급속" OR "튕김" OR "굼벵이" OR "LFP" OR "BMS")',
            "rain_driving": '("빗길" OR "타이어" OR "배트맨" OR "피쉬테일" OR "와이퍼" OR "팬텀")',
            "hill_climbing": '("등판" OR "언덕" OR "롤백" OR "오토홀드" OR "거북이" OR "쓰로틀링")',
        }
        filter_str = category_filters.get(category, '("단점" OR "결함" OR "후기" OR "불만" OR "시승")')
        return f'site:teamblind.com/kr/post "{keyword}" {filter_str}'

    def fetch_topic_posts(self, topic_name: str = "자동차", max_pages: int = 1) -> List[Dict[str, Any]]:
        """
        Fetch public topic feed items (e.g. /kr/topics/자동차) across up to max_pages.
        """
        self.ensure_warm_up()
        results: List[Dict[str, Any]] = []
        seen_ids = set()
        seen_urls = set()
        clean_topic = _strip_lone_surrogates(str(topic_name or "")).strip() or "자동차"
        encoded_topic = urllib.parse.quote(clean_topic, safe="")
        base_topic_url = f"{BLIND_KR_URL}/topics/{encoded_topic}"

        eff_pages = normalize_max_pages(max_pages, default=1, upper_bound=MAX_TOPIC_PAGES)

        for page in range(1, eff_pages + 1):
            topic_url = base_topic_url if page == 1 else f"{base_topic_url}?page={page}"
            logger.info(f"Fetching Blind topic feed (page {page}/{eff_pages}): {topic_url}")
            try:
                status, text, raw = self.client.request(
                    topic_url,
                    method="GET",
                    referer=BLIND_KR_URL,
                    encoding="utf-8",
                    connect_timeout=self.connect_timeout,
                    read_timeout=self.read_timeout,
                )
            except Exception as e:
                logger.warning(f"Error fetching Blind topic feed '{clean_topic}' (page {page}): {e}")
                break

            if status != 200 or not text:
                break

            items = self.parse_topic_feed(text, topic_name=clean_topic)
            if not items:
                break

            new_items = []
            for it in items:
                pid = str(it.get("post_id") or "").strip()
                item_url = str(it.get("url") or "").strip()
                if (pid and pid in seen_ids) or (item_url and item_url in seen_urls):
                    continue
                if pid:
                    seen_ids.add(pid)
                if item_url:
                    seen_urls.add(item_url)
                new_items.append(it)

            if not new_items:
                logger.info(f"Page {page} of Blind topic '{clean_topic}' repeated previously seen items. Halting loop.")
                break
            results.extend(new_items)

        logger.info(f"Found {len(results)} posts in Blind topic '{clean_topic}'.")
        return results

    @staticmethod
    def _extract_next_data(html_content: str) -> Optional[Dict[str, Any]]:
        """Extract and parse __NEXT_DATA__ JSON while skipping HTML comments in O(N) time."""
        if not html_content or not isinstance(html_content, str):
            return None
        lower_html = html_content.lower()
        if "__next_data__" not in lower_html or "</script" not in lower_html:
            return None
        last_comment_end = html_content.rfind("-->")
        pos = 0
        n = len(html_content)
        while pos < n:
            m = _RE_NEXT_OPEN.search(html_content, pos)
            if not m:
                break
            if m.group(0) == "<!--":
                if last_comment_end == -1 or m.start() + 2 > last_comment_end:
                    pos = m.end()
                    continue
                end_c = html_content.find("-->", m.start() + 2)
                if end_c == -1:
                    pos = m.end()
                    continue
                pos = end_c + 3
                continue
            gt_idx = _find_tag_end(html_content, m.end())
            if gt_idx == -1:
                break
            attrs = html_content[m.end() : gt_idx]
            if _is_self_closing_attrs(attrs):
                pos = gt_idx + 1
                continue
            close_m = _RE_NEXT_CLOSE_SCRIPT.search(html_content, gt_idx + 1)
            if not close_m:
                break
            if extract_tag_attr(attrs, "id").strip().lower() == "__next_data__":
                try:
                    data = json.loads(html_content[gt_idx + 1 : close_m.start()])
                    return data if isinstance(data, dict) else None
                except Exception as e:
                    logger.debug(f"Failed to parse Blind __NEXT_DATA__: {e}")
                    return None
            pos = close_m.end()
        return None

    def parse_topic_feed(self, html_content: str, topic_name: str = "자동차") -> List[Dict[str, Any]]:
        """Parse Blind topic list HTML / Next.js SSR state."""
        if not html_content or not isinstance(html_content, str):
            return []
        items = []

        # Try extracting Next.js SSR __NEXT_DATA__
        data = self._extract_next_data(html_content)
        if data:
            try:
                props = data.get("props") if isinstance(data, dict) else None
                page_props = props.get("pageProps") if isinstance(props, dict) else {}
                if not isinstance(page_props, dict):
                    page_props = {}
                posts_list = page_props.get("articles") or page_props.get("posts") or []
                if not isinstance(posts_list, list):
                    posts_list = []
                seen_urls = set()
                seen_ids = set()
                for p in posts_list:
                    if not isinstance(p, dict):
                        continue
                    if _is_deleted_next_post(p):
                        continue
                    raw_pid = p.get("id")
                    if raw_pid is None or not str(raw_pid).strip():
                        raw_pid = p.get("article_id")
                    post_id = _strip_lone_surrogates(str(raw_pid).strip()) if raw_pid is not None and str(raw_pid).strip() else ""
                    if post_id and post_id in seen_ids:
                        continue
                    title = clean_html_text(str(p.get("title") or ""))
                    if not title or len(title) < 2:
                        continue
                    slug = _strip_lone_surrogates(str(p.get("slug") or "")).strip()
                    if slug.lower().startswith(("http://", "https://")) or slug.startswith("/"):
                        raw_url = slug
                    elif slug and post_id and not slug.endswith(f"-{post_id}") and slug != post_id:
                        raw_url = f"{BLIND_KR_URL}/post/{slug}-{post_id}"
                    elif slug or post_id:
                        raw_url = f"{BLIND_KR_URL}/post/{slug or post_id}"
                    else:
                        continue
                    url = normalize_scraper_url(raw_url, BLIND_BASE_URL)
                    if not url or not is_allowed_domain_url(url, ("teamblind.com",)) or url in seen_urls:
                        continue
                    seen_urls.add(url)
                    if post_id:
                        seen_ids.add(post_id)
                    user_obj = p.get("user") if isinstance(p.get("user"), dict) else {}
                    author_obj = p.get("author") if isinstance(p.get("author"), dict) else {}
                    company = _strip_lone_surrogates(
                        clean_html_text(
                            str(
                                user_obj.get("companyName")
                                or user_obj.get("company")
                                or author_obj.get("companyName")
                                or author_obj.get("company")
                                or ""
                            )
                        )
                    ).strip()
                    items.append({
                        "post_id": post_id,
                        "title": title,
                        "url": url,
                        "company": company,
                        "topic": topic_name,
                    })
                if items:
                    return items
            except Exception as e:
                logger.debug(f"Next.js SSR parsing notice for topic feed: {e}")

        # Fallback to linear O(N) DOM extraction on comment/script-stripped HTML
        body_html_region = strip_non_body_html(html_content)
        matches = extract_all_balanced_tag_contents(
            body_html_region,
            "a",
            lambda attrs: bool(_RE_BLIND_POST_HREF.match(html.unescape(extract_tag_attr(attrs, "href")).strip())),
            include_attrs=True,
            include_unclosed=False,
        )
        seen_urls = set()

        for attrs, inner in matches:
            href = html.unescape(extract_tag_attr(attrs, "href")).strip()
            full_url = normalize_scraper_url(href, BLIND_BASE_URL)
            if not full_url or not is_allowed_domain_url(full_url, ("teamblind.com",)) or full_url in seen_urls:
                continue

            clean_title = clean_html_text(inner)
            if not clean_title or len(clean_title) < 2:
                continue
            seen_urls.add(full_url)

            items.append({
                "url": full_url,
                "title": clean_title,
                "topic": topic_name,
            })

        return items

    def fetch_post_detail(self, post_url: str) -> Dict[str, Any]:
        """Fetch and parse Blind post detail page."""
        norm_url = normalize_scraper_url(post_url, BLIND_BASE_URL)
        if not norm_url or not is_allowed_domain_url(norm_url, ("teamblind.com",)):
            logger.warning(f"Invalid or off-domain Blind post_url provided: {post_url!r}")
            return {}
        self.ensure_warm_up()
        try:
            status, text, raw = self.client.request(
                norm_url,
                method="GET",
                referer=f"{BLIND_KR_URL}/topics/{urllib.parse.quote('자동차', safe='')}",
                encoding="utf-8",
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
            )
        except Exception as e:
            logger.warning(f"Network error fetching Blind post detail ({norm_url}): {e}")
            if norm_url in self.post_cache:
                logger.warning(f"Falling back to cached post for {norm_url} after request error.")
                return self.post_cache[norm_url]
            return {}

        if status != 200 or not text:
            if norm_url in self.post_cache:
                logger.warning(f"Failed to fetch Blind post detail for {norm_url}; falling back to cached post.")
                return self.post_cache[norm_url]
            logger.warning(f"Failed to fetch Blind post detail: {norm_url}")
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
                            f"Bodyless/commentless Blind shell for {norm_url}; falling back to cached post."
                        )
                        return self.post_cache[norm_url]
                    return {}
                if not is_truncated:
                    if self.enable_cache:
                        bounded_cache_set(self.post_cache, norm_url, detail)
                elif norm_url in self.post_cache:
                    logger.warning(
                        f"Truncated Blind response for {norm_url}; falling back to cached post."
                    )
                    return self.post_cache[norm_url]
                return detail
            if norm_url in self.post_cache:
                logger.warning(f"Parsed empty/deleted Blind post detail for {norm_url}; falling back to cached post.")
                return self.post_cache[norm_url]
            return {}
        except Exception as e:
            logger.warning(f"Error parsing Blind post detail ({norm_url}): {e}")
            if norm_url in self.post_cache:
                logger.warning(f"Falling back to cached post for {norm_url} after parse error.")
                return self.post_cache[norm_url]
            return {}

    def parse_post_detail(self, html_content: str, post_url: str) -> Dict[str, Any]:
        """
        Extract title, author company badge, body, and comments from Blind post HTML.
        Prioritizes Next.js __NEXT_DATA__ SSR JSON, with robust DOM fallback.
        """
        if not html_content or not isinstance(html_content, str):
            return {}
        # 1. Attempt Next.js SSR JSON Extraction
        data = self._extract_next_data(html_content)
        if data:
            try:
                props = data.get("props") if isinstance(data, dict) else None
                page_props = props.get("pageProps") if isinstance(props, dict) else {}
                if not isinstance(page_props, dict):
                    page_props = {}
                post = page_props.get("article") or page_props.get("post") or {}

                if isinstance(post, dict) and post:
                    if _is_deleted_next_post(post):
                        return {}
                    title = str(post.get("title") or "")
                    body = str(post.get("body") or "")
                    if not body.strip():
                        body = str(post.get("content") or "")
                    user_obj = post.get("user") if isinstance(post.get("user"), dict) else {}
                    author_obj = post.get("author") if isinstance(post.get("author"), dict) else {}
                    company = _strip_lone_surrogates(
                        clean_html_text(
                            str(
                                user_obj.get("companyName")
                                or user_obj.get("company")
                                or author_obj.get("companyName")
                                or author_obj.get("company")
                                or ""
                            )
                        )
                    ).strip() or "블라인드 인증유저"
                    published_at = _strip_lone_surrogates(
                        str(post.get("created_at") or "").strip()
                        or str(post.get("registered_at") or "").strip()
                        or str(post.get("createdAt") or "").strip()
                    )
                    raw_views = post.get("view_count")
                    if raw_views is None:
                        raw_views = post.get("count_views")
                    if raw_views is None:
                        raw_views = post.get("viewCount")
                    raw_likes = post.get("like_count")
                    if raw_likes is None:
                        raw_likes = post.get("count_likes")
                    if raw_likes is None:
                        raw_likes = post.get("likeCount")
                    view_count = safe_non_negative_int(raw_views, 0)
                    upvote_count = safe_non_negative_int(raw_likes, 0)

                    comments = []
                    raw_comments = post.get("comments") or page_props.get("comments") or []
                    if not isinstance(raw_comments, list):
                        raw_comments = []
                    for c in raw_comments:
                        if not isinstance(c, dict):
                            continue
                        if _is_deleted_next_post(c):
                            continue
                        c_body = str(c.get("body") or "")
                        if not c_body.strip():
                            c_body = str(c.get("content") or "")
                        c_user_obj = c.get("user") if isinstance(c.get("user"), dict) else {}
                        c_author_obj = c.get("author") if isinstance(c.get("author"), dict) else {}
                        c_comp = (
                            _strip_lone_surrogates(
                                clean_html_text(
                                    str(
                                        c_user_obj.get("companyName")
                                        or c_user_obj.get("company")
                                        or c_author_obj.get("companyName")
                                        or c_author_obj.get("company")
                                        or ""
                                    )
                                )
                            )
                            .replace("[", "")
                            .replace("]", "")
                            .strip()
                        )
                        cleaned_c = clean_html_text(c_body)
                        if cleaned_c and len(cleaned_c) > 5:
                            prefix = f"[{c_comp}] " if c_comp else ""
                            comments.append(f"{prefix}{cleaned_c}")

                    clean_title = clean_html_text(title)
                    clean_body = clean_html_text(body)
                    if clean_title or clean_body or comments:
                        return {
                            "url": post_url,
                            "title": clean_title,
                            "company": company,
                            "author_badge": company,
                            "published_at": published_at,
                            "view_count": view_count,
                            "upvote_count": upvote_count,
                            "body": clean_body,
                            "comments": comments
                        }
            except Exception as e:
                logger.debug(f"Failed to parse Blind __NEXT_DATA__: {e}")

        # 2. DOM & OpenGraph Fallback Extraction (O(N) tag extraction)
        body_html_region = strip_non_body_html(html_content)
        title = ""
        title_html = extract_first_balanced_tag(
            body_html_region,
            "h1",
            lambda attrs: attrs_has_class(attrs, "article-title"),
        )
        if title_html:
            title = clean_html_text(title_html)
        if not title:
            title = extract_meta_content(html_content, "og:title")

        company = "블라인드 인증유저"
        comp_clean = ""
        company_html = extract_first_balanced_tag(
            body_html_region,
            "span",
            lambda attrs: attrs_has_class(attrs, "company"),
        )
        if company_html:
            comp_clean = clean_html_text(company_html)
        if not comp_clean:
            author_info_html = extract_first_balanced_tag(
                body_html_region,
                "div",
                lambda attrs: attrs_has_class(attrs, "author-info"),
            )
            if author_info_html:
                company_html = extract_first_balanced_tag(
                    author_info_html,
                    "span",
                    lambda _attrs: True,
                )
                if company_html:
                    comp_clean = clean_html_text(company_html)
        if comp_clean:
            company = comp_clean

        body = ""
        has_dom_body = False
        for body_cls in ("article-content", "post-desc"):
            inner_html = extract_first_balanced_tag(
                body_html_region,
                "div",
                lambda attrs, cls=body_cls: attrs_has_class(attrs, cls),
                include_unclosed=True,
            )
            if inner_html:
                body = clean_html_text(inner_html)
                if body:
                    has_dom_body = True
                    break
        if not body:
            body = extract_meta_content(html_content, "og:description")

        comments = []
        comment_matches = extract_all_balanced_tag_contents(
            body_html_region,
            "div",
            lambda attrs: attrs_has_class(attrs, "comment-item"),
            close_unclosed_at_next=True,
        )
        if not comment_matches:
            comment_matches = extract_all_balanced_tag_contents(
                body_html_region,
                "p",
                lambda attrs: attrs_has_class(attrs, "comment-text"),
                close_unclosed_at_next=True,
            )

        for c_html in comment_matches:
            cleaned_c = clean_html_text(c_html)
            if cleaned_c and len(cleaned_c) > 5:
                comments.append(cleaned_c)

        if is_deleted_or_blocked_post_html(
            html_content,
            has_body_or_comments=bool((has_dom_body and len(body.strip()) > 50) or comments),
        ):
            return {}
        if not str(title or "").strip() and not str(body or "").strip() and not comments:
            return {}

        published_at = ""
        for meta_prop in ("article:published_time", "og:article:published_time", "published_time", "date"):
            meta_date = extract_meta_content(html_content, meta_prop).strip()
            if meta_date:
                published_at = _strip_lone_surrogates(meta_date)
                break
        if not published_at:
            t_attrs, t_inner = extract_first_balanced_tag(
                body_html_region,
                "time",
                lambda _attrs: True,
                include_attrs=True,
            )
            if t_attrs or t_inner:
                published_at = _strip_lone_surrogates(
                    (extract_tag_attr(t_attrs, "datetime") if t_attrs else "").strip()
                    or clean_html_text(t_inner)
                )
        def _extract_valid_blind_date(fragment: str) -> str:
            if not fragment:
                return ""
            for dm in re.finditer(
                r"(?<!\d)(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})(?:[T\s]+(\d{2}:\d{2}(?::\d{2})?))?",
                fragment,
            ):
                y, mo, da, tm = dm.groups()
                if 1990 <= int(y) <= 2100 and 1 <= int(mo) <= 12 and 1 <= int(da) <= 31:
                    base = f"{y}-{int(mo):02d}-{int(da):02d}"
                    return f"{base} {tm}" if tm else base
            return ""

        if not published_at:
            for d_tag in ("span", "div", "p", "li"):
                d_inner = extract_first_balanced_tag(
                    body_html_region,
                    d_tag,
                    lambda attrs: attrs_has_class(attrs, "date", "time", "created", "regdate", "article-date"),
                )
                if d_inner:
                    d_clean = clean_html_text(d_inner)
                    published_at = _extract_valid_blind_date(d_clean)
                    if published_at:
                        break
        if not published_at:
            header_region = body_html_region
            for marker in ("article-content", "post-desc"):
                if marker in header_region:
                    header_region = header_region.split(marker, 1)[0]
                    break
            header_text = clean_html_text(header_region)
            published_at = _extract_valid_blind_date(header_text)

        return {
            "url": post_url,
            "title": title,
            "company": company,
            "author_badge": company,
            "published_at": published_at,
            "view_count": 0,
            "upvote_count": 0,
            "body": body,
            "comments": comments
        }

    def classify_text(self, text: str) -> Tuple[str, Optional[str]]:
        """Classify text into target vehicle and category."""
        return classify_ev_text(text, vehicle_patterns=VEHICLE_PATTERNS, category_keywords=CATEGORY_KEYWORDS)

    def extract_complaint_records(
        self,
        post_data: Dict[str, Any],
        board_name: str = "블라인드 자동차"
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
        b_name = _strip_lone_surrogates(str(board_name or "").strip()) or "블라인드 자동차"
        company = _strip_lone_surrogates(str(post_data.get("company") or "").strip()) or "블라인드 재직자"
        published_at = _strip_lone_surrogates(str(post_data.get("published_at") or ""))

        # Check post body
        combined_post = f"{title}\n{body}"
        veh, cat = self.classify_text(combined_post)
        if cat and len(body) >= 20:
            slang = extract_slang_terms(combined_post, self.slang_dict)
            rec_id = f"BLIND_{cat.upper()[:4]}_{int(hashlib.sha256(url.encode('utf-8', errors='replace')).hexdigest(), 16) % 100000:05d}"
            severity = self._determine_severity(cat, combined_post)
            topic = self._extract_defect_topic(cat, combined_post)
            rec = ComplaintRecord(
                id=rec_id,
                platform="blind",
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
                    "author_type": "blind_verified_company",
                    "author_badge": company,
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
            # Extract commenter company badge first e.g. [LG에너지솔루션]
            c_comp_match = re.match(r"^\[([^\]]+)\]\s*(.*)", comment_clean, re.DOTALL)
            if c_comp_match:
                c_badge = c_comp_match.group(1).strip() or "블라인드 직장인"
                c_text = c_comp_match.group(2).strip()
            else:
                c_badge = "블라인드 직장인"
                c_text = comment_clean
            if len(c_text) < 15:
                continue
            c_veh, c_cat = self.classify_text(c_text)
            if c_cat:

                c_slang = extract_slang_terms(c_text, self.slang_dict)
                rec_id = f"BLIND_{c_cat.upper()[:4]}_{int(hashlib.sha256((url + str(idx)).encode('utf-8', errors='replace')).hexdigest(), 16) % 100000:05d}"
                severity = self._determine_severity(c_cat, c_text)
                topic = self._extract_defect_topic(c_cat, c_text)
                rec = ComplaintRecord(
                    id=rec_id,
                    platform="blind",
                    board_name=b_name,
                    post_url=url,
                    post_title=f"[댓글] {title}",
                    target_vehicle=c_veh if c_veh != "BYD EV General" else veh,
                    category=c_cat,
                    defect_topic=topic,
                    raw_quote=c_text,
                    slang_terms=c_slang,
                    severity=severity,
                    platform_metadata={
                        "author_type": "blind_verified_company",
                        "author_badge": c_badge,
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
            platforms=("blind",),
            seed_filenames=("raw_blind_emerging.json", "compiled_complaints.json"),
            default_board_name="블라인드",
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
    parser = argparse.ArgumentParser(description="Blind Korea Automotive Discussion Scraper")
    parser.add_argument("--keywords", nargs="+", default=["BYD", "아토3", "씰", "T4K", "중국 전기차"], help="Keywords to search")
    parser.add_argument("--topic", type=str, default="자동차", help="Blind topic channel")
    default_output = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data",
        "blind_complaints.json",
    )
    parser.add_argument("--output", type=str, default=default_output, help="Output JSON path")
    args = parser.parse_args()

    with BlindScraper() as scraper:
        all_records = []

        topic_items = scraper.fetch_topic_posts(topic_name=args.topic, max_pages=1)
        keywords = [str(kw).strip().lower() for kw in (args.keywords or []) if str(kw).strip()]
        if keywords:
            matched_items = [
                it for it in topic_items
                if any(kw in str(it.get("title") or "").lower() for kw in keywords)
            ]
            other_items = [
                it for it in topic_items
                if not any(kw in str(it.get("title") or "").lower() for kw in keywords)
            ]
            ordered_items = matched_items + other_items
        else:
            ordered_items = topic_items

        for item in ordered_items[:10]:
            item_url = item.get("url") if isinstance(item, dict) else None
            if not item_url:
                continue
            post_data = scraper.fetch_post_detail(item_url)
            if post_data:
                if keywords:
                    searchable = "\n".join(
                        [
                            str(post_data.get("title") or ""),
                            str(post_data.get("body") or ""),
                            *[str(c) for c in (post_data.get("comments") or [])],
                        ]
                    ).lower()
                    if not any(kw in searchable for kw in keywords):
                        continue
                records = scraper.extract_complaint_records(post_data)
                all_records.extend(records)

        if not all_records and scraper.cache_fallback:
            logger.warning("No records harvested from live Blind topic. Falling back to seed datasets.")
            all_records = scraper.load_seed_records(limit=10)

        save_complaints_json(all_records, args.output)
        print(f"Collected {len(all_records)} records from Blind.")


if __name__ == "__main__":
    main()
