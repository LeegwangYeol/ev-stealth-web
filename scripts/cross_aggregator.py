"""
cross_aggregator.py - Multi-Platform, Vehicle Model, Temporal Trends, & Contingency Analytics Engine.

Implements:
1. Cross-Platform Comparative Statistics: Bobaedream vs. DC Inside vs. Blind vs. Other Forums.
2. Vehicle Model Defect Profiling: Atto 3, Seal, Dolphin, Sealion 7, T4K, Masada 2-Van, ET-VAN.
3. Temporal Shift Modeling: 2024 (Fire Stigma) -> 2025 (Winter LFP / Monsoon) -> 2026 (Depreciation / AS).
4. Multi-Dimensional Contingency Tables & Pure Python Chi-Square Homogeneity Test.

Zero external runtime dependencies. Standard library only.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
import json
import math
import os
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

# Ensure project root in sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

try:
    from scripts.domain_tokenizer import DomainTokenizer
    from scripts.sentiment_engine import SentimentEngine
except ImportError:
    from domain_tokenizer import DomainTokenizer
    from sentiment_engine import SentimentEngine


_YEAR_REGEX = re.compile(r"(?<!\d)(202[4-6])(?:(?!\d)|(?=\d{4}(?!\d)))")
_COMMERCIAL_KEYWORDS = ("t4k", "masada", "van", "truck", "마사다", "이티밴", "1톤", "포터", "봉고")
_TESLA_KEYWORDS = ("tesla", "테슬라", "model 3", "model y", "model s", "model x", "사이버트럭", "cybertruck", "하이랜드", "주니퍼", "위버터빈")
_HMG_KEYWORDS = ("hyundai", "kia", "genesis", "ioniq", "아이오닉", "현대", "기아", "제네시스", "코나", "kona", "니로", "niro", "포터", "porter", "봉고", "bongo", "gv60", "eg80", "egv70", "iccu", "e-gmp")
_HMG_WORD_RE = re.compile(r"\b(?:ev3|ev6|ev9)\b")
_GLOBAL_KEYWORDS = ("mercedes", "벤츠", "benz", "bmw", "포르쉐", "porsche", "타이칸", "taycan", "폴스타", "polestar", "chevrolet", "쉐보레", "equinox", "이쿼녹스", "볼트ev", "볼트 ev", "볼트euv", "볼트 euv", "bolt ev", "bolt euv", "얼티엄", "ultium", "tcam", "티캠", "mk c2")
_GLOBAL_WORD_RE = re.compile(r"\b(?:eqa|eqb|eqe|eqs|i4|i5|i7|ix1|ix3|ix|bolt|gm)\b")
_BYD_KEYWORDS = ("byd", "비와이디", "비야디", "바이드", "atto", "아토", "seal", "돌핀", "dolphin", "sealion", "씰리온", "씨라이언", "t4k", "dfsk", "동풍소콘", "masada", "마사다", "et-van", "etvan", "이티밴", "제이스모빌리티", "짱차", "짱깨차")


def _safe_mean_dsi(dsi_values: List[float], dsi_sum: float) -> float:
    """Compute finite rounded mean DSI in [0.0, 10.0] without Inf overflow on extreme float inputs."""
    cnt = len(dsi_values)
    if cnt <= 0:
        return 0.0
    raw = dsi_sum / cnt if math.isfinite(dsi_sum) else sum(v / cnt for v in dsi_values)
    if not math.isfinite(raw):
        return 0.0
    clamped = max(0.0, min(10.0, raw))
    rounded = round(clamped, 2) + 0.0
    if not math.isfinite(rounded) or rounded == 0.0:
        return 0.0
    return rounded


def _match_brand_family_text(text: str) -> Optional[str]:
    """Match a lowercase text fragment to one of the 4 brand families, or None if unmatched."""
    if not text:
        return None
    if any(k in text for k in _TESLA_KEYWORDS):
        return "Tesla"
    if any(k in text for k in _HMG_KEYWORDS) or _HMG_WORD_RE.search(text):
        return "Hyundai_Kia_Genesis"
    if any(k in text for k in _GLOBAL_KEYWORDS) or _GLOBAL_WORD_RE.search(text):
        return "Global_Imports"
    if any(k in text for k in _BYD_KEYWORDS):
        return "BYD_Chinese"
    return None


def _classify_brand_family(record: Dict[str, Any]) -> str:
    """Classify record brand family primarily from target_vehicle before falling back to title/quote."""
    veh = str(record.get("target_vehicle") or "").lower()
    matched = _match_brand_family_text(veh)
    if matched is not None:
        return matched
    title = str(record.get("post_title") or "").lower()
    quote = str(record.get("raw_quote") or "").lower()
    matched = _match_brand_family_text(f"{title} {quote}")
    return matched if matched is not None else "BYD_Chinese"


def _safe_finite_float(val: Any, default: float) -> float:
    """Return finite float value or default when val is None, bool, NaN, Inf, or non-numeric."""
    if val is None or isinstance(val, bool):
        return default
    try:
        f = float(val)
        if not math.isfinite(f):
            return default
        return 0.0 if f == 0.0 else f
    except (ValueError, TypeError, OverflowError):
        return default


def _safe_bounded_float(val: Any, default: float, low: float, high: float) -> float:
    """Return finite float clamped to [low, high], normalizing -0.0 to 0.0."""
    bounded = max(low, min(high, _safe_finite_float(val, default)))
    return 0.0 if bounded == 0.0 else bounded


def _iter_record_dicts(records: Any) -> List[Dict[str, Any]]:
    """Safely extract dict entries from a sequence/iterable while rejecting scalar/dict/str inputs."""
    if not records or isinstance(records, (dict, str, bytes, bytearray)):
        return []
    try:
        return [r for r in records if isinstance(r, dict)]
    except TypeError:
        return []


class CrossAggregator:
    """
    Multi-Dimensional Aggregation and Comparative Statistical Engine for EV Complaints.
    """

    def __init__(
        self,
        tokenizer: Optional[DomainTokenizer] = None,
        sentiment_engine: Optional[SentimentEngine] = None
    ):
        self.tokenizer = tokenizer or DomainTokenizer()
        self.sentiment_engine = sentiment_engine or SentimentEngine(self.tokenizer)

    def analyze(
        self,
        records: List[Dict[str, Any]],
        precomputed_sentiments: Optional[Dict[int, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Execute comprehensive multi-dimensional aggregation across:
        1. Platforms
        2. Vehicle Models
        3. Temporal Periods (2024, 2025, 2026)
        4. Cross-tabulated Contingency Tables & Chi-Square Homogeneity
        """
        # Enrich records with sentiment and DSI if not already present
        enriched_records = []
        for r in _iter_record_dicts(records):
            sent_res = precomputed_sentiments.get(id(r)) if precomputed_sentiments is not None else None
            if sent_res is None:
                full_text = f"{r.get('post_title') or ''} {r.get('defect_topic') or ''} {r.get('raw_quote') or ''}"
                sent_res = self.sentiment_engine.classify(full_text)

            rec_copy = dict(r)
            rec_copy["sentiment_tier"] = getattr(sent_res, "tier_label", "NEGATIVE")
            rec_copy["polarity_score"] = _safe_bounded_float(getattr(sent_res, "polarity_score", -0.5), -0.5, -1.0, 1.0)
            rec_copy["dsi_score"] = _safe_bounded_float(getattr(sent_res, "dsi_score", 0.0), 0.0, 0.0, 10.0)
            rec_copy["dsi_breakdown"] = getattr(sent_res, "dsi_breakdown", {})
            rec_copy["detected_complaints"] = getattr(sent_res, "detected_complaints", [])
            enriched_records.append(rec_copy)

        platform_stats = self.aggregate_by_platform(enriched_records)
        brand_stats = self.aggregate_by_brand(enriched_records)
        vehicle_stats = self.aggregate_by_vehicle_model(enriched_records)
        temporal_stats = self.aggregate_by_temporal_trend(enriched_records)
        contingency_stats = self.build_contingency_tables(enriched_records)

        return {
            "total_records": len(enriched_records),
            "platforms": platform_stats,
            "brands": brand_stats,
            "vehicles": vehicle_stats,
            "temporal": temporal_stats,
            "contingency": contingency_stats,
        }

    def aggregate_by_brand(self, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Group complaints into 4 major Brand Families:
        1. Tesla
        2. Hyundai / Kia / Genesis (E-GMP & derivatives)
        3. Global Imports (Mercedes EQ, BMW i, Porsche Taycan, Polestar, GM Bolt)
        4. BYD & Chinese Passenger & Commercial EVs
        """
        brand_groups = {
            "Tesla": {
                "brand_family": "Tesla",
                "count": 0,
                "sentiment_counts": {"POSITIVE": 0, "NEUTRAL": 0, "NEGATIVE": 0, "STRONGLY_NEGATIVE": 0},
                "category_counts": {"parking": 0, "charging": 0, "rain_driving": 0, "hill_climbing": 0, "repair_as": 0},
                "dsi_sum": 0.0,
                "critical_defect_count": 0,  # DSI >= 7.5
                "toxic_sentiment_count": 0,   # Polarity <= -0.70
                "dominant_failure_vector": "센서 원가절감(비전 올인) 부작용 & 기가캐스팅/배터리 전손 폭탄",
                "core_slang_triggers": ["정신병 와이퍼", "마른 와이퍼질", "휠빵", "진흙 반죽", "옥토밸브 사망", "전손 폭탄", "할증 폭탄"],
            },
            "Hyundai_Kia_Genesis": {
                "brand_family": "Hyundai / Kia / Genesis",
                "count": 0,
                "sentiment_counts": {"POSITIVE": 0, "NEUTRAL": 0, "NEGATIVE": 0, "STRONGLY_NEGATIVE": 0},
                "category_counts": {"parking": 0, "charging": 0, "rain_driving": 0, "hill_climbing": 0, "repair_as": 0},
                "dsi_sum": 0.0,
                "critical_defect_count": 0,
                "toxic_sentiment_count": 0,
                "dominant_failure_vector": "ICCU 고속도로 셧다운 & 완속 3.5kW 디레이팅 & 하부 긁힘 배터리 통교체",
                "core_slang_triggers": ["ICCU 폭탄", "완속 반토막 패치", "뒤유리 걸레짝", "블라인드 에디션", "블핸 퇴짜", "하부 긁힘 2천만 원"],
            },
            "Global_Imports": {
                "brand_family": "Global Imports (German/Euro/US)",
                "count": 0,
                "sentiment_counts": {"POSITIVE": 0, "NEUTRAL": 0, "NEGATIVE": 0, "STRONGLY_NEGATIVE": 0},
                "category_counts": {"parking": 0, "charging": 0, "rain_driving": 0, "hill_climbing": 0, "repair_as": 0},
                "dsi_sum": 0.0,
                "critical_defect_count": 0,
                "toxic_sentiment_count": 0,
                "dominant_failure_vector": "파라시스 배터리 화재 포비아 & Continental MK C2 제동 상실 & 800V PTC 히터 고장",
                "core_slang_triggers": ["파라시스 폭탄", "스펀지 브레이크", "벽돌 페달", "얼음방 에디션", "냉동고 타이칸", "7천만원 전손", "티캠 먹통"],
            },
            "BYD_Chinese": {
                "brand_family": "BYD & Chinese EVs",
                "count": 0,
                "sentiment_counts": {"POSITIVE": 0, "NEUTRAL": 0, "NEGATIVE": 0, "STRONGLY_NEGATIVE": 0},
                "category_counts": {"parking": 0, "charging": 0, "rain_driving": 0, "hill_climbing": 0, "repair_as": 0},
                "dsi_sum": 0.0,
                "critical_defect_count": 0,
                "toxic_sentiment_count": 0,
                "dominant_failure_vector": "지하주차장 입차 거부 & 순정 타이어 웻그립 붕괴 & 저온 굼벵이 충전 & 중고 감가폭탄",
                "core_slang_triggers": ["짱깨차", "바퀴달린 알리익스프레스", "지하주차장 입차거부", "배트맨타이어", "피쉬테일", "굼벵이충전", "감가폭탄"],
            }
        }

        clean_records = _iter_record_dicts(records)
        for r in clean_records:
            tier = str(r.get("sentiment_tier") or "").strip().upper() or "NEGATIVE"
            cat = str(r.get("category") or "parking").strip().lower() or "parking"
            dsi = _safe_bounded_float(r.get("dsi_score"), 5.0, 0.0, 10.0)
            pol = _safe_bounded_float(r.get("polarity_score"), -0.5, -1.0, 1.0)

            # Classify Brand Family primarily from target_vehicle
            target_key = _classify_brand_family(r)

            grp = brand_groups[target_key]
            grp["count"] += 1
            grp["sentiment_counts"][tier] = grp["sentiment_counts"].get(tier, 0) + 1
            grp["category_counts"][cat] = grp["category_counts"].get(cat, 0) + 1
            grp["dsi_sum"] += dsi
            grp.setdefault("dsi_values", []).append(dsi)
            if dsi >= 7.5:
                grp["critical_defect_count"] += 1
            if pol <= -0.70:
                grp["toxic_sentiment_count"] += 1

        total_all = len(clean_records) or 1
        results = {}

        for key, grp in brand_groups.items():
            cnt = grp["count"]
            mean_dsi = _safe_mean_dsi(grp.get("dsi_values", []), grp["dsi_sum"])
            volume_share = round((cnt / total_all) * 100, 1)

            # Brand Defect Density (BDD) = Mean DSI
            bdd_score = mean_dsi
            # Critical Defect Ratio (CDR) = Count(DSI >= 7.5) / Count
            cdr_pct = round((grp["critical_defect_count"] / max(1, cnt)) * 100, 1)
            # Sentiment Toxicity Index (STI) = Count(Pol <= -0.70) / Count
            sti_pct = round((grp["toxic_sentiment_count"] / max(1, cnt)) * 100, 1)

            # Sentiment percentages
            sent_pct = {
                tier: round((grp["sentiment_counts"][tier] / max(1, cnt)) * 100, 1)
                for tier in ["POSITIVE", "NEUTRAL", "NEGATIVE", "STRONGLY_NEGATIVE"]
            }

            best_cat = max(grp["category_counts"].items(), key=lambda x: x[1]) if grp["category_counts"] else ("parking", 0)

            results[key] = {
                "brand_family": grp["brand_family"],
                "total_cases": cnt,
                "volume_share_pct": volume_share,
                "sentiment_counts": grp["sentiment_counts"],
                "sentiment_pct": sent_pct,
                "mean_dsi": bdd_score,
                "critical_defect_ratio_pct": cdr_pct,
                "sentiment_toxicity_index_pct": sti_pct,
                "category_breakdown": grp["category_counts"],
                "dominant_category": f"{best_cat[0]} ({best_cat[1]}건)",
                "dominant_failure_vector": grp["dominant_failure_vector"],
                "core_slang_triggers": grp["core_slang_triggers"],
            }

        return results

    def aggregate_by_platform(self, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Compute volume, 4-tier sentiment distribution, mean DSI, and slang density per platform."""
        platform_groups = defaultdict(lambda: {
            "count": 0,
            "sentiment_counts": {"POSITIVE": 0, "NEUTRAL": 0, "NEGATIVE": 0, "STRONGLY_NEGATIVE": 0},
            "dsi_sum": 0.0,
            "slang_count": 0,
            "token_count": 0,
            "complaint_counts": Counter(),
            "boards": set(),
        })

        clean_records = _iter_record_dicts(records)
        quote_tok_len_cache: Dict[str, int] = {}
        for r in clean_records:
            plat = (str(r.get("platform") or "").strip() or "unknown").lower()
            tier = str(r.get("sentiment_tier") or "").strip().upper() or "NEGATIVE"
            dsi = _safe_bounded_float(r.get("dsi_score"), 5.0, 0.0, 10.0)
            board = str(r.get("board_name") or "")
            quote = str(r.get("raw_quote") or "")
            raw_slangs = r.get("slang_terms")
            slangs = raw_slangs if isinstance(raw_slangs, (list, tuple, set)) else []

            tok_len = quote_tok_len_cache.get(quote)
            if tok_len is None:
                tok_len = max(1, len(self.tokenizer.tokenize(quote)))
                quote_tok_len_cache[quote] = tok_len

            group = platform_groups[plat]
            group["count"] += 1
            group["sentiment_counts"][tier] = group["sentiment_counts"].get(tier, 0) + 1
            group["dsi_sum"] += dsi
            group.setdefault("dsi_values", []).append(dsi)
            group["slang_count"] += len(slangs)
            group["token_count"] += tok_len
            group["boards"].add(board)

            raw_comps = r.get("detected_complaints")
            if isinstance(raw_comps, (list, tuple, set)):
                for comp in raw_comps:
                    group["complaint_counts"][str(comp)] += 1

        total_all = len(clean_records) or 1
        results = {}

        for plat, grp in platform_groups.items():
            cnt = grp["count"]
            mean_dsi = _safe_mean_dsi(grp.get("dsi_values", []), grp["dsi_sum"])
            volume_share = round((cnt / total_all) * 100, 1)

            # Sentiment percentages
            sent_pct = {
                tier: round((grp["sentiment_counts"][tier] / max(1, cnt)) * 100, 1)
                for tier in ["POSITIVE", "NEUTRAL", "NEGATIVE", "STRONGLY_NEGATIVE"]
            }

            # Slang density per 1,000 tokens
            slang_density = round((grp["slang_count"] / max(1, grp["token_count"])) * 1000, 1)

            # Top 3 complaints
            top_complaints = [
                {"name": name, "count": freq}
                for name, freq in grp["complaint_counts"].most_common(3)
            ]

            # Platform characterization summary
            if "bobae" in plat:
                demographics = "30대~50대 남성 자차 오너 / 정비 실무자"
                dominant_tone = "하체 섀시 셋업, 빗길 OE 타이어 배수성, 국내 AS 부품 수급망 비판"
            elif "dc" in plat:
                demographics = "10대~30대 자동차/전기차 갤러리 서브컬처 유저"
                dominant_tone = "격렬한 비하 슬랭 (짱깨차, 시한폭탄), 실시간 고장 빡침, 밈 조롱"
            elif "blind" in plat:
                demographics = "20대~40대 판교/여의도 대기업 및 테크 재직자"
                dominant_tone = "TCO 경제성 계산, 감가상각, 법인 업무용차 운용 피로도, 기계식 주차 제한"
            else:
                demographics = "전기차 동호회 실차주 및 포럼 이용자"
                dominant_tone = "실사용 충전 프로토콜 튕김, 전비 급락, 일상 결함 문의"

            results[plat] = {
                "platform_name": plat,
                "total_cases": cnt,
                "volume_share_pct": volume_share,
                "sentiment_counts": grp["sentiment_counts"],
                "sentiment_pct": sent_pct,
                "mean_dsi": mean_dsi,
                "slang_density_per_1k": slang_density,
                "top_complaints": top_complaints,
                "boards": sorted(list(grp["boards"])),
                "demographics": demographics,
                "dominant_tone": dominant_tone,
            }

        return results

    def aggregate_by_vehicle_model(self, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Segment vehicle models, calculate defect distributions, and compute Mean DSI."""
        vehicle_groups = defaultdict(lambda: {
            "count": 0,
            "category_counts": {"parking": 0, "charging": 0, "rain_driving": 0, "hill_climbing": 0, "repair_as": 0},
            "dsi_sum": 0.0,
            "complaint_counts": Counter(),
            "segment": "Passenger EV",
        })

        clean_records = _iter_record_dicts(records)
        for r in clean_records:
            veh = str(r.get("target_vehicle") or "").strip() or "Unknown EV"
            cat = str(r.get("category") or "parking").strip().lower() or "parking"
            dsi = _safe_bounded_float(r.get("dsi_score"), 5.0, 0.0, 10.0)

            # Determine segment
            is_commercial = any(c in veh.lower() for c in _COMMERCIAL_KEYWORDS)
            segment = "Commercial EV" if is_commercial else "Passenger EV"

            group = vehicle_groups[veh]
            group["count"] += 1
            group["category_counts"][cat] = group["category_counts"].get(cat, 0) + 1
            group["dsi_sum"] += dsi
            group.setdefault("dsi_values", []).append(dsi)
            group["segment"] = segment

            raw_comps = r.get("detected_complaints")
            if isinstance(raw_comps, (list, tuple, set)):
                for comp in raw_comps:
                    group["complaint_counts"][str(comp)] += 1

        total_all = len(clean_records) or 1
        results = {}

        # Primary defect symptoms mapping for vehicle models
        primary_symptoms = {
            # Tesla
            "Tesla Model Y": "비전 오토와이퍼 마른 긁힘/폭우 정지 및 위버터빈 휠 연석 긁힘",
            "Tesla Model 3": "USS 삭제 3D 진흙반죽 주차 왜곡 및 어퍼암 삐걱 소음 & 옥토밸브 동결",
            "Tesla Model X": "팔콘윙 도어 천장 배관 충돌 및 전동 액추에이터 고착",
            "Tesla Cybertruck": "액셀 페달 커버 미끄러짐 및 기가캐스팅 하부 충돌 전손",
            # Hyundai / Kia / Genesis
            "Hyundai Ioniq 5": "ICCU 파워모듈 소손 주행 중단 & 리어 와이퍼 부재 후방 시야 상실",
            "Kia EV6": "완속 충전구 과열 3.5kW 디레이팅 펌웨어 & 통합충전장치 고장",
            "Genesis GV60": "페이스커넥트 우천 미인식 & 크리스탈스피어 회전 걸림 소음",
            "Kia EV9": "12V 저전압 배터리 암전류 방전 벽돌 및 3열 승차감 롤링",
            # Global Imports
            "Mercedes-Benz EQE": "파라시스 파우치 셀 화재 포비아 및 스펀지 브레이크 제동 이질감",
            "BMW i4": "Continental MK C2 통합 브레이크 부스트 상실(벽돌 페달) 리콜",
            "Porsche Taycan": "800V PTC 히터 반도체 소손(얼음방) 및 배터리 하부 긁힘 7천만원 전손",
            "Polestar 2": "샤크안테나 TCAM 모듈 다운으로 인한 키리스 먹통 및 하드 승차감",
            "Chevrolet Bolt EV": "LG NCM622 배터리 셀 화재 리콜 및 80% 충전 강제 제한",
            # BYD & Chinese
            "BYD Atto 3": "순정 Atlas Batman 타이어 웻그립 붕괴(피쉬테일) 및 아파트 지하주차장 입차 거부",
            "BYD Seal": "공차중량 2.1t 기계식 주차타워 입고 불가 및 혹한기 LFP 굼벵이 충전",
            "BYD Dolphin": "전륜 휠스핀 및 후륜 토션빔 2열 승차감 꿀렁임/멀미",
            "BYD Sealion 7": "3D 어라운드뷰 어안렌즈 왜곡 및 15fps 프레임 드랍으로 인한 휠 긁힘",
            "BYD T4K 1-Ton Truck": "화물 적재 시 급경사 등판 모터 발열 쓰로틀링 (거북이모드 출력 제한)",
            "DFSK Masada 2-Van": "충전 커넥터 솔레노이드 락 고착(물림) 및 하부 볼트 붉은 녹 부식",
            "ET-VAN": "공공 급속 충전기 PLC 통신 튕김 및 혹한기 배터리 주행거리 반토막",
        }

        for veh, grp in vehicle_groups.items():
            cnt = grp["count"]
            mean_dsi = _safe_mean_dsi(grp.get("dsi_values", []), grp["dsi_sum"])
            share_pct = round((cnt / total_all) * 100, 1)

            best_cat = max(grp["category_counts"].items(), key=lambda x: x[1])
            dominant_cat = f"{best_cat[0]} ({best_cat[1]}건)"

            symptom = primary_symptoms.get(veh, "전장 시스템 및 배터리 결함")

            results[veh] = {
                "vehicle_name": veh,
                "segment": grp["segment"],
                "total_cases": cnt,
                "share_pct": share_pct,
                "category_breakdown": grp["category_counts"],
                "dominant_category": dominant_cat,
                "mean_dsi": mean_dsi,
                "primary_defect_symptom": symptom,
            }

        return results

    def aggregate_by_temporal_trend(self, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Group complaints into 3 temporal evolution eras:
        - 2024: Fire Phobia & Social Stigma Shock
        - 2025: Winter LFP Snail Charging & Monsoon Wet-Grip Reality
        - 2026: Used Car Depreciation Cliff & AS Parts Scarcity Crisis
        """
        temporal_groups = {
            "2024": {
                "era_title": "화재 포비아 충격 및 지하주차장 입차 거부 갈등기",
                "count": 0,
                "sentiment_counts": {"POSITIVE": 0, "NEUTRAL": 0, "NEGATIVE": 0, "STRONGLY_NEGATIVE": 0},
                "category_counts": Counter(),
                "dominant_keywords": ["지하주차장거부", "시한폭탄", "화재포비아", "보조금털이"],
                "primary_failure_class": "Social Conflict / Fire Perception",
                "dsi_sum": 0.0,
            },
            "2025": {
                "era_title": "혹한기 LFP 굼벵이 충전 및 장마철 배트맨 타이어 실경험기",
                "count": 0,
                "sentiment_counts": {"POSITIVE": 0, "NEUTRAL": 0, "NEGATIVE": 0, "STRONGLY_NEGATIVE": 0},
                "category_counts": Counter(),
                "dominant_keywords": ["굼벵이충전", "배트맨타이어", "피쉬테일", "BMS벽돌방전"],
                "primary_failure_class": "Charging / Battery & Wet Grip Hazard",
                "dsi_sum": 0.0,
            },
            "2026": {
                "era_title": "중고차 감가상각 폭탄 및 3개월 AS 부품난 위기기",
                "count": 0,
                "sentiment_counts": {"POSITIVE": 0, "NEUTRAL": 0, "NEGATIVE": 0, "STRONGLY_NEGATIVE": 0},
                "category_counts": Counter(),
                "dominant_keywords": ["감가폭탄", "부품수급3개월", "선전직구부품", "롤백덜컹"],
                "primary_failure_class": "Economic Depreciation & Maintenance Infrastructure",
                "dsi_sum": 0.0,
            },
        }

        clean_records = _iter_record_dicts(records)
        for r in clean_records:
            meta = r.get("platform_metadata")
            post_date = meta.get("post_date") if isinstance(meta, dict) else ""
            ts = next(
                (str(v).strip() for v in (r.get("collected_at"), r.get("date"), post_date) if v is not None and str(v).strip()),
                "",
            )
            match = _YEAR_REGEX.search(ts)
            year = match.group(1) if match else "2026"

            tier = str(r.get("sentiment_tier") or "").strip().upper() or "NEGATIVE"
            cat = str(r.get("category") or "parking").strip().lower() or "parking"
            dsi = _safe_bounded_float(r.get("dsi_score"), 5.0, 0.0, 10.0)

            grp = temporal_groups.get(year, temporal_groups["2026"])
            grp["count"] += 1
            grp["sentiment_counts"][tier] = grp["sentiment_counts"].get(tier, 0) + 1
            grp["category_counts"][cat] += 1
            grp["dsi_sum"] += dsi
            grp.setdefault("dsi_values", []).append(dsi)

        total_all = len(clean_records) or 1
        results = {}

        for yr, grp in sorted(temporal_groups.items()):
            cnt = grp["count"]
            mean_dsi = _safe_mean_dsi(grp.get("dsi_values", []), grp["dsi_sum"])
            volume_share = round((cnt / total_all) * 100, 1)

            neg_strong_cnt = grp["sentiment_counts"]["NEGATIVE"] + grp["sentiment_counts"]["STRONGLY_NEGATIVE"]
            neg_strong_ratio = round((neg_strong_cnt / cnt) * 100, 1) if cnt > 0 else 0.0

            results[yr] = {
                "year": yr,
                "era_title": grp["era_title"],
                "total_cases": cnt,
                "volume_share_pct": volume_share,
                "negative_strong_pct": neg_strong_ratio,
                "sentiment_breakdown": grp["sentiment_counts"],
                "category_distribution": dict(grp["category_counts"]),
                "dominant_keywords": grp["dominant_keywords"],
                "primary_failure_class": grp["primary_failure_class"],
                "mean_dsi": mean_dsi,
            }

        return results

    def build_contingency_tables(self, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Build Multi-Dimensional Contingency Tables and calculate Chi-Square Homogeneity tests.
        1. Platform x Sentiment Tier (Bobae vs DC vs Blind x 4 Tiers)
        2. Category x Vehicle Segment (4 Categories x Passenger vs Commercial)
        3. Brand Family x Category (Tesla vs Hyundai/Kia vs Global vs BYD x 4 Categories)
        4. Brand Family x Sentiment Tier (4 Brands x 4 Tiers)
        """
        clean_records = _iter_record_dicts(records)

        base_platforms = ["bobaedream", "dcinside", "blind", "naver_cafe", "clien", "pomppu"]
        extra_platforms = sorted({
            (str(r.get("platform") or "").strip() or "unknown").lower()
            for r in clean_records
            if (str(r.get("platform") or "").strip() or "unknown").lower() not in base_platforms
        })
        target_platforms = base_platforms + extra_platforms
        sentiment_tiers = ["POSITIVE", "NEUTRAL", "NEGATIVE", "STRONGLY_NEGATIVE"]
        categories = ["parking", "charging", "rain_driving", "hill_climbing", "repair_as"]
        segments = ["Passenger EV", "Commercial EV"]
        brand_families = ["Tesla", "Hyundai_Kia_Genesis", "Global_Imports", "BYD_Chinese"]

        plat_idx_map = {p: idx for idx, p in enumerate(target_platforms)}
        tier_idx_map = {t: idx for idx, t in enumerate(sentiment_tiers)}
        cat_idx_map = {c: idx for idx, c in enumerate(categories)}
        brand_idx_map = {b: idx for idx, b in enumerate(brand_families)}

        plat_sent_matrix: List[List[int]] = [[0] * len(sentiment_tiers) for _ in target_platforms]
        cat_seg_matrix: List[List[int]] = [[0] * len(segments) for _ in categories]
        brand_cat_matrix: List[List[int]] = [[0] * len(categories) for _ in brand_families]
        brand_sent_matrix: List[List[int]] = [[0] * len(sentiment_tiers) for _ in brand_families]

        # Single O(N) pass over clean_records to populate all 4 contingency matrices
        for r in clean_records:
            plat = (str(r.get("platform") or "").strip() or "unknown").lower()
            raw_tier = r.get("sentiment_tier")
            tier = (str(raw_tier).strip().upper() if raw_tier is not None else "") or "NEGATIVE"
            raw_cat = r.get("category")
            cat = (str(raw_cat).strip().lower() if raw_cat is not None else "") or "parking"
            target_veh_lower = str(r.get("target_vehicle") or "").lower()
            brand_idx = brand_idx_map[_classify_brand_family(r)]

            p_idx = plat_idx_map.get(plat)
            t_idx = tier_idx_map.get(tier)
            c_idx = cat_idx_map.get(cat)

            if p_idx is not None and t_idx is not None:
                plat_sent_matrix[p_idx][t_idx] += 1

            if c_idx is not None:
                seg_idx = 1 if any(v in target_veh_lower for v in _COMMERCIAL_KEYWORDS) else 0
                cat_seg_matrix[c_idx][seg_idx] += 1
                brand_cat_matrix[brand_idx][c_idx] += 1

            if t_idx is not None:
                brand_sent_matrix[brand_idx][t_idx] += 1

        chi2_plat, dof_plat, p_val_plat = self.compute_chi_square(plat_sent_matrix)
        chi2_cat, dof_cat, p_val_cat = self.compute_chi_square(cat_seg_matrix)
        chi2_brand_cat, dof_brand_cat, p_val_brand_cat = self.compute_chi_square(brand_cat_matrix)
        chi2_brand_sent, dof_brand_sent, p_val_brand_sent = self.compute_chi_square(brand_sent_matrix)

        return {
            "platform_sentiment": {
                "platforms": target_platforms,
                "tiers": sentiment_tiers,
                "matrix": plat_sent_matrix,
                "chi2_statistic": chi2_plat,
                "degrees_of_freedom": dof_plat,
                "p_value": p_val_plat,
                "interpretation": (
                    "플랫폼 간 감성 분포의 통계적 이질성(Heterogeneity)이 유의수준 5%에서 검정됨."
                    if p_val_plat <= 0.05
                    else "플랫폼 간 감성 분포의 차이가 유의수준 5%에서 통계적으로 유의하지 않음 (p > 0.05)."
                ),
            },
            "category_segment": {
                "categories": categories,
                "segments": segments,
                "matrix": cat_seg_matrix,
                "chi2_statistic": chi2_cat,
                "degrees_of_freedom": dof_cat,
                "p_value": p_val_cat,
                "interpretation": (
                    "승용 vs 상용 차종별 결함 카테고리 집중도 차이가 통계적으로 유의미함."
                    if p_val_cat <= 0.05
                    else "승용 vs 상용 차종별 결함 카테고리 집중도 차이가 유의수준 5%에서 통계적으로 유의하지 않음 (p > 0.05)."
                ),
            },
            "brand_category": {
                "brand_families": brand_families,
                "categories": categories,
                "matrix": brand_cat_matrix,
                "chi2_statistic": chi2_brand_cat,
                "degrees_of_freedom": dof_brand_cat,
                "p_value": p_val_brand_cat,
                "interpretation": (
                    "브랜드별 결함 발생 유형(주차, 충전, 우천주행, 등판)의 통계적 고유성이 입증됨."
                    if p_val_brand_cat <= 0.05
                    else "브랜드별 결함 발생 유형 분포 차이가 유의수준 5%에서 통계적으로 유의하지 않음 (p > 0.05)."
                ),
            },
            "brand_sentiment": {
                "brand_families": brand_families,
                "tiers": sentiment_tiers,
                "matrix": brand_sent_matrix,
                "chi2_statistic": chi2_brand_sent,
                "degrees_of_freedom": dof_brand_sent,
                "p_value": p_val_brand_sent,
                "interpretation": (
                    "브랜드 패밀리 간 유저 감성 독성(Toxicity) 및 극단 부정 비율의 유의미한 편차 확인."
                    if p_val_brand_sent <= 0.05
                    else "브랜드 패밀리 간 유저 감성 분포 편차가 유의수준 5%에서 통계적으로 유의하지 않음 (p > 0.05)."
                ),
            }
        }

    @staticmethod
    def compute_chi_square(contingency_matrix: List[List[int]]) -> Tuple[float, int, float]:
        """
        Pure Python implementation of Pearson's Chi-Square Test of Independence / Homogeneity.
        Returns: (chi2_statistic, degrees_of_freedom, p_value_approx)
        """
        if not contingency_matrix or not isinstance(contingency_matrix, (list, tuple)):
            return 0.0, 0, 1.0
        if not all(isinstance(row, (list, tuple)) for row in contingency_matrix):
            return 0.0, 0, 1.0
        row_lengths = {len(row) for row in contingency_matrix}
        if len(row_lengths) != 1:
            return 0.0, 0, 1.0
        num_rows = len(contingency_matrix)
        num_cols = next(iter(row_lengths), 0)

        if num_rows <= 1 or num_cols <= 1:
            return 0.0, 0, 1.0

        sanitized: List[List[float]] = []
        for r in range(num_rows):
            s_row: List[float] = []
            for c in range(num_cols):
                val = contingency_matrix[r][c]
                if val is None or isinstance(val, bool):
                    return 0.0, 0, 1.0
                try:
                    f_val = float(val)
                except (ValueError, TypeError):
                    return 0.0, 0, 1.0
                if not math.isfinite(f_val) or f_val < 0.0:
                    return 0.0, 0, 1.0
                s_row.append(f_val)
            sanitized.append(s_row)

        row_totals = [sum(row) for row in sanitized]
        col_totals = [sum(sanitized[r][c] for r in range(num_rows)) for c in range(num_cols)]
        grand_total = sum(row_totals)

        if not math.isfinite(grand_total) or grand_total <= 0:
            return 0.0, 0, 1.0

        chi2_stat = 0.0
        for r in range(num_rows):
            for c in range(num_cols):
                observed = sanitized[r][c]
                if row_totals[r] >= col_totals[c]:
                    expected = (row_totals[r] / grand_total) * col_totals[c]
                else:
                    expected = row_totals[r] * (col_totals[c] / grand_total)
                if expected > 0 and math.isfinite(expected):
                    diff = observed - expected
                    if diff != 0.0:
                        chi2_stat += (diff / expected) * diff

        if not math.isfinite(chi2_stat):
            return 0.0, 0, 1.0

        dof = (num_rows - 1) * (num_cols - 1)

        # Compute exact upper-tail p-value Q(dof / 2, chi2_stat / 2) via regularized incomplete gamma
        if chi2_stat <= 0.0 or dof <= 0:
            p_val = 1.0
        else:
            a = dof / 2.0
            x = chi2_stat / 2.0
            log_prefactor = -x + a * math.log(x) - math.lgamma(a)
            if x < a + 1.0:
                ap = a
                summ = 1.0 / a
                delta = summ
                for _ in range(1000):
                    ap += 1.0
                    delta *= x / ap
                    summ += delta
                    if abs(delta) <= abs(summ) * 1e-15:
                        break
                p_lower = summ * math.exp(log_prefactor)
                q_val = 1.0 - p_lower
            else:
                tiny = 1e-300
                b = x + 1.0 - a
                c = 1.0 / tiny
                d = 1.0 / b if abs(b) > tiny else 1.0 / tiny
                h = d
                for i in range(1, 1000):
                    an = -i * (i - a)
                    b += 2.0
                    d = an * d + b
                    if abs(d) < tiny:
                        d = tiny
                    c = b + an / c
                    if abs(c) < tiny:
                        c = tiny
                    d = 1.0 / d
                    delta = d * c
                    h *= delta
                    if abs(delta - 1.0) <= 1e-15:
                        break
                q_val = h * math.exp(log_prefactor)
            q_clamped = max(0.0, min(1.0, q_val))
            p_val = (round(q_clamped, 6) + 0.0) if (q_clamped == 0.0 or q_clamped >= 1e-6) else float(f"{q_clamped:.3e}")

        return (round(chi2_stat, 3) + 0.0), dof, p_val


def main():
    """CLI test harness for cross aggregator."""
    data_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "compiled_complaints.json")
    with open(data_path, "r", encoding="utf-8-sig") as f:
        records = json.load(f, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"Invalid JSON constant: {c}")))

    aggregator = CrossAggregator()
    results = aggregator.analyze(records)

    print("=" * 70)
    print("CROSS-PLATFORM COMPARATIVE ANALYTICS")
    print("=" * 70)
    for plat, d in results["platforms"].items():
        print(f"Platform: {plat:<12} | Cases: {d['total_cases']:<2} | Mean DSI: {d['mean_dsi']:<4.1f} | Slang/1k: {d['slang_density_per_1k']}")
        print(f"  Sentiments: Pos={d['sentiment_pct']['POSITIVE']}%, Neu={d['sentiment_pct']['NEUTRAL']}%, Neg={d['sentiment_pct']['NEGATIVE']}%, StrNeg={d['sentiment_pct']['STRONGLY_NEGATIVE']}%")
    print("-" * 70)
    print(f"Platform x Sentiment Chi2: {results['contingency']['platform_sentiment']['chi2_statistic']} (DoF: {results['contingency']['platform_sentiment']['degrees_of_freedom']}, p: {results['contingency']['platform_sentiment']['p_value']})")
    print("=" * 70)


if __name__ == "__main__":
    main()
