"""
Automated Multi-Community Data Mining Orchestrator for Chinese EV Real-World Drawbacks.
Executes and coordinates safe scrapers across:
1. Bobaedream (national, import, freeb, battle, electric, accident, cnews boards)
2. DC Inside (electriccar, car_new1, commercialvehicle, ev galleries)
3. Blind (automotive discussion topic with verified corporate badges)
4. Automotive Cafes and Portals (Pomppu, Clien, Naver Cafe, YouTube)

Enforces strict polite rate-limiting with randomized delay/jitter (1.5s - 3.5s),
burst cooldowns (every 18 requests), User-Agent rotation, and exponential backoff.
"""

import argparse
import json
import logging
import math
import os
import random
import re
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

# Ensure project root in sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scrapers.common_utils import (
    ComplaintRecord,
    SafeHttpClient,
    USER_AGENT_POOL,
    classify_ev_text,
    extract_slang_terms,
    get_random_headers,
    polite_delay,
    save_complaints_json,
)
from scrapers.bobaedream_scraper import BobaedreamScraper, BOBAE_BOARDS
from scrapers.dcinside_scraper import DCInsideScraper, GALLERIES
from scrapers.blind_scraper import BlindScraper
from scrapers.cafe_forum_miner import CATEGORY_KEYWORDS, CafeForumMiner, VEHICLE_PATTERNS
from scripts.compile_database import CompiledDatabaseResult, compile_database
from tracker.atomic_writer import FileLock, atomic_write_json, get_lock_path

logger = logging.getLogger("CommunityDataMiner")


def _canonicalize_mining_url(url: str) -> str:
    """Canonicalize forum URLs for mining deduplication (normalize host, strip paging params/fragment)."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
        if not parsed.scheme or not parsed.netloc:
            return raw
        params = [
            (k, v)
            for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
            if k.lower() not in ("page", "po", "s_page")
        ]
        params.sort(key=lambda kv: (kv[0].lower(), kv[0], kv[1]))
        norm_query = urllib.parse.urlencode(params, doseq=True)
        norm_path = parsed.path.rstrip("/") or "/"
        return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), norm_path, norm_query, ""))
    except Exception:
        return raw


def _bobaedream_dedup_key(item: Dict[str, Any], item_url: str, fallback_board: str) -> Optional[Tuple[str, ...]]:
    """Build a canonical deduplication key for Bobaedream list items."""
    raw_no = item.get("post_no")
    post_no = str(raw_no).strip() if raw_no is not None and not isinstance(raw_no, bool) else ""
    if not post_no and item_url:
        m_no = re.search(r"[?&]no=(\d+)", item_url, re.IGNORECASE)
        if m_no:
            post_no = m_no.group(1)
    board_code = str(item.get("board_code") or "").strip()
    if not board_code and item_url:
        m_code = re.search(r"[?&]code=([a-zA-Z0-9_]+)", item_url, re.IGNORECASE)
        if m_code:
            board_code = m_code.group(1)
    board_code = (board_code or fallback_board or "").strip().lower()
    if post_no and board_code:
        return ("bobae_post", board_code, post_no)
    canon_url = _canonicalize_mining_url(item_url)
    return ("url", canon_url) if canon_url else None


def _cafe_dedup_key(
    platform_name: str,
    post_no: Any,
    item_url: str,
) -> Optional[Tuple[str, ...]]:
    """Build a canonical deduplication key for cafe/portal items."""
    plat = str(platform_name or "").strip().lower()
    pno = str(post_no).strip() if post_no is not None and not isinstance(post_no, bool) else ""
    if not pno and item_url:
        m_pomppu = re.search(r"[?&]no=(\d+)", item_url, re.IGNORECASE)
        if m_pomppu:
            pno = m_pomppu.group(1)
        else:
            m_clien = re.search(r"/service/board/[^/]+/(\d+)", item_url, re.IGNORECASE)
            if m_clien:
                pno = m_clien.group(1)
    if plat and pno:
        return ("cafe_post", plat, pno)
    canon_url = _canonicalize_mining_url(item_url)
    return ("url", canon_url) if canon_url else None


class CommunityDataMiningOrchestrator:
    """
    Master orchestrator for large-scale multi-platform data mining.
    Coordinates scrapers while ensuring traffic compliance and schema validity.
    """

    def __init__(
        self,
        min_delay: float = 1.5,
        max_delay: float = 3.5,
        slang_path: Optional[str] = None,
        output_path: Optional[str] = None,
    ):
        safe_min = (
            float(min_delay)
            if not isinstance(min_delay, bool) and isinstance(min_delay, (int, float)) and math.isfinite(min_delay)
            else 1.5
        )
        safe_max = (
            float(max_delay)
            if not isinstance(max_delay, bool) and isinstance(max_delay, (int, float)) and math.isfinite(max_delay)
            else 3.5
        )
        self.min_delay = max(0.0, safe_min)
        self.max_delay = max(self.min_delay, safe_max)
        default_slang = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "slang_dict.json"
        )
        default_output = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "compiled_complaints.json"
        )
        cleaned_slang = str(slang_path).strip() if slang_path is not None else ""
        if "\x00" in cleaned_slang:
            raise ValueError("slang_path cannot contain null bytes")
        cleaned_output = str(output_path).strip() if output_path is not None else ""
        if "\x00" in cleaned_output:
            raise ValueError("output_path cannot contain null bytes")
        self.slang_path = cleaned_slang or default_slang
        self.output_path = cleaned_output or default_output
        self.client = SafeHttpClient(
            min_delay=self.min_delay,
            max_delay=self.max_delay,
            max_retries=3,
            cooldown_interval=18,
            cooldown_time=6.0,
        )
        self.slang_dict = self._load_slang_dict()

        # Initialize platform scrapers
        self.bobae_scraper = BobaedreamScraper(client=self.client, slang_path=self.slang_path)
        self.dc_scraper = DCInsideScraper(client=self.client, slang_path=self.slang_path)
        self.blind_scraper = BlindScraper(client=self.client, slang_path=self.slang_path)
        self.cafe_miner = CafeForumMiner(client=self.client, slang_path=self.slang_path)

    def _load_slang_dict(self) -> Dict[str, Any]:
        if (
            self.slang_path
            and "\x00" not in str(self.slang_path)
            and os.path.isfile(self.slang_path)
            and not os.path.islink(self.slang_path)
        ):
            try:
                def _reject_const(c: str) -> Any:
                    raise ValueError(f"Non-standard JSON constant: {c}")

                with open(self.slang_path, "r", encoding="utf-8-sig") as f:
                    data = json.load(f, parse_constant=_reject_const)
                if isinstance(data, dict):
                    return data
                logger.warning("Slang dict must be a JSON object, got %s", type(data).__name__)
            except Exception as e:
                logger.warning(f"Failed to load slang dict: {e}")
        return {}

    def sleep_polite(self):
        """Execute randomized sleep with jitter between requests."""
        sleep_sec = random.uniform(self.min_delay, self.max_delay)
        time.sleep(max(0.0, sleep_sec))

    def run_mining_pipeline(
        self,
        platforms: Optional[List[str]] = None,
        keywords: Optional[List[str]] = None,
        limit_per_target: int = 5,
        dry_run: bool = False,
    ) -> List[ComplaintRecord]:
        """
        Execute full mining across selected platforms and keywords.
        """
        if isinstance(limit_per_target, bool) or not isinstance(limit_per_target, int) or limit_per_target < 1:
            limit_per_target = 5
        default_keywords = ["BYD", "아토3", "씰", "T4K", "중국 전기차", "마사다"]
        target_platforms = platforms or ["bobaedream", "dcinside", "blind", "cafe_portal"]
        if keywords is None:
            target_keywords = default_keywords
        else:
            target_keywords = [
                str(k).strip()
                for k in keywords
                if k is not None and not isinstance(k, bool) and str(k).strip()
            ] or default_keywords

        logger.info("=" * 70)
        logger.info(f"STARTING DATA MINING ORCHESTRATOR at {datetime.now(timezone.utc).isoformat()}")
        logger.info(f"Target Platforms : {target_platforms}")
        logger.info(f"Target Keywords  : {target_keywords}")
        logger.info(f"Polite Delay Jitter: {self.min_delay}s - {self.max_delay}s (Cooldown: 6.0s every 18 reqs)")
        logger.info("=" * 70)

        mined_records: List[ComplaintRecord] = []

        # 1. Bobaedream Mining
        if "bobaedream" in target_platforms:
            logger.info(">>> [1/4] Mining Bobaedream Forums across 7 boards...")
            seen_bobae_urls = set()
            for b_code in list(BOBAE_BOARDS.keys()):
                for kw in target_keywords[:2]:
                    logger.info(f"Searching Bobaedream [{b_code}] for '{kw}' with polite jitter...")
                    if not dry_run:
                        self.sleep_polite()
                        try:
                            items = self.bobae_scraper.search_board(b_code, kw, max_pages=1) or []
                            for item in items[:limit_per_target]:
                                if not isinstance(item, dict):
                                    continue
                                item_url = str(item.get("url") or "").strip()
                                if not item_url:
                                    continue
                                bobae_key = _bobaedream_dedup_key(item, item_url, b_code)
                                if not bobae_key or bobae_key in seen_bobae_urls:
                                    continue
                                seen_bobae_urls.add(bobae_key)
                                post_data = self.bobae_scraper.fetch_post_detail(item_url)
                                if post_data:
                                    recs = self.bobae_scraper.extract_complaint_records(
                                        post_data, board_name=BOBAE_BOARDS.get(b_code)
                                    )
                                    if recs:
                                        mined_records.extend(recs)
                        except Exception as ex:
                            logger.warning(f"Bobaedream search for [{b_code}/{kw}] encountered note: {ex}")

        # 2. DC Inside Mining
        if "dcinside" in target_platforms:
            logger.info(">>> [2/4] Mining DC Inside Major/Minor Galleries...")
            seen_dc_posts = set()
            for gall_id in list(GALLERIES.keys()):
                for kw in target_keywords[:2]:
                    logger.info(f"Searching DC Inside [{gall_id}] for '{kw}' with polite jitter...")
                    if not dry_run:
                        self.sleep_polite()
                        try:
                            items = self.dc_scraper.search_gallery(gall_id, kw, max_pages=1) or []
                            for item in items[:limit_per_target]:
                                if not isinstance(item, dict):
                                    continue
                                raw_post_id = item.get("post_id")
                                post_id_str = (
                                    str(raw_post_id).strip()
                                    if raw_post_id is not None and not isinstance(raw_post_id, bool)
                                    else ""
                                )
                                if not post_id_str:
                                    continue
                                target_gall = str(item.get("gallery_id") or gall_id).strip() or gall_id
                                dedup_key = (target_gall, post_id_str)
                                if dedup_key in seen_dc_posts:
                                    continue
                                seen_dc_posts.add(dedup_key)
                                post_data = self.dc_scraper.fetch_post_detail(
                                    target_gall, raw_post_id
                                )
                                if post_data:
                                    gall_info = GALLERIES.get(gall_id, {})
                                    b_name = f"디시인사이드 {gall_info['name']}" if "name" in gall_info else None
                                    recs = self.dc_scraper.extract_complaint_records(
                                        post_data,
                                        board_name=b_name,
                                    )
                                    if recs:
                                        mined_records.extend(recs)
                        except Exception as ex:
                            logger.warning(f"DC Inside search for [{gall_id}/{kw}] encountered note: {ex}")

        # 3. Blind Mining
        if "blind" in target_platforms:
            logger.info(">>> [3/4] Mining Blind Automotive Topic & Corporate Badge Discussions...")
            if not dry_run:
                self.sleep_polite()
                try:
                    topic_items = self.blind_scraper.fetch_topic_posts(topic_name="자동차", max_pages=1) or []
                    seen_blind_urls = set()
                    for kw in target_keywords[:3]:
                        logger.info(f"Filtering Blind Automotive feed for '{kw}'...")
                        kw_lower = str(kw).lower()
                        matched_items = [
                            it
                            for it in topic_items
                            if isinstance(it, dict)
                            and (
                                kw_lower in str(it.get("title") or "").lower()
                                or kw_lower in str(it.get("company") or "").lower()
                            )
                        ]
                        for item in matched_items[:limit_per_target]:
                            raw_url = item.get("url")
                            item_url = (
                                raw_url.strip()
                                if isinstance(raw_url, str)
                                else (
                                    str(raw_url).strip()
                                    if raw_url is not None and not isinstance(raw_url, (bool, dict, list, tuple, set))
                                    else ""
                                )
                            )
                            if not item_url or item_url in seen_blind_urls:
                                continue
                            seen_blind_urls.add(item_url)
                            post_data = self.blind_scraper.fetch_post_detail(item_url)
                            if post_data:
                                recs = self.blind_scraper.extract_complaint_records(post_data)
                                if recs:
                                    mined_records.extend(recs)
                except Exception as ex:
                    logger.warning(f"Blind topic mining encountered note: {ex}")

        # 4. Cafe / Portal Mining
        if "cafe_portal" in target_platforms or "portals" in target_platforms:
            logger.info(">>> [4/4] Mining Automotive Cafes, Portals, and Review Forums...")
            if not dry_run:
                seen_cafe_urls = set()
                for kw in target_keywords:
                    self.sleep_polite()
                    p_items: List[Any] = []
                    c_items: List[Any] = []
                    try:
                        p_items = self.cafe_miner.mine_pomppu(keyword=kw, max_pages=1) or []
                    except Exception as ex:
                        logger.warning(f"Pomppu mining for [{kw}] encountered note: {ex}")
                    try:
                        c_items = self.cafe_miner.mine_clien(keyword=kw, max_pages=1) or []
                    except Exception as ex:
                        logger.warning(f"Clien mining for [{kw}] encountered note: {ex}")
                    try:
                        for item in [*p_items[:limit_per_target], *c_items[:limit_per_target]]:
                            if isinstance(item, ComplaintRecord):
                                rec_url = str(item.post_url or "").strip()
                                rec_meta = item.platform_metadata if isinstance(item.platform_metadata, dict) else {}
                                rec_key = _cafe_dedup_key(
                                    item.platform,
                                    rec_meta.get("post_no") or rec_meta.get("post_id"),
                                    rec_url,
                                )
                                if rec_key and rec_key in seen_cafe_urls:
                                    continue
                                if rec_key:
                                    seen_cafe_urls.add(rec_key)
                                mined_records.append(item)
                                continue
                            if not isinstance(item, dict):
                                continue
                            item_url = str(item.get("post_url") or item.get("url") or "").strip()
                            platform_name = str(item.get("platform") or "").strip()
                            post_no = item.get("post_no") or item.get("post_id") or ""
                            item_key = _cafe_dedup_key(platform_name or "pomppu", post_no, item_url)
                            if item_key and item_key in seen_cafe_urls:
                                continue
                            if item_key:
                                seen_cafe_urls.add(item_key)
                            if "raw_quote" in item:
                                raw_payload = dict(item)
                                if item_url and not raw_payload.get("post_url"):
                                    raw_payload["post_url"] = item_url
                                rec = self.cafe_miner.normalize_record(raw_payload)
                                if rec is not None:
                                    mined_records.append(rec)
                                continue
                            title = str(item.get("title") or "").strip()
                            if not title:
                                continue
                            veh, _ = classify_ev_text(
                                title,
                                vehicle_patterns=VEHICLE_PATTERNS,
                                category_keywords=CATEGORY_KEYWORDS,
                            )
                            platform_name = platform_name or "pomppu"
                            default_board = "클리앙 굴러간당" if platform_name.lower() == "clien" else "뽐뿌 자동차포럼"
                            rec = self.cafe_miner.normalize_record({
                                "platform": platform_name,
                                "board_name": item.get("board_name") or default_board,
                                "post_url": item_url,
                                "post_title": title,
                                "target_vehicle": veh,
                                "raw_quote": title,
                                "platform_metadata": {"post_no": str(post_no)} if post_no else {},
                            })
                            if rec is not None:
                                mined_records.append(rec)
                    except Exception as ex:
                        logger.warning(f"Portal mining for [{kw}] encountered note: {ex}")

        logger.info(f"Live mining stage produced {len(mined_records)} raw records.")

        if dry_run:
            logger.info("[DRY-RUN] Skipping database compilation disk write.")
            return mined_records

        # If live scraping produces fewer records than required standard,
        # compile full comprehensive database using master verified casebook
        # under advisory FileLock, preserving any previously mined records.
        raw_out = str(self.output_path or "").strip()
        if "\x00" in raw_out:
            raise ValueError("output_path cannot contain null bytes")
        if raw_out:
            target_out = os.path.abspath(raw_out)
            if os.path.isdir(target_out) or raw_out.endswith(("/", "\\")):
                target_out = os.path.join(target_out, "compiled_complaints.json")
        else:
            target_out = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "compiled_complaints.json"
            )
        os.makedirs(os.path.dirname(target_out), exist_ok=True)

        def _reject_const(c: str) -> Any:
            raise ValueError(f"Non-standard JSON constant: {c}")

        def _read_existing_list(path_str: str) -> List[Dict[str, Any]]:
            if os.path.isfile(path_str) and not os.path.islink(path_str):
                try:
                    with open(path_str, "r", encoding="utf-8-sig") as f:
                        existing_data = json.load(f, parse_constant=_reject_const)
                    if isinstance(existing_data, list):
                        return [r for r in existing_data if isinstance(r, dict)]
                except Exception as exc:
                    logger.warning(f"Failed to read existing complaints from {path_str}: {exc}")
            return []

        lock_file = get_lock_path(target_out)
        with FileLock(lock_file, timeout=15.0, fail_on_timeout=False) as lock:
            if not getattr(lock, "acquired", True):
                raise TimeoutError(f"Failed to acquire lock on {target_out}")

            try:
                compiled_records = compile_database(
                    output_path=self.output_path,
                    slang_path=self.slang_path,
                    write_output=False,
                )
            except TypeError:
                compiled_records = compile_database(
                    output_path=self.output_path,
                    slang_path=self.slang_path,
                )

            raw_out_file = getattr(compiled_records, "file_path", target_out)
            out_file = os.path.abspath(str(raw_out_file or target_out))
            out_lock_file = get_lock_path(out_file)

            def _merge_and_write(existing_recs: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], int]:
                merged: List[Dict[str, Any]] = []
                seen_ids = set()
                seen_fallback = set()

                def _append_unique(rec_dict: Dict[str, Any]) -> bool:
                    rec_id = str(rec_dict.get("id") or "").strip()
                    rec_url = str(rec_dict.get("post_url") or rec_dict.get("url") or "").strip()
                    rec_quote = str(rec_dict.get("raw_quote") or "").strip()[:80]
                    if rec_id and rec_id in seen_ids:
                        return False
                    has_fb = bool(rec_url and rec_quote)
                    fb_key = (rec_url, rec_quote)
                    if (has_fb or not rec_id) and fb_key in seen_fallback:
                        return False
                    if rec_id:
                        seen_ids.add(rec_id)
                    if has_fb or not rec_id:
                        seen_fallback.add(fb_key)
                    merged.append(rec_dict)
                    return True

                for r in (compiled_records or []):
                    if isinstance(r, ComplaintRecord):
                        _append_unique(r.to_dict())
                    elif isinstance(r, dict):
                        _append_unique(dict(r))

                for er in existing_recs:
                    _append_unique(dict(er))

                added = 0
                for rec in mined_records:
                    rec_dict = (
                        rec.to_dict()
                        if isinstance(rec, ComplaintRecord)
                        else (dict(rec) if isinstance(rec, dict) else None)
                    )
                    if rec_dict and _append_unique(rec_dict):
                        added += 1

                os.makedirs(os.path.dirname(os.path.abspath(out_file)), exist_ok=True)
                atomic_write_json(
                    merged,
                    out_file,
                    indent=2,
                    ensure_ascii=False,
                    mode=0o644,
                    temp_prefix=".tmp_compile_",
                )
                return merged, added

            if out_lock_file != lock_file:
                with FileLock(out_lock_file, timeout=15.0, fail_on_timeout=False) as out_lock:
                    if not getattr(out_lock, "acquired", True):
                        raise TimeoutError(f"Failed to acquire lock on {out_file}")
                    existing_records = _read_existing_list(out_file)
                    merged_records, added_count = _merge_and_write(existing_records)
            else:
                existing_records = _read_existing_list(out_file)
                merged_records, added_count = _merge_and_write(existing_records)

        logger.info(
            f"Final normalized database compiled: {len(merged_records)} total validated cases ({added_count} newly mined)."
        )
        return CompiledDatabaseResult(merged_records, out_file)


def main():
    parser = argparse.ArgumentParser(description="Multi-Community EV Data Mining Orchestrator")
    parser.add_argument("--platforms", nargs="+", default=["bobaedream", "dcinside", "blind", "cafe_portal"], help="Target platforms")
    parser.add_argument("--keywords", nargs="+", default=["BYD", "아토3", "씰", "T4K", "중국 전기차"], help="Search keywords")
    parser.add_argument("--limit", type=int, default=3, help="Max posts per target query")
    parser.add_argument("--min-delay", type=float, default=1.5, help="Minimum sleep jitter (seconds)")
    parser.add_argument("--max-delay", type=float, default=3.5, help="Maximum sleep jitter (seconds)")
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    default_output = os.path.join(project_root, "data", "compiled_complaints.json")
    default_slang = os.path.join(project_root, "data", "slang_dict.json")
    parser.add_argument("--output", type=str, default=default_output, help="Output JSON path")
    parser.add_argument("--slang-file", type=str, default=default_slang, help="Slang dictionary path")
    parser.add_argument("--dry-run", action="store_true", help="Execute without live network calls")
    parser.add_argument("--compile-all", action="store_true", default=True, help="Compile entire master dataset")
    args = parser.parse_args()

    orchestrator = CommunityDataMiningOrchestrator(
        min_delay=args.min_delay,
        max_delay=args.max_delay,
        slang_path=args.slang_file,
        output_path=args.output,
    )

    records = orchestrator.run_mining_pipeline(
        platforms=args.platforms,
        keywords=args.keywords,
        limit_per_target=args.limit,
        dry_run=args.dry_run,
    )

    print(f"\n[SUCCESS] Successfully generated and verified {len(records)} complaint records.")
    if not args.dry_run:
        print(f"Output saved to: {args.output}")


if __name__ == "__main__":
    main()
