"""tracker/report_generator.py - Markdown Briefing and Statistical Report Formatter.

Encapsulates:
- Executive markdown summary briefings for EV subsidy depletion monitoring.
- Vehicle model pricing and regional subsidy matrix tables.
- Defect incident briefings and community trend summaries.
- Comprehensive statistical reporting and metric aggregation formatting.
"""

from __future__ import annotations

from collections.abc import Mapping
import dataclasses
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
import math
import re
from typing import Any, Dict, List, Optional, Union
import unicodedata

from tracker.subsidy_models import AlertSeverity, PopularModelEntry, RegionRecord, SubsidyPayload

_RE_PLAIN_INT = re.compile(r"^[+-]?\d+$")
_DEC_QUANT_1 = Decimal("0.1")
_DEC_MAN = Decimal(10_000)
_DEC_EOK = Decimal(100_000_000)


def _safe_int_val(val: Any, default: int = 0) -> int:
    """Safely convert value to int, catching None, bool, NaN, Inf, ValueError, TypeError, OverflowError."""
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, int):
        return int(val)
    if isinstance(val, Decimal):
        if not val.is_finite():
            return default
        if val.adjusted() > 4096:
            return default
        try:
            return int(val)
        except (ValueError, TypeError, OverflowError):
            return default
    if isinstance(val, str):
        val = val.strip().replace(",", "")
        if not val:
            return default
        if _RE_PLAIN_INT.match(val):
            try:
                return int(val)
            except (ValueError, OverflowError):
                return default
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return default
        return int(f)
    except (ValueError, TypeError, OverflowError):
        return default


def _safe_float_val(val: Any, default: float = 0.0) -> float:
    """Safely convert value to float, catching None, bool, NaN, Inf, ValueError, TypeError, OverflowError."""
    if default is None or isinstance(default, bool):
        safe_default = 0.0
    elif isinstance(default, (int, float)):
        f_def = float(default)
        safe_default = 0.0 if (math.isnan(f_def) or math.isinf(f_def) or f_def == 0.0) else f_def
    else:
        safe_default = 0.0

    if val is None or isinstance(val, bool):
        return safe_default
    if isinstance(val, str):
        val = val.strip().replace(",", "")
        if not val:
            return safe_default
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return safe_default
        return 0.0 if f == 0.0 else f
    except (ValueError, TypeError, OverflowError):
        return safe_default


def _get_field(item: Any, key: str, default: Any = None) -> Any:
    """Safely extract field supporting dict/Mapping access and domain model attribute access."""
    if item is None or isinstance(item, (str, bytes, bytearray, int, float, bool, list, set, frozenset)):
        return default
    if isinstance(item, tuple) and not hasattr(item, "_fields"):
        return default
    if isinstance(item, Mapping):
        val = item.get(key, default)
    elif hasattr(item, key):
        val = getattr(item, key, default)
    elif hasattr(item, "__getitem__"):
        try:
            val = item[key]
        except (KeyError, TypeError, IndexError):
            val = default
    else:
        val = default
    return default if val is None else val


def _is_empty_item(item: Any) -> bool:
    """Check emptiness without triggering expensive dataclass __len__/asdict conversions."""
    if item is None:
        return True
    if isinstance(item, (Mapping, list, tuple, set, frozenset, str, bytes, bytearray)):
        return len(item) == 0
    return False


def _first_non_blank_raw(item: Any, *keys: str) -> Any:
    """Return the first field value across candidate keys that is neither None nor blank string."""
    for key in keys:
        val = _get_field(item, key, None)
        if val is None:
            continue
        if isinstance(val, str) and not val.strip():
            continue
        return val
    return None


def _metric_val(metric: Any, key: str, default: Any = 0) -> Any:
    """Safely extract metric attribute or dict key, supporting dict and dataclass instances."""
    val = _get_field(metric, key, default)
    return default if val is None else val


def _norm_text(val: Any) -> str:
    """Unwrap Enum values and normalize non-ASCII text (e.g. Hangul NFD/NFC) to NFC."""
    unwrapped = getattr(val, "value", val)
    if unwrapped is None:
        return ""
    text = unwrapped if isinstance(unwrapped, str) else str(unwrapped)
    return text if text.isascii() else unicodedata.normalize("NFC", text)


def _first_non_blank(item: Any, *keys: str) -> str:
    """Return the first non-None, non-whitespace-only normalized text value across candidate keys."""
    for key in keys:
        val = _get_field(item, key)
        if val is None:
            continue
        text = _norm_text(val)
        if text.strip():
            return text
    return ""


_REGION_NAMES: Dict[str, str] = {
    "KR-11": "서울특별시",
    "KR-26": "부산광역시",
    "KR-27": "대구광역시",
    "KR-28": "인천광역시",
    "KR-29": "광주광역시",
    "KR-30": "대전광역시",
    "KR-31": "울산광역시",
    "KR-36": "세종특별자치시",
    "KR-50": "세종특별자치시",
    "KR-41": "경기도",
    "KR-42": "강원특별자치도",
    "KR-43": "충청북도",
    "KR-44": "충청남도",
    "KR-45": "전북특별자치도",
    "KR-46": "전라남도",
    "KR-47": "경상북도",
    "KR-48": "경상남도",
    "KR-49": "제주특별자치도",
}


_SEVERITY_TIER_MAP: Dict[str, float] = {
    "CRITICAL": 10.0,
    "WARNING": 7.0,
    "HIGH": 7.0,
    "CAUTION": 4.0,
    "MEDIUM": 4.0,
    "INFO": 1.0,
    "LOW": 1.0,
}


def _safe_sev(record: Any) -> float:
    """Safely extract and map defect severity score, mapping string tiers to numeric DSI values."""
    raw = _get_field(record, "severity_index")
    raw = getattr(raw, "value", raw)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raw = _get_field(record, "severity")
        raw = getattr(raw, "value", raw)
    if raw is None:
        return 0.0
    if isinstance(raw, str):
        cleaned = raw.strip().upper()
        if cleaned in _SEVERITY_TIER_MAP:
            return _SEVERITY_TIER_MAP[cleaned]
    return _safe_float_val(raw, 0.0)


def _format_scaled_unit(scaled_val: Union[float, Decimal], unit_suffix: str) -> str:
    """Format a scaled KRW value (in 만 or 억) without -0.0 or floating-point .0 drift."""
    if isinstance(scaled_val, Decimal):
        if not scaled_val.is_finite():
            return f"0{unit_suffix}"
        try:
            needed_prec = max(28, abs(scaled_val.adjusted()) + 10)
            if needed_prec > 10000:
                return f"0{unit_suffix}"
            with localcontext() as ctx:
                ctx.prec = needed_prec
                rounded = scaled_val.quantize(_DEC_QUANT_1, rounding=ROUND_HALF_EVEN)
                if rounded == 0:
                    rounded = Decimal("0")
                if rounded % 1 != 0:
                    return f"{rounded:,.1f}{unit_suffix}"
                return f"{rounded:,.0f}{unit_suffix}"
        except (InvalidOperation, ValueError, OverflowError):
            return f"0{unit_suffix}"
    if math.isnan(scaled_val) or math.isinf(scaled_val):
        return f"0{unit_suffix}"
    try:
        rounded = round(scaled_val, 1)
    except (ValueError, TypeError, OverflowError):
        return f"0{unit_suffix}"
    if math.isnan(rounded) or math.isinf(rounded):
        return f"0{unit_suffix}"
    if rounded == 0.0:
        rounded = 0.0
    if rounded % 1 != 0:
        return f"{rounded:,.1f}{unit_suffix}"
    return f"{int(rounded):,}{unit_suffix}"


def format_currency_krw(amount: Any, unit: str = "auto") -> str:
    """Format Korean Won (KRW) currency cleanly into '만 원' or '억 원' representations.

    Args:
        amount: Integer/float in KRW, or float in billion KRW (if unit='billion'/'억 원').
        unit: 'auto', '만 원' ('man'), '억 원' ('billion'/'eok').

    Returns:
        Formatted string, e.g. '1,150만 원', '1,893.4억 원', '0원'.
    """
    if amount is None or isinstance(amount, bool):
        return "0원"
    if isinstance(amount, str):
        amount = amount.strip().replace(",", "")
        if not amount:
            return "0원"
    try:
        if isinstance(amount, Decimal):
            d = amount
        elif isinstance(amount, (int, str)):
            d = Decimal(str(amount))
        else:
            f = float(amount)
            if math.isnan(f) or math.isinf(f):
                return "0원"
            d = Decimal(str(f))
        if not d.is_finite():
            return "0원"
        if d == 0:
            d = Decimal(0)
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        return "0원"

    unit_lower = str(unit).strip().lower()
    if unit_lower in ("billion", "억 원", "억원", "eok"):
        return _format_scaled_unit(d, "억 원")

    needed_prec = max(28, abs(d.adjusted()) + 16)
    if needed_prec > 10000:
        return "0원"

    with localcontext() as ctx:
        ctx.prec = needed_prec
        if unit_lower in ("man", "만 원", "만원"):
            return _format_scaled_unit(d / _DEC_MAN, "만 원")

        # auto mode
        if abs(d) >= _DEC_EOK:  # >= 1억 원
            return _format_scaled_unit(d / _DEC_EOK, "억 원")
        elif abs(d) >= _DEC_MAN:  # >= 1만 원
            return _format_scaled_unit(d / _DEC_MAN, "만 원")
        else:
            return f"{int(d):,}원"


def format_percentage(val: Any, decimals: int = 1) -> str:
    """Safely format percentage value with specified decimal precision."""
    f = _safe_float_val(val, 0.0)
    dec = min(15, max(0, _safe_int_val(decimals, 1)))
    try:
        rounded = round(f, dec)
    except (ValueError, TypeError, OverflowError):
        rounded = 0.0
    if math.isnan(rounded) or math.isinf(rounded):
        rounded = 0.0
    if rounded == 0.0:
        rounded = 0.0
    if dec <= 0:
        return f"{int(rounded):,}%"
    fmt = f"{{:,.{dec}f}}%"
    return fmt.format(rounded)


class ReportGenerator:
    """Encapsulates executive markdown briefing and statistical reporting formatting."""

    _safe_sev = staticmethod(_safe_sev)
    format_currency_krw = staticmethod(format_currency_krw)
    format_percentage = staticmethod(format_percentage)

    def __init__(self) -> None:
        pass

    def generate_subsidy_briefing(
        self,
        payload: Optional[Union[SubsidyPayload, Dict[str, Any], Any]],
        fallback_used: bool = False,
        include_models: bool = False,
    ) -> str:
        """Generate formatted executive markdown summary briefing for subsidy depletion.

        Maintains exact statutory formatting expected by downstream systems and CLI.
        """
        summary = _get_field(payload, "nationwide_summary", None) or _get_field(payload, "summary", None) or payload or {}
        metadata = _get_field(payload, "metadata", None)
        gen_time = str(
            _get_field(metadata, "generated_at", None)
            or _get_field(metadata, "updated_at", None)
            or _get_field(payload, "generated_at", None)
            or _get_field(payload, "updated_at", None)
            or datetime.now(timezone.utc).isoformat()
        ).replace("\n", " ").replace("\r", " ")

        def _get_passenger_remaining(region: Any) -> int:
            cats = _get_field(region, "categories", None)
            if isinstance(cats, Mapping):
                p_cat = cats.get("passenger")
                if p_cat is None:
                    for k, v in cats.items():
                        if _norm_text(k).strip().lower() == "passenger":
                            p_cat = v
                            break
                if p_cat is not None:
                    rem_val = _first_non_blank_raw(p_cat, "remaining_units", "remaining")
                    return max(0, _safe_int_val(rem_val if rem_val is not None else 0))
            elif isinstance(cats, (list, tuple)):
                for c in cats:
                    c_name = _norm_text(_get_field(c, "category", "") or _get_field(c, "name", "")).strip().lower()
                    if c_name == "passenger":
                        rem_val = _first_non_blank_raw(c, "remaining_units", "remaining")
                        return max(0, _safe_int_val(rem_val if rem_val is not None else 0))
            return 0

        regions_list = _get_field(payload, "regions", []) or []
        if not isinstance(regions_list, (list, tuple)):
            regions_list = []

        critical_regions = []
        warning_regions = []
        for r in regions_list:
            if _is_empty_item(r):
                continue
            name = (_first_non_blank(r, "name_ko", "name", "region_id", "id") or "지자체").replace("\n", " ").replace("\r", " ")
            raw_rate = _first_non_blank_raw(r, "overall_depletion_rate", "depletion_rate")
            rate_val = max(0.0, _safe_float_val(raw_rate, 0.0))
            rem_units = _get_passenger_remaining(r)
            st_raw = _get_field(r, "overall_status", None)
            if st_raw is None or (isinstance(st_raw, str) and not st_raw.strip()):
                st_raw = _get_field(r, "status", "")
            status_val = getattr(st_raw, "value", st_raw)
            status_raw = str(status_val or "").split(".")[-1].strip().upper()
            if not status_raw:
                status_raw = AlertSeverity.from_rate(rate_val).value

            label = f"{name} ({rate_val}%, 잔여: {rem_units:,}대)"
            if status_raw in ("CRITICAL", "DEPLETED") or rate_val >= 95.0:
                critical_regions.append(label)
            elif status_raw == "WARNING" or (80.0 <= rate_val < 95.0):
                warning_regions.append(label)

        category_totals = _get_field(summary, "category_totals", {}) or {}
        if not isinstance(category_totals, Mapping):
            category_totals = {}
        p_info = category_totals.get("passenger", {})
        c_info = category_totals.get("commercial", {})
        b_info = category_totals.get("bus", {})

        tot_ann = max(0, _safe_int_val(_get_field(summary, "total_announced_units", 0)))
        tot_app = max(0, _safe_int_val(_get_field(summary, "total_applied_units", 0)))

        disb_b = max(0.0, _safe_float_val(_get_field(summary, "disbursed_budget_billion_krw", 0.0)))
        tot_b = max(0.0, _safe_float_val(_get_field(summary, "total_budget_billion_krw", 0.0)))
        if disb_b == 0.0:
            disb_krw = _get_field(summary, "disbursed_budget_krw", 0)
            if disb_krw and not isinstance(disb_krw, bool):
                disb_b = max(0.0, _safe_float_val(disb_krw) / 1_000_000_000)
        if tot_b == 0.0:
            tot_krw = _get_field(summary, "total_budget_krw", 0)
            if tot_krw and not isinstance(tot_krw, bool):
                tot_b = max(0.0, _safe_float_val(tot_krw) / 1_000_000_000)

        disb_str = _format_scaled_unit(disb_b, "")
        tot_str = _format_scaled_unit(tot_b, "")
        raw_dep_rate = _get_field(summary, "nationwide_depletion_rate", None)
        if raw_dep_rate is None:
            raw_dep_rate = _get_field(summary, "depletion_rate", None)
        if raw_dep_rate is None:
            raw_dep_rate = _get_field(summary, "rate", 0.0)
        dep_rate = max(0.0, _safe_float_val(raw_dep_rate, 0.0))

        def _clean_status(val: Any) -> str:
            text = _norm_text(val)
            if not text.strip():
                text = "N/A"
            return text.replace("\n", " ").replace("\r", " ")

        p_ann = max(0, _safe_int_val(_metric_val(p_info, "announced_units", 0)))
        p_app = max(0, _safe_int_val(_metric_val(p_info, "applied_units", 0)))
        p_rate = max(0.0, _safe_float_val(_metric_val(p_info, "depletion_rate", 0.0)))
        p_rem = max(0, _safe_int_val(_metric_val(p_info, "remaining_units", 0)))
        p_st = _clean_status(_metric_val(p_info, "status", "N/A"))

        c_ann = max(0, _safe_int_val(_metric_val(c_info, "announced_units", 0)))
        c_app = max(0, _safe_int_val(_metric_val(c_info, "applied_units", 0)))
        c_rate = max(0.0, _safe_float_val(_metric_val(c_info, "depletion_rate", 0.0)))
        c_rem = max(0, _safe_int_val(_metric_val(c_info, "remaining_units", 0)))
        c_st = _clean_status(_metric_val(c_info, "status", "N/A"))

        b_ann = max(0, _safe_int_val(_metric_val(b_info, "announced_units", 0)))
        b_app = max(0, _safe_int_val(_metric_val(b_info, "applied_units", 0)))
        b_rate = max(0.0, _safe_float_val(_metric_val(b_info, "depletion_rate", 0.0)))
        b_rem = max(0, _safe_int_val(_metric_val(b_info, "remaining_units", 0)))
        b_st = _clean_status(_metric_val(b_info, "status", "N/A"))

        status_text = "FALLBACK_BASELINE (Resilient)" if fallback_used else "SUCCESS (Live Sync)"

        lines = [
            "# [대한민국 2026 전국 지자체 전기차 보조금 실시간 소진율 모니터링] (전국 전기차 보조금 소진 현황 일일 종합 브리핑)",
            f"- **기록 시각(UTC)**: {gen_time}",
            f"- **파이프라인 상태**: {status_text}",
            f"- **전국 평균 소진율**: {dep_rate}% (총 공고: {tot_ann:,}대 / 접수: {tot_app:,}대)",
            f"- **집행 예산**: {disb_str}억 원 / 총 예산 {tot_str}억 원",
            "",
            "## 🚨 긴급 마감 임박 지자체 (CRITICAL / DEPLETED >= 95%)",
            (
                "\n".join([f"  - 🔴 {cr}" for cr in critical_regions])
                if critical_regions
                else "  - 현재 접수 마감된 긴급 지자체 없음."
            ),
            "",
            "## ⚠️ 주의·경고 지자체 (WARNING 80% ~ 94.9%)",
            (
                "\n".join([f"  - 🟠 {wr}" for wr in warning_regions])
                if warning_regions
                else "  - 경고 지역 없음."
            ),
            "",
            "## 📊 차종별 소진 현황",
            f"- **승용**: 공고 {p_ann:,}대 | 접수 {p_app:,}대 ({p_rate}%) | 잔여 {p_rem:,}대 [{p_st}]",
            f"- **화물**: 공고 {c_ann:,}대 | 접수 {c_app:,}대 ({c_rate}%) | 잔여 {c_rem:,}대 [{c_st}]",
            f"- **승합(버스)**: 공고 {b_ann:,}대 | 접수 {b_app:,}대 ({b_rate}%) | 잔여 {b_rem:,}대 [{b_st}]",
            "",
            "## 💡 예비 차주 권고 사항",
            "- 대구, 울산, 경북, 제주는 보조금 마감 직전(소진율 96%~99%)입니다. 실계약자는 대기 순번 및 제조사 즉시 출고 재고를 확인하십시오.",
            "- 전남(신안 1,150만 원), 경북(울릉 1,100만 원), 충남(태안 900만 원) 등 군 단위 지역은 고액 보조금이 지급되나 거주기간 요건(30~90일)을 확인해야 합니다.",
        ]

        if include_models:
            lines.extend([
                "",
                self.generate_vehicle_subsidy_briefing(payload),
            ])

        return "\n".join(lines)

    def generate_vehicle_subsidy_briefing(
        self,
        payload_or_models: Optional[Union[SubsidyPayload, List[Any], Any]],
        target_region: str = "KR-11",
    ) -> str:
        """Generate formatted markdown table of popular EV models with national & regional subsidies."""
        if payload_or_models is None:
            models = []
        elif isinstance(payload_or_models, (list, tuple)):
            models = payload_or_models
        else:
            models = _get_field(payload_or_models, "popular_models_matrix", None)
            if models is None:
                models = _get_field(payload_or_models, "vehicles", None)
            if models is None:
                models = _get_field(payload_or_models, "popular_models", None)
            if models is None:
                models = _get_field(payload_or_models, "models", [])
        if not isinstance(models, (list, tuple)):
            models = []

        safe_target = _norm_text(target_region).strip() if target_region is not None else "KR-11"
        if not safe_target:
            safe_target = "KR-11"
        reg_name = _norm_text(_REGION_NAMES.get(safe_target.upper(), _REGION_NAMES.get(safe_target, safe_target)))
        reg_name = reg_name.replace("\n", " ").replace("\r", " ")

        lines = [
            f"## 🚗 주요 인기 전기차 국비·지방비 보조금 및 실구매가 매트릭스 (기준: {reg_name})",
        ]

        if not models:
            lines.append("  - 등록된 주요 인기 차종 정보가 없습니다.")
            return "\n".join(lines)

        lines.extend([
            "| 제조사 | 모델명 | 기본가격 | 국비 보조금 | 지방비 보조금 | 총 보조금 | 실구매가 (체감가) |",
            "|---|---|---|---|---|---|---|",
        ])

        for m in models:
            if _is_empty_item(m):
                continue
            maker = (_first_non_blank(m, "manufacturer", "brand", "maker") or "미지정").replace("|", "/").replace("\n", " ").replace("\r", " ")
            name = (_first_non_blank(m, "name_ko", "name", "model_name") or "미지정 차종").replace("|", "/").replace("\n", " ").replace("\r", " ")
            raw_bp = _first_non_blank_raw(m, "base_price_krw", "price_krw", "base_price", "price")
            base_price = max(0, _safe_int_val(raw_bp, 0))
            raw_nat = _first_non_blank_raw(m, "national_subsidy_krw", "national_subsidy")
            nat_sub = max(0, _safe_int_val(raw_nat, 0))

            local_sub = 0
            if hasattr(m, "get_regional_subsidy") and callable(getattr(m, "get_regional_subsidy")):
                local_sub = max(0, _safe_int_val(m.get_regional_subsidy(safe_target), 0))
            elif isinstance(m, Mapping):
                model_dict = m if isinstance(m, dict) else dict(m)
                local_sub = max(0, _safe_int_val(PopularModelEntry.from_dict(model_dict).get_regional_subsidy(safe_target), 0))

            total_sub = nat_sub + local_sub
            final_price = max(0, base_price - total_sub)

            base_str = format_currency_krw(base_price, unit="만 원")
            nat_str = format_currency_krw(nat_sub, unit="만 원")
            loc_str = format_currency_krw(local_sub, unit="만 원")
            tot_str = format_currency_krw(total_sub, unit="만 원")
            fin_str = format_currency_krw(final_price, unit="만 원")

            lines.append(f"| {maker} | {name} | {base_str} | {nat_str} | {loc_str} | {tot_str} | **{fin_str}** |")

        return "\n".join(lines)

    def generate_defect_briefing(
        self,
        report_data: Union[Dict[str, Any], List[Any], Any],
    ) -> str:
        """Generate executive markdown summary briefing for daily EV defect reports."""
        if report_data is None:
            reports = []
            stats = {}
            gen_time = datetime.now(timezone.utc).isoformat()
        elif isinstance(report_data, (list, tuple)):
            reports = report_data
            stats = {}
            gen_time = datetime.now(timezone.utc).isoformat()
        else:
            reports = _get_field(report_data, "reports", []) or []
            if not isinstance(reports, (list, tuple)):
                reports = []
            stats = _get_field(report_data, "statistics", {}) or {}
            if isinstance(stats, (int, float, str, bool, list)):
                stats = {}
            gen_time = _get_field(report_data, "generated_at", None) or datetime.now(timezone.utc).isoformat()

        reports = [r for r in (reports or []) if r is not None]
        total_reports = len(reports)
        sev_pairs = [(r, _safe_sev(r)) for r in reports]
        raw_crit = _get_field(stats, "critical_defect_count")
        parsed_crit = _safe_int_val(raw_crit, -1)
        if parsed_crit < 0:
            critical_count = sum(1 for _r, sev in sev_pairs if sev >= 7.0)
        else:
            critical_count = parsed_crit

        raw_avg_neg = _get_field(stats, "avg_negativity_score")
        parsed_avg_neg: Optional[float] = None
        if raw_avg_neg is not None and not isinstance(raw_avg_neg, bool) and not (isinstance(raw_avg_neg, str) and not raw_avg_neg.strip()):
            try:
                cleaned_avg = raw_avg_neg.strip().replace(",", "") if isinstance(raw_avg_neg, str) else raw_avg_neg
                f_avg = float(cleaned_avg)
                if math.isfinite(f_avg):
                    parsed_avg_neg = max(0.0, f_avg)
                    if parsed_avg_neg == 0.0:
                        parsed_avg_neg = 0.0
            except (ValueError, TypeError, OverflowError):
                parsed_avg_neg = None

        if parsed_avg_neg is None:
            neg_scores: List[float] = []
            for r in reports:
                ns = _first_non_blank_raw(r, "negativity_score", "sentiment_score")
                if ns is None or isinstance(ns, bool):
                    continue
                if isinstance(ns, str):
                    ns = ns.strip().replace(",", "")
                    if not ns:
                        continue
                try:
                    f_ns = float(ns)
                    if math.isfinite(f_ns):
                        neg_scores.append(max(0.0, f_ns))
                except (ValueError, TypeError, OverflowError):
                    continue
            if neg_scores:
                n_neg = len(neg_scores)
                avg_negativity = sum(neg_scores) / n_neg
                if math.isnan(avg_negativity) or math.isinf(avg_negativity):
                    avg_negativity = sum(s / n_neg for s in neg_scores)
                if math.isnan(avg_negativity) or math.isinf(avg_negativity):
                    avg_negativity = 0.0
                avg_negativity = max(0.0, avg_negativity)
                if avg_negativity == 0.0:
                    avg_negativity = 0.0
            else:
                avg_negativity = 0.0
        else:
            avg_negativity = parsed_avg_neg

        # Category aggregation
        category_counts: Dict[str, int] = {}
        for r in reports:
            raw_cat = _first_non_blank(r, "defect_category", "category")
            cat = raw_cat.replace("\n", " ").replace("\r", " ").strip() or "UNKNOWN"
            category_counts[cat] = category_counts.get(cat, 0) + 1

        top_categories = sorted(category_counts.items(), key=lambda x: (-x[1], x[0]))
        safe_gen_time = str(gen_time).replace("\n", " ").replace("\r", " ")

        lines = [
            "# [대한민국 EV 실생활 결함 및 커뮤니티 동향 일일 브리핑]",
            f"- **발행 시각(UTC)**: {safe_gen_time}",
            f"- **총 수집/분류 결함 건수**: {total_reports}건 (고위험/긴급 결함: {critical_count}건)",
            f"- **평균 부정 감성 점수**: {avg_negativity:.2f} / 1.00",
            "",
            "## 📌 주요 결함 카테고리별 비중",
        ]

        if top_categories:
            for cat, count in top_categories:
                ratio = (count / total_reports * 100) if total_reports > 0 else 0.0
                lines.append(f"- **{cat}**: {count}건 ({ratio:.1f}%)")
        else:
            lines.append("- 수집된 결함 내역이 없습니다.")

        lines.extend([
            "",
            "## 🚨 긴급 주의 결함 사례 (DSI >= 7.0)",
        ])

        critical_reports = sorted(
            [(r, sev) for r, sev in sev_pairs if sev >= 7.0],
            key=lambda pair: pair[1],
            reverse=True,
        )[:5]
        if critical_reports:
            for r, dsi in critical_reports:
                brand = _norm_text(_get_field(r, "vehicle_brand", "")).strip()
                model = _norm_text(_get_field(r, "vehicle_model", "")).strip()
                v_model = (f"{brand} {model}".strip() or "차종 미상").replace("\n", " ").replace("\r", " ")
                topic = (_first_non_blank(r, "defect_topic", "title").strip() or "상세 없음").replace("\n", " ").replace("\r", " ")
                lines.append(f"- 🔴 **[{v_model}]** {topic} (심각도 DSI: {dsi:.1f})")
        else:
            lines.append("- 현재 긴급 심각도(DSI >= 7.0) 결함 사례 없음.")

        return "\n".join(lines)

    def generate_statistical_report(
        self,
        records: Optional[List[Any]],
        summary_stats: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Encapsulate statistical reporting formatting into publication-grade Markdown."""
        if records is None:
            records = []
        elif not isinstance(records, (list, tuple)):
            if (
                hasattr(records, "__iter__")
                and not isinstance(records, (str, bytes, bytearray, Mapping))
                and not dataclasses.is_dataclass(records)
            ):
                records = list(records)
            else:
                records = []
        records = [rec for rec in records if rec is not None]
        total_records = len(records)
        stats = summary_stats or {}

        # Brand and platform distribution
        brand_counts: Dict[str, int] = {}
        platform_counts: Dict[str, int] = {}
        category_counts: Dict[str, int] = {}

        severity_scores: List[float] = []
        for rec in records:
            brand = (
                _first_non_blank(rec, "vehicle_brand", "brand", "manufacturer", "target_vehicle")
                .replace("\n", " ")
                .replace("\r", " ")
                .strip()
                or "기타/미지정"
            )
            brand_counts[brand] = brand_counts.get(brand, 0) + 1

            plat = _first_non_blank(rec, "source", "platform").replace("\n", " ").replace("\r", " ").strip() or "커뮤니티"
            platform_counts[plat] = platform_counts.get(plat, 0) + 1

            cat = _first_non_blank(rec, "defect_category", "category").replace("\n", " ").replace("\r", " ").strip() or "기타"
            category_counts[cat] = category_counts.get(cat, 0) + 1

            parsed_dsi: Optional[float] = None
            dsi = _get_field(rec, "severity_index")
            dsi = getattr(dsi, "value", dsi)
            if dsi is not None and not isinstance(dsi, bool) and not (isinstance(dsi, str) and not dsi.strip()):
                if isinstance(dsi, str):
                    dsi_upper = dsi.strip().upper()
                    if dsi_upper in _SEVERITY_TIER_MAP:
                        parsed_dsi = _SEVERITY_TIER_MAP[dsi_upper]
                if parsed_dsi is None:
                    try:
                        dsi_val = dsi.strip().replace(",", "") if isinstance(dsi, str) else dsi
                        f_dsi = float(dsi_val)
                        if not (math.isnan(f_dsi) or math.isinf(f_dsi)):
                            parsed_dsi = f_dsi
                    except (ValueError, TypeError, OverflowError):
                        pass

            if parsed_dsi is None:
                sev_raw = _get_field(rec, "severity")
                sev_raw = getattr(sev_raw, "value", sev_raw)
                if sev_raw is not None and not isinstance(sev_raw, bool) and not (isinstance(sev_raw, str) and not sev_raw.strip()):
                    sev_str = str(sev_raw).strip().upper()
                    if sev_str in _SEVERITY_TIER_MAP:
                        parsed_dsi = _SEVERITY_TIER_MAP[sev_str]
                    else:
                        try:
                            f_sev = float(str(sev_raw).strip().replace(",", "") if isinstance(sev_raw, str) else sev_raw)
                            if not (math.isnan(f_sev) or math.isinf(f_sev)):
                                parsed_dsi = f_sev
                        except (ValueError, TypeError, OverflowError):
                            pass

            if parsed_dsi is not None:
                severity_scores.append(parsed_dsi)

        if severity_scores:
            n_scores = len(severity_scores)
            avg_dsi = sum(severity_scores) / n_scores
            if math.isnan(avg_dsi) or math.isinf(avg_dsi):
                avg_dsi = sum(s / n_scores for s in severity_scores)
            if math.isnan(avg_dsi) or math.isinf(avg_dsi):
                avg_dsi = 0.0
        else:
            stat_dsi = _first_non_blank_raw(stats, "avg_dsi", "mean_dsi")
            avg_dsi = _safe_float_val(stat_dsi, 0.0) if stat_dsi is not None else 0.0
        avg_dsi = max(0.0, avg_dsi)
        try:
            if abs(round(avg_dsi, 2)) == 0.0:
                avg_dsi = 0.0
        except (ValueError, TypeError, OverflowError):
            pass

        lines = [
            "# EV 결함 및 품질 빅데이터 통계 분석 보고서",
            "",
            f"- **분석 표본수**: 총 {total_records:,}건",
            f"- **평균 결함 심각도 지수 (DSI)**: {avg_dsi:.2f} / 10.00",
            "",
            "## 1. 플랫폼별 수집 분포",
            "| 플랫폼 | 건수 | 점유율 (%) |",
            "|---|---|---|",
        ]
        def _md_cell(val: str) -> str:
            return val.replace("|", "/").replace("\n", " ").replace("\r", " ")

        for p, count in sorted(platform_counts.items(), key=lambda x: (-x[1], x[0])):
            pct = (count / total_records * 100) if total_records > 0 else 0.0
            lines.append(f"| {_md_cell(p)} | {count:,} | {pct:.1f}% |")

        lines.extend([
            "",
            "## 2. 결함 유형(5대 축) 분포",
            "| 결함 카테고리 | 건수 | 점유율 (%) |",
            "|---|---|---|",
        ])
        for cat, count in sorted(category_counts.items(), key=lambda x: (-x[1], x[0])):
            pct = (count / total_records * 100) if total_records > 0 else 0.0
            lines.append(f"| {_md_cell(cat)} | {count:,} | {pct:.1f}% |")

        lines.extend([
            "",
            "## 3. 제조사/브랜드별 결함 비중",
            "| 브랜드 | 건수 | 점유율 (%) |",
            "|---|---|---|",
        ])
        for brand, count in sorted(brand_counts.items(), key=lambda x: (-x[1], x[0])):
            pct = (count / total_records * 100) if total_records > 0 else 0.0
            lines.append(f"| {_md_cell(brand)} | {count:,} | {pct:.1f}% |")

        return "\n".join(lines)

    def generate_combined_briefing(
        self,
        subsidy_payload: Optional[SubsidyPayload] = None,
        defect_reports: Optional[Union[Dict[str, Any], List[Dict[str, Any]]]] = None,
        fallback_used: bool = False,
        include_models: bool = False,
    ) -> str:
        """Combine subsidy status and defect report highlights into a unified executive markdown document."""
        sections: List[str] = []
        if subsidy_payload is not None:
            sections.append(self.generate_subsidy_briefing(subsidy_payload, fallback_used=fallback_used, include_models=include_models))
        if defect_reports is not None:
            sections.append(self.generate_defect_briefing(defect_reports))
        return "\n\n---\n\n".join(sections)


__all__ = ["ReportGenerator", "format_currency_krw", "format_percentage"]
