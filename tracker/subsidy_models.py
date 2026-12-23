"""Strongly typed models for EV Subsidy Depletion Tracking and Analytics.

This module provides data models matching the EV Subsidy Depletion JSON Schema
specifying regional quotas, depletion rates, 5-tier alert thresholds, and
popular vehicle price/subsidy matrices.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal, DecimalException, InvalidOperation, ROUND_HALF_EVEN, localcontext
from enum import Enum
import math
import re
from typing import Any, Dict, List, Optional, Union
import unicodedata

_RE_PLAIN_INT = re.compile(r"^[+-]?\d+$")
_RE_FIXED_DECIMAL = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+)$")
_RE_ISO_KR_CODE = re.compile(r"^kr[\s_-]?(\d{2})$", re.IGNORECASE)


def _normalize_iso_kr_code(val: str) -> str:
    """Canonicalize compact/underscore/space KR ISO codes (e.g. 'kr11', 'KR_11') to 'kr-11'."""
    m = _RE_ISO_KR_CODE.match(val)
    if m:
        return f"kr-{m.group(1)}"
    return val


def _safe_int(val: Any, default: int = 0) -> int:
    """Safely convert value to int, catching None, bool, NaN, Inf, ValueError, TypeError, and OverflowError.
    
    Also sanitizes formatted numeric strings containing thousands separators (e.g. '1,500,000').
    """
    if val is None or isinstance(val, bool):
        return default
    if type(val) is int:
        return val
    if isinstance(val, Decimal):
        if not val.is_finite() or val.adjusted() > 4300:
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
        if _RE_FIXED_DECIMAL.match(val):
            try:
                d = Decimal(val)
                if not d.is_finite() or d.adjusted() > 4300:
                    return default
                return int(d)
            except (InvalidOperation, ValueError, TypeError, OverflowError):
                return default
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return default
        return int(f)
    except (ValueError, TypeError, OverflowError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    """Safely convert value to float, catching None, bool, NaN, Inf, ValueError, TypeError, and OverflowError.
    
    Also sanitizes formatted numeric strings containing thousands separators (e.g. '1,500.50').
    """
    if default is None or isinstance(default, bool):
        safe_default = 0.0
    elif isinstance(default, (int, float)):
        f_def = float(default)
        safe_default = 0.0 if (math.isnan(f_def) or math.isinf(f_def) or f_def == 0.0) else f_def
    else:
        safe_default = 0.0

    if val is None or isinstance(val, bool):
        return safe_default
    if type(val) is float:
        if math.isnan(val) or math.isinf(val):
            return safe_default
        return 0.0 if val == 0.0 else val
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


def _to_finite_decimal(val: Any) -> Optional[Decimal]:
    """Convert numeric input to a finite Decimal, rejecting NaN, Inf, bool, and non-finite strings."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, Decimal):
        return val if val.is_finite() else None
    if type(val) is int:
        return Decimal(val)
    if type(val) is float:
        if math.isnan(val) or math.isinf(val):
            return None
        try:
            return Decimal(str(val))
        except (InvalidOperation, ValueError):
            return None
    cleaned = val.strip().replace(",", "") if isinstance(val, str) else val
    if isinstance(cleaned, str):
        if not cleaned or cleaned.lstrip("+-").lower() in ("inf", "infinity", "nan", "snan"):
            return None
        try:
            d = Decimal(cleaned)
            return d if d.is_finite() else None
        except (InvalidOperation, ValueError):
            return None
    try:
        f = float(cleaned)
        if math.isnan(f) or math.isinf(f):
            return None
        return Decimal(str(f))
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        return None


def _safe_rate_percent(numerator: Any, denominator: Any) -> float:
    """Compute rounded percentage (1 decimal) using exact integer/Decimal half-even rounding."""
    if numerator is None or denominator is None or isinstance(numerator, bool) or isinstance(denominator, bool):
        return 0.0
    clean_num = numerator.strip().replace(",", "") if isinstance(numerator, str) else numerator
    clean_den = denominator.strip().replace(",", "") if isinstance(denominator, str) else denominator
    if clean_num == "" or clean_den == "":
        return 0.0
    if type(clean_num) is int and type(clean_den) is int:
        if clean_den <= 0 or clean_num <= 0:
            return 0.0
        q_tenths, rem = divmod(clean_num * 1000, clean_den)
        if 2 * rem > clean_den or (2 * rem == clean_den and (q_tenths & 1)):
            q_tenths += 1
        try:
            res = q_tenths / 10.0
        except OverflowError:
            return 0.0
        if math.isnan(res) or math.isinf(res):
            return 0.0
        return max(0.0, res)

    d_num = _to_finite_decimal(clean_num)
    d_den = _to_finite_decimal(clean_den)
    if d_num is None or d_den is None or d_den <= 0 or d_num <= 0:
        return 0.0
    needed_prec = max(34, min(2000, len(d_num.as_tuple().digits) + len(d_den.as_tuple().digits) + 16))
    try:
        with localcontext() as ctx:
            ctx.prec = needed_prec
            raw_dec = (d_num / d_den) * Decimal(100)
            if not raw_dec.is_finite():
                return 0.0
            needs_float_round = raw_dec.adjusted() >= needed_prec - 4
            if not needs_float_round:
                raw_dec = raw_dec.quantize(Decimal("0.1"), rounding=ROUND_HALF_EVEN)
        raw = float(raw_dec)
    except (DecimalException, ZeroDivisionError, OverflowError, ValueError, TypeError):
        return 0.0
    if math.isnan(raw) or math.isinf(raw):
        return 0.0
    return max(0.0, round(raw, 1) if needs_float_round else raw)


def _krw_to_billion_rounded(krw_amount: Any) -> float:
    """Convert a KRW amount to billion KRW rounded to 1 decimal using exact ROUND_HALF_EVEN."""
    if krw_amount is None or isinstance(krw_amount, bool):
        return 0.0
    if type(krw_amount) is int:
        if krw_amount <= 0:
            return 0.0
        q_tenths, rem = divmod(krw_amount, 100_000_000)
        if 2 * rem > 100_000_000 or (2 * rem == 100_000_000 and (q_tenths & 1)):
            q_tenths += 1
        try:
            res = q_tenths / 10.0
        except OverflowError:
            return 0.0
        return 0.0 if (math.isnan(res) or math.isinf(res) or res <= 0.0) else res

    d_val = _to_finite_decimal(krw_amount)
    if d_val is None or d_val <= 0:
        return 0.0
    needed_prec = max(50, min(2000, len(d_val.as_tuple().digits) + 16))
    try:
        with localcontext() as ctx:
            ctx.prec = needed_prec
            billions = d_val / Decimal(1_000_000_000)
            if not billions.is_finite():
                return 0.0
            needs_float_round = billions.adjusted() >= needed_prec - 2
            if not needs_float_round:
                billions = billions.quantize(Decimal("0.1"), rounding=ROUND_HALF_EVEN)
        res = float(billions)
        if math.isnan(res) or math.isinf(res) or res <= 0.0:
            return 0.0
        return round(res, 1) if needs_float_round else res
    except (DecimalException, OverflowError, ValueError, TypeError):
        return 0.0


def _first_not_none(data: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Return the value of the first key in `keys` present in `data` whose value is not None."""
    for k in keys:
        val = data.get(k)
        if val is not None:
            return val
    return default


def _first_non_blank(data: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Return the first value in `keys` that is neither None nor a whitespace-only string."""
    for k in keys:
        val = data.get(k)
        if val is None:
            continue
        if isinstance(val, str) and not val.strip():
            continue
        return val
    return default


def _first_finite_numeric(data: Dict[str, Any], *keys: str) -> Any:
    """Return the first value in `keys` that represents a finite number (rejecting bool, NaN, Inf, and non-numeric strings)."""
    for k in keys:
        val = data.get(k)
        if val is None or isinstance(val, bool):
            continue
        if isinstance(val, str) and not val.strip():
            continue
        if _to_finite_decimal(val) is not None:
            return val
    return None


def _mapping_getitem(obj: Any, key: Any) -> Any:
    """Safely retrieve key value for Mapping protocol without exposing private methods."""
    if isinstance(key, str) and not key.startswith("_"):
        # 1. Direct attribute access (non-callable)
        if hasattr(obj, key):
            val = getattr(obj, key)
            if not callable(val):
                return val
        # 2. Known model-specific aliases
        aliases = getattr(obj, "_ALIASES", None)
        if aliases and key in aliases:
            target = aliases[key]
            if hasattr(obj, target):
                val = getattr(obj, target)
                if not callable(val):
                    return val
        # 3. Delegation for SubsidyPayload -> metadata fields
        if hasattr(obj, "metadata") and obj.metadata is not None:
            meta = obj.metadata
            if hasattr(meta, key) and not key.startswith("_"):
                val = getattr(meta, key)
                if not callable(val):
                    return val
            elif hasattr(meta, "__getitem__"):
                try:
                    return meta[key]
                except (KeyError, TypeError):
                    pass
    if type(obj).__module__ != __name__:
        d = obj.to_dict()
        if key in d:
            return d[key]
    raise KeyError(key)


def _mapping_contains(obj: Any, key: Any) -> bool:
    """Check key containment for Mapping protocol without exposing private methods."""
    if isinstance(key, str) and not key.startswith("_"):
        if hasattr(obj, key):
            val = getattr(obj, key)
            if not callable(val):
                return True
        aliases = getattr(obj, "_ALIASES", None)
        if aliases and key in aliases:
            target = aliases[key]
            if hasattr(obj, target):
                val = getattr(obj, target)
                if not callable(val):
                    return True
        if hasattr(obj, "metadata") and obj.metadata is not None:
            meta = obj.metadata
            if hasattr(meta, key) and not key.startswith("_") and not callable(getattr(meta, key)):
                return True
            if hasattr(meta, "__contains__") and key in meta:
                return True
    if type(obj).__module__ != __name__:
        return key in obj.to_dict()
    return False


class AlertSeverity(str, Enum):
    """5-tier alert severity levels for EV subsidy depletion."""

    HEALTHY = "HEALTHY"
    CAUTION = "CAUTION"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    DEPLETED = "DEPLETED"

    def __str__(self) -> str:
        return self.value

    def __format__(self, format_spec: str) -> str:
        return format(self.value, format_spec)

    @classmethod
    def from_rate(cls, rate: Any) -> AlertSeverity:
        """Determine alert severity tier based on depletion percentage."""
        r = _safe_float(rate, default=0.0)
        if r >= 100.0:
            return cls.DEPLETED
        elif r >= 95.0:
            return cls.CRITICAL
        elif r >= 80.0:
            return cls.WARNING
        elif r >= 60.0:
            return cls.CAUTION
        else:
            return cls.HEALTHY


@dataclass
class AlertThresholdConfig:
    """Configuration for an alert threshold tier."""

    min_percent: float
    max_percent: float
    label_ko: str
    severity: str
    color_hex: str
    badge_class: str
    recommended_action: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def __getitem__(self, key: Any) -> Any:
        return _mapping_getitem(self, key)

    def __contains__(self, key: Any) -> bool:
        return _mapping_contains(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def __iter__(self):
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())

    @classmethod
    def from_dict(cls, data: Any) -> AlertThresholdConfig:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            data = {}
        return cls(
            min_percent=_safe_float(data.get("min_percent", 0.0)),
            max_percent=_safe_float(data.get("max_percent", 0.0)),
            label_ko=str(data.get("label_ko") or ""),
            severity=str(data.get("severity") or ""),
            color_hex=str(data.get("color_hex") or ""),
            badge_class=str(data.get("badge_class") or ""),
            recommended_action=str(data.get("recommended_action") or ""),
        )


@dataclass
class CategoryMetrics:
    """Metrics for a specific vehicle category (passenger, commercial, bus)."""

    announced_units: int
    applied_units: int
    delivered_units: int
    remaining_units: int
    depletion_rate: float
    delivery_rate: float
    status: str
    max_local_subsidy_krw: int
    max_total_subsidy_krw: int
    total_budget_krw: int = 0
    remaining_budget_krw: int = 0

    _ALIASES = {
        "announced": "announced_units",
        "applied": "applied_units",
        "delivered": "delivered_units",
        "remaining": "remaining_units",
        "rate": "depletion_rate",
        "local_subsidy": "max_local_subsidy_krw",
        "max_local_subsidy": "max_local_subsidy_krw",
        "total_subsidy": "max_total_subsidy_krw",
        "max_total_subsidy": "max_total_subsidy_krw",
        "total_budget": "total_budget_krw",
        "remaining_budget": "remaining_budget_krw",
    }

    def __getitem__(self, key: Any) -> Any:
        return _mapping_getitem(self, key)

    def __contains__(self, key: Any) -> bool:
        return _mapping_contains(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def __iter__(self):
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> CategoryMetrics:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            data = {}
        ann = max(0, _safe_int(_first_not_none(data, "announced_units", "announced", default=0)))
        app = max(0, _safe_int(_first_not_none(data, "applied_units", "applied", default=0)))
        deliv = max(0, _safe_int(_first_not_none(data, "delivered_units", "delivered", default=0)))

        rem_raw = _first_finite_numeric(data, "remaining_units", "remaining")
        if rem_raw is None:
            rem = max(0, ann - app)
        else:
            rem = max(0, _safe_int(rem_raw, 0))

        rate_raw = _first_finite_numeric(data, "depletion_rate", "rate")
        if rate_raw is not None:
            dep_rate = max(0.0, _safe_float(rate_raw, 0.0))
        elif ann > 0 and app > 0:
            dep_rate = _safe_rate_percent(app, ann)
        else:
            dep_rate = 0.0

        deliv_rate_raw = _first_finite_numeric(data, "delivery_rate")
        if deliv_rate_raw is not None:
            deliv_rate = max(0.0, _safe_float(deliv_rate_raw, 0.0))
        elif ann > 0 and deliv > 0:
            deliv_rate = _safe_rate_percent(deliv, ann)
        else:
            deliv_rate = 0.0

        status_raw = data.get("status")
        if status_raw is not None and str(status_raw).strip():
            status = getattr(status_raw, "value", str(status_raw))
        else:
            status = AlertSeverity.from_rate(dep_rate).value

        return cls(
            announced_units=ann,
            applied_units=app,
            delivered_units=deliv,
            remaining_units=rem,
            depletion_rate=dep_rate,
            delivery_rate=deliv_rate,
            status=status,
            max_local_subsidy_krw=max(0, _safe_int(_first_not_none(data, "max_local_subsidy_krw", "local_subsidy_krw", "max_local_subsidy", "local_subsidy", default=0))),
            max_total_subsidy_krw=max(0, _safe_int(_first_not_none(data, "max_total_subsidy_krw", "total_subsidy_krw", "max_total_subsidy", "total_subsidy", default=0))),
            total_budget_krw=max(0, _safe_int(_first_not_none(data, "total_budget_krw", "total_budget", default=0))),
            remaining_budget_krw=max(0, _safe_int(_first_not_none(data, "remaining_budget_krw", "remaining_budget", default=0))),
        )


@dataclass
class MunicipalityMetrics:
    """Metrics for lower-tier administrative units (cities/counties within provinces)."""

    name_ko: str = ""
    announced_units: int = 0
    applied_units: int = 0
    remaining_units: int = 0
    depletion_rate: float = 0.0
    status: str = "HEALTHY"
    local_subsidy_krw: int = 0
    muni_id: str = ""
    name_en: str = ""
    category: str = "passenger"
    delivered_units: Optional[int] = 0
    total_subsidy_krw: int = 0

    _ALIASES = {
        "id": "muni_id",
        "code": "muni_id",
        "name": "name_ko",
        "announced": "announced_units",
        "applied": "applied_units",
        "remaining": "remaining_units",
        "delivered": "delivered_units",
        "rate": "depletion_rate",
        "local_subsidy": "local_subsidy_krw",
        "total_subsidy": "total_subsidy_krw",
    }

    def __getitem__(self, key: Any) -> Any:
        return _mapping_getitem(self, key)

    def __contains__(self, key: Any) -> bool:
        return _mapping_contains(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def __iter__(self):
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> MunicipalityMetrics:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            data = {}
        ann = max(0, _safe_int(_first_not_none(data, "announced_units", "announced", default=0)))
        app = max(0, _safe_int(_first_not_none(data, "applied_units", "applied", default=0)))
        deliv = max(0, _safe_int(_first_not_none(data, "delivered_units", "delivered", default=0)))

        rem_raw = _first_finite_numeric(data, "remaining_units", "remaining")
        if rem_raw is None:
            rem = max(0, ann - app)
        else:
            rem = max(0, _safe_int(rem_raw, 0))

        rate_raw = _first_finite_numeric(data, "depletion_rate", "rate")
        if rate_raw is not None:
            dep_rate = max(0.0, _safe_float(rate_raw, 0.0))
        elif ann > 0 and app > 0:
            dep_rate = _safe_rate_percent(app, ann)
        else:
            dep_rate = 0.0

        status_raw = data.get("status")
        if status_raw is not None and str(status_raw).strip():
            status = getattr(status_raw, "value", str(status_raw))
        else:
            status = AlertSeverity.from_rate(dep_rate).value

        return cls(
            name_ko=str(data.get("name_ko") or data.get("name") or ""),
            announced_units=ann,
            applied_units=app,
            remaining_units=rem,
            depletion_rate=dep_rate,
            status=status,
            local_subsidy_krw=max(0, _safe_int(_first_not_none(data, "local_subsidy_krw", "local_subsidy", default=0))),
            muni_id=str(data.get("muni_id") or data.get("id") or data.get("code") or ""),
            name_en=str(data.get("name_en") or ""),
            category=str(data.get("category") or "passenger"),
            delivered_units=deliv,
            total_subsidy_krw=max(0, _safe_int(_first_not_none(data, "total_subsidy_krw", "total_subsidy", default=0))),
        )


@dataclass
class RegionRecord:
    """Record for a 1st-tier administrative division (Province / Metropolitan City)."""

    region_id: str = ""
    iso_code: str = ""
    name_ko: str = ""
    name_en: str = ""
    tier: str = "province"
    overall_depletion_rate: float = 0.0
    overall_status: str = "HEALTHY"
    residency_requirement_days: int = 30
    supplementary_budget_added: bool = False
    categories: Dict[str, CategoryMetrics] = field(default_factory=dict)
    municipalities: List[MunicipalityMetrics] = field(default_factory=list)
    notes: str = ""
    last_updated: str = ""
    code: Optional[str] = None

    _ALIASES = {
        "id": "region_id",
        "name": "name_ko",
        "region_name": "name_ko",
        "depletion_rate": "overall_depletion_rate",
        "status": "overall_status",
        "residency_days": "residency_requirement_days",
    }

    def __post_init__(self):
        if self.code and not self.iso_code:
            self.iso_code = self.code
        if self.code and not self.region_id:
            self.region_id = self.code
        if self.iso_code and not self.region_id:
            self.region_id = self.iso_code
        if self.region_id and not self.iso_code:
            self.iso_code = self.region_id
        if (self.region_id or self.iso_code) and not self.code:
            self.code = self.region_id or self.iso_code
        if self.categories is None:
            self.categories = {}
        if self.municipalities is None:
            self.municipalities = []

    def __getitem__(self, key: Any) -> Any:
        return _mapping_getitem(self, key)

    def __contains__(self, key: Any) -> bool:
        return _mapping_contains(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def __iter__(self):
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())

    def get_category(self, category_name: str = "passenger") -> Optional[CategoryMetrics]:
        """Safely retrieve category metrics (e.g. passenger, commercial, bus)."""
        if not self.categories or not isinstance(self.categories, dict):
            return None
        return self.categories.get(category_name)

    def get_remaining_units(self, category_name: str = "passenger") -> int:
        """Safely get remaining quota units for category, defaulting to 0."""
        cat = self.get_category(category_name)
        if cat is None:
            return 0
        if isinstance(cat, dict):
            return max(0, _safe_int(_first_not_none(cat, "remaining_units", "remaining", default=0)))
        return max(0, _safe_int(getattr(cat, "remaining_units", 0)))

    def get_depletion_rate(self, category_name: str = "passenger") -> float:
        """Safely get depletion rate for category, falling back to overall_depletion_rate."""
        fallback_rate = max(0.0, _safe_float(self.overall_depletion_rate, 0.0))
        cat = self.get_category(category_name)
        if cat is None:
            return fallback_rate
        if isinstance(cat, dict):
            val = _first_not_none(cat, "depletion_rate", "rate", default=fallback_rate)
            return max(0.0, _safe_float(val, fallback_rate))
        val = getattr(cat, "depletion_rate", fallback_rate)
        return max(0.0, _safe_float(val if val is not None else fallback_rate, fallback_rate))

    def get_local_subsidy(self, category_name: str = "passenger") -> int:
        """Safely get max local subsidy KRW for category."""
        cat = self.get_category(category_name)
        if cat is None:
            return 0
        if isinstance(cat, dict):
            return max(0, _safe_int(_first_not_none(cat, "max_local_subsidy_krw", "local_subsidy_krw", "local_subsidy", default=0)))
        val = getattr(cat, "max_local_subsidy_krw", None)
        if val is None:
            val = getattr(cat, "local_subsidy_krw", 0)
        return max(0, _safe_int(val))

    def get_total_subsidy(self, category_name: str = "passenger") -> int:
        """Safely get max total subsidy KRW for category."""
        cat = self.get_category(category_name)
        if cat is None:
            return 0
        if isinstance(cat, dict):
            return max(0, _safe_int(_first_not_none(cat, "max_total_subsidy_krw", "total_subsidy_krw", "total_subsidy", default=0)))
        val = getattr(cat, "max_total_subsidy_krw", None)
        if val is None:
            val = getattr(cat, "total_subsidy_krw", 0)
        return max(0, _safe_int(val))

    def get_municipality(self, muni_name_or_id: str) -> Optional[MunicipalityMetrics]:
        """Safely lookup lower-tier municipality by ID or name (Korean/English)."""
        if not muni_name_or_id or not self.municipalities or not isinstance(self.municipalities, (list, tuple)):
            return None
        raw_target = muni_name_or_id.value if isinstance(muni_name_or_id, Enum) else muni_name_or_id
        target = unicodedata.normalize("NFC", str(raw_target)).strip().lower()
        if not target:
            return None

        def _extract_fields(m: Any) -> Optional[tuple[str, str, str]]:
            if isinstance(m, dict):
                m_id = unicodedata.normalize("NFC", str(m.get("muni_id") or m.get("id") or m.get("code") or "")).strip().lower()
                m_ko = unicodedata.normalize("NFC", str(m.get("name_ko") or m.get("name") or "")).strip().lower()
                m_en = unicodedata.normalize("NFC", str(m.get("name_en") or "")).strip().lower()
                return m_id, m_ko, m_en
            if hasattr(m, "muni_id"):
                m_id = unicodedata.normalize("NFC", str(getattr(m, "muni_id", "") or "")).strip().lower()
                m_ko = unicodedata.normalize("NFC", str(getattr(m, "name_ko", "") or "")).strip().lower()
                m_en = unicodedata.normalize("NFC", str(getattr(m, "name_en", "") or "")).strip().lower()
                return m_id, m_ko, m_en
            return None

        # 1. Exact match on ID, Korean name, or English name
        for m in self.municipalities:
            fields = _extract_fields(m)
            if fields is None:
                continue
            if target in fields:
                return MunicipalityMetrics.from_dict(m) if isinstance(m, dict) else m

        # 2. Parenthetical base name, administrative suffix, or token match (len >= 2)
        if len(target) >= 2:
            compact_target = re.sub(r"\s+", "", target)
            ko_stems = [target]
            if compact_target != target and len(compact_target) >= 2:
                ko_stems.append(compact_target)
            if len(compact_target) >= 3 and compact_target.endswith(("시", "군", "구")):
                stripped_ko = compact_target[:-1]
                if len(stripped_ko) >= 2 and stripped_ko not in ko_stems:
                    ko_stems.append(stripped_ko)
            ko_variants = tuple(
                cand
                for stem in ko_stems
                for cand in (stem, f"{stem}시", f"{stem}군", f"{stem}구")
            )
            en_base = re.sub(r"[\s_]+", "-", target)
            for en_sfx in ("-si", "-gu", "-gun"):
                if en_base.endswith(en_sfx) and len(en_base) > len(en_sfx) + 1:
                    en_base = en_base[: -len(en_sfx)]
                    break
            en_variants = tuple(
                dict.fromkeys(
                    cand
                    for stem in (target, en_base)
                    for cand in (stem, f"{stem}-si", f"{stem}-gu", f"{stem}-gun")
                )
            )
            for m in self.municipalities:
                fields = _extract_fields(m)
                if fields is None:
                    continue
                _m_id, m_ko, m_en = fields
                if m_ko:
                    base_ko = m_ko.split("(", 1)[0].strip()
                    if base_ko in ko_variants:
                        return MunicipalityMetrics.from_dict(m) if isinstance(m, dict) else m
                    tokens = [tok for tok in re.split(r"[\s()·,/]+", m_ko) if tok]
                    if target in tokens or any(tok in ko_variants for tok in tokens):
                        return MunicipalityMetrics.from_dict(m) if isinstance(m, dict) else m
                if m_en and (m_en in en_variants or re.sub(r"[\s_]+", "-", m_en) in en_variants):
                    return MunicipalityMetrics.from_dict(m) if isinstance(m, dict) else m
        return None

    def is_critical(self) -> bool:
        """Return True if overall status is CRITICAL or DEPLETED (depletion >= 95%)."""
        st = getattr(self.overall_status, "value", self.overall_status)
        st_str = str(st).split(".")[-1].strip().upper()
        return st_str in ("CRITICAL", "DEPLETED") or _safe_float(self.overall_depletion_rate, 0.0) >= 95.0

    def is_warning(self) -> bool:
        """Return True if overall status is WARNING (depletion 80% to 94.9%)."""
        st = getattr(self.overall_status, "value", self.overall_status)
        st_str = str(st).split(".")[-1].strip().upper()
        rate = _safe_float(self.overall_depletion_rate, 0.0)
        if st_str in ("CRITICAL", "DEPLETED") or rate >= 95.0:
            return False
        return st_str == "WARNING" or (80.0 <= rate < 95.0)

    def is_depleted(self) -> bool:
        """Return True if overall status is DEPLETED or depletion >= 100%."""
        st = getattr(self.overall_status, "value", self.overall_status)
        st_str = str(st).split(".")[-1].strip().upper()
        return st_str == "DEPLETED" or _safe_float(self.overall_depletion_rate, 0.0) >= 100.0

    def to_dict(self) -> Dict[str, Any]:
        result = {
            "region_id": self.region_id,
            "iso_code": self.iso_code,
            "code": self.code or self.region_id or self.iso_code,
            "name_ko": self.name_ko,
            "name_en": self.name_en,
            "tier": self.tier,
            "overall_depletion_rate": self.overall_depletion_rate,
            "overall_status": self.overall_status,
            "residency_requirement_days": self.residency_requirement_days,
            "supplementary_budget_added": self.supplementary_budget_added,
            "categories": {k: v.to_dict() if hasattr(v, "to_dict") else v for k, v in (self.categories or {}).items()},
            "notes": self.notes,
            "last_updated": self.last_updated,
        }
        if self.municipalities:
            result["municipalities"] = [m.to_dict() if hasattr(m, "to_dict") else m for m in self.municipalities]
        return result

    @classmethod
    def from_dict(cls, data: Any) -> RegionRecord:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            data = {}
        cats = {}
        cats_raw = data.get("categories") or {}
        if isinstance(cats_raw, dict):
            for cat_name, cat_data in cats_raw.items():
                if isinstance(cat_data, CategoryMetrics):
                    cats[cat_name] = cat_data
                elif isinstance(cat_data, dict):
                    cats[cat_name] = CategoryMetrics.from_dict(cat_data)
        elif isinstance(cats_raw, (list, tuple)):
            for cat_data in cats_raw:
                if isinstance(cat_data, dict):
                    c_name = str(cat_data.get("category", "") or cat_data.get("name", "")).strip().lower()
                    if c_name:
                        cats[c_name] = CategoryMetrics.from_dict(cat_data)

        munis = []
        munis_raw = data.get("municipalities") or []
        if isinstance(munis_raw, (list, tuple)):
            for muni_data in munis_raw:
                if isinstance(muni_data, MunicipalityMetrics):
                    munis.append(muni_data)
                elif isinstance(muni_data, dict):
                    munis.append(MunicipalityMetrics.from_dict(muni_data))

        code_val = str(data.get("code") or data.get("region_id") or data.get("id") or "")
        rate_val = _first_finite_numeric(data, "overall_depletion_rate", "depletion_rate")
        if rate_val is not None:
            overall_rate = max(0.0, _safe_float(rate_val, 0.0))
        elif cats:
            tot_ann = sum(max(0, _safe_int(getattr(c, "announced_units", 0), 0)) for c in cats.values())
            tot_app = sum(max(0, _safe_int(getattr(c, "applied_units", 0), 0)) for c in cats.values())
            overall_rate = _safe_rate_percent(tot_app, tot_ann) if tot_ann > 0 and tot_app > 0 else 0.0
        else:
            overall_rate = 0.0

        st_raw = data.get("overall_status") or data.get("status")
        if st_raw is not None and str(st_raw).strip():
            overall_status = getattr(st_raw, "value", str(st_raw))
        else:
            overall_status = AlertSeverity.from_rate(overall_rate).value

        supp_raw = data.get("supplementary_budget_added", False)
        if isinstance(supp_raw, str):
            supp_added = supp_raw.strip().lower() in ("true", "1", "yes", "y")
        else:
            supp_added = bool(supp_raw)

        return cls(
            region_id=str(data.get("region_id") or data.get("code") or data.get("id") or ""),
            iso_code=str(data.get("iso_code") or data.get("code") or data.get("region_id") or ""),
            name_ko=str(data.get("name_ko") or data.get("name") or data.get("region_name") or ""),
            name_en=str(data.get("name_en") or ""),
            tier=str(data.get("tier") or "province"),
            overall_depletion_rate=overall_rate,
            overall_status=overall_status,
            residency_requirement_days=max(0, _safe_int(_first_not_none(data, "residency_requirement_days", "residency_days", default=30), default=30)),
            supplementary_budget_added=supp_added,
            categories=cats,
            municipalities=munis,
            notes=str(data.get("notes") or ""),
            last_updated=str(data.get("last_updated") or ""),
            code=code_val or None,
        )


_ISO_ALIAS_MAP: Dict[str, str] = {
    "KR-11": "seoul",
    "KR-26": "busan",
    "KR-27": "daegu",
    "KR-28": "incheon",
    "KR-29": "gwangju",
    "KR-30": "daejeon",
    "KR-31": "ulsan",
    "KR-36": "sejong",
    "KR-50": "sejong",
    "KR-41": "gyeonggi",
    "KR-42": "gangwon",
    "KR-43": "chungbuk",
    "KR-44": "chungnam",
    "KR-45": "jeonbuk",
    "KR-46": "jeonnam",
    "KR-47": "gyeongbuk",
    "KR-48": "gyeongnam",
    "KR-49": "jeju",
}

_KO_REGION_ALIAS_MAP: Dict[str, str] = {
    "서울": "seoul",
    "경기": "gyeonggi",
    "인천": "incheon",
    "부산": "busan",
    "대구": "daegu",
    "광주": "gwangju",
    "대전": "daejeon",
    "울산": "ulsan",
    "세종": "sejong",
    "강원": "gangwon",
    "충북": "chungbuk",
    "충청북": "chungbuk",
    "충남": "chungnam",
    "충청남": "chungnam",
    "전북": "jeonbuk",
    "전라북": "jeonbuk",
    "전남": "jeonnam",
    "전라남": "jeonnam",
    "경북": "gyeongbuk",
    "경상북": "gyeongbuk",
    "경남": "gyeongnam",
    "경상남": "gyeongnam",
    "제주": "jeju",
}

_EN_TO_ISO_CODES: Dict[str, tuple[str, ...]] = {}
for _iso, _en in _ISO_ALIAS_MAP.items():
    _EN_TO_ISO_CODES.setdefault(_en, ())
    _EN_TO_ISO_CODES[_en] = _EN_TO_ISO_CODES[_en] + (_iso.lower(),)

_EN_TO_KO_ALIASES: Dict[str, tuple[str, ...]] = {}
for _ko, _en in _KO_REGION_ALIAS_MAP.items():
    _EN_TO_KO_ALIASES.setdefault(_en, ())
    _EN_TO_KO_ALIASES[_en] = _EN_TO_KO_ALIASES[_en] + (_ko,)

_REGION_LOOKUP_ALIAS_MAP: Dict[str, tuple[str, ...]] = {
    "서울": ("kr-11", "서울특별시", "seoul"),
    "서울시": ("kr-11", "서울특별시", "seoul"),
    "부산": ("kr-26", "부산광역시", "busan"),
    "부산시": ("kr-26", "부산광역시", "busan"),
    "대구": ("kr-27", "대구광역시", "daegu"),
    "대구시": ("kr-27", "대구광역시", "daegu"),
    "인천": ("kr-28", "인천광역시", "incheon"),
    "인천시": ("kr-28", "인천광역시", "incheon"),
    "광주": ("kr-29", "광주광역시", "gwangju"),
    "광주시": ("kr-29", "광주광역시", "gwangju"),
    "대전": ("kr-30", "대전광역시", "daejeon"),
    "대전시": ("kr-30", "대전광역시", "daejeon"),
    "울산": ("kr-31", "울산광역시", "ulsan"),
    "울산시": ("kr-31", "울산광역시", "ulsan"),
    "세종": ("kr-36", "kr-50", "세종특별자치시", "sejong"),
    "세종시": ("kr-36", "kr-50", "세종특별자치시", "sejong"),
    "세종자치시": ("kr-36", "kr-50", "세종특별자치시", "sejong"),
    "세종특별시": ("kr-36", "kr-50", "세종특별자치시", "sejong"),
    "kr-36": ("kr-50", "세종특별자치시", "sejong"),
    "kr-50": ("kr-36", "세종특별자치시", "sejong"),
    "경기": ("kr-41", "경기도", "gyeonggi"),
    "gyeonggi-do": ("kr-41", "경기도", "gyeonggi"),
    "gyeonggi province": ("kr-41", "경기도", "gyeonggi"),
    "강원": ("kr-42", "강원특별자치도", "gangwon"),
    "강원도": ("kr-42", "강원특별자치도", "gangwon"),
    "강원자치도": ("kr-42", "강원특별자치도", "gangwon"),
    "gangwon-do": ("kr-42", "강원특별자치도", "gangwon"),
    "gangwon province": ("kr-42", "강원특별자치도", "gangwon"),
    "충북": ("kr-43", "충청북도", "chungbuk"),
    "충북도": ("kr-43", "충청북도", "chungbuk"),
    "충청북": ("kr-43", "충청북도", "chungbuk"),
    "충청북도": ("kr-43", "충청북도", "chungbuk"),
    "chungbuk-do": ("kr-43", "충청북도", "chungbuk"),
    "chungbuk province": ("kr-43", "충청북도", "chungbuk"),
    "chungcheongbuk": ("kr-43", "충청북도", "chungbuk"),
    "chungcheongbuk-do": ("kr-43", "충청북도", "chungbuk"),
    "chungcheongbuk province": ("kr-43", "충청북도", "chungbuk"),
    "충남": ("kr-44", "충청남도", "chungnam"),
    "충남도": ("kr-44", "충청남도", "chungnam"),
    "충청남": ("kr-44", "충청남도", "chungnam"),
    "충청남도": ("kr-44", "충청남도", "chungnam"),
    "chungnam-do": ("kr-44", "충청남도", "chungnam"),
    "chungnam province": ("kr-44", "충청남도", "chungnam"),
    "chungcheongnam": ("kr-44", "충청남도", "chungnam"),
    "chungcheongnam-do": ("kr-44", "충청남도", "chungnam"),
    "chungcheongnam province": ("kr-44", "충청남도", "chungnam"),
    "전북": ("kr-45", "전북특별자치도", "jeonbuk"),
    "전북도": ("kr-45", "전북특별자치도", "jeonbuk"),
    "전북자치도": ("kr-45", "전북특별자치도", "jeonbuk"),
    "전라북": ("kr-45", "전북특별자치도", "jeonbuk"),
    "전라북도": ("kr-45", "전북특별자치도", "jeonbuk"),
    "jeonbuk-do": ("kr-45", "전북특별자치도", "jeonbuk"),
    "jeonbuk province": ("kr-45", "전북특별자치도", "jeonbuk"),
    "jeollabuk": ("kr-45", "전북특별자치도", "jeonbuk"),
    "jeollabuk-do": ("kr-45", "전북특별자치도", "jeonbuk"),
    "jeollabuk province": ("kr-45", "전북특별자치도", "jeonbuk"),
    "전남": ("kr-46", "전라남도", "jeonnam"),
    "전남도": ("kr-46", "전라남도", "jeonnam"),
    "전라남": ("kr-46", "전라남도", "jeonnam"),
    "전라남도": ("kr-46", "전라남도", "jeonnam"),
    "jeonnam-do": ("kr-46", "전라남도", "jeonnam"),
    "jeonnam province": ("kr-46", "전라남도", "jeonnam"),
    "jeollanam": ("kr-46", "전라남도", "jeonnam"),
    "jeollanam-do": ("kr-46", "전라남도", "jeonnam"),
    "jeollanam province": ("kr-46", "전라남도", "jeonnam"),
    "경북": ("kr-47", "경상북도", "gyeongbuk"),
    "경북도": ("kr-47", "경상북도", "gyeongbuk"),
    "경상북": ("kr-47", "경상북도", "gyeongbuk"),
    "경상북도": ("kr-47", "경상북도", "gyeongbuk"),
    "gyeongbuk-do": ("kr-47", "경상북도", "gyeongbuk"),
    "gyeongbuk province": ("kr-47", "경상북도", "gyeongbuk"),
    "gyeongsangbuk": ("kr-47", "경상북도", "gyeongbuk"),
    "gyeongsangbuk-do": ("kr-47", "경상북도", "gyeongbuk"),
    "gyeongsangbuk province": ("kr-47", "경상북도", "gyeongbuk"),
    "경남": ("kr-48", "경상남도", "gyeongnam"),
    "경남도": ("kr-48", "경상남도", "gyeongnam"),
    "경상남": ("kr-48", "경상남도", "gyeongnam"),
    "경상남도": ("kr-48", "경상남도", "gyeongnam"),
    "gyeongnam-do": ("kr-48", "경상남도", "gyeongnam"),
    "gyeongnam province": ("kr-48", "경상남도", "gyeongnam"),
    "gyeongsangnam": ("kr-48", "경상남도", "gyeongnam"),
    "gyeongsangnam-do": ("kr-48", "경상남도", "gyeongnam"),
    "gyeongsangnam province": ("kr-48", "경상남도", "gyeongnam"),
    "제주": ("kr-49", "제주특별자치도", "jeju"),
    "제주도": ("kr-49", "제주특별자치도", "jeju"),
    "제주자치도": ("kr-49", "제주특별자치도", "jeju"),
    "jeju-do": ("kr-49", "제주특별자치도", "jeju"),
    "jeju province": ("kr-49", "제주특별자치도", "jeju"),
}
for _alias_vals in list(_REGION_LOOKUP_ALIAS_MAP.values()):
    if _alias_vals:
        _en_canonical = _alias_vals[-1]
        if _en_canonical not in _REGION_LOOKUP_ALIAS_MAP:
            _REGION_LOOKUP_ALIAS_MAP[_en_canonical] = _alias_vals

_EN_FULL_PROVINCE_ALIASES: Dict[str, str] = {
    "chungcheongbuk": "chungbuk",
    "chungcheongnam": "chungnam",
    "jeollabuk": "jeonbuk",
    "jeollanam": "jeonnam",
    "gyeongsangbuk": "gyeongbuk",
    "gyeongsangnam": "gyeongnam",
}

_EN_SHORT_TO_ALL_EN_ALIASES: Dict[str, tuple[str, ...]] = {}
for _full_en, _short_en in _EN_FULL_PROVINCE_ALIASES.items():
    _EN_SHORT_TO_ALL_EN_ALIASES.setdefault(_short_en, (_short_en,))
    _EN_SHORT_TO_ALL_EN_ALIASES[_short_en] = _EN_SHORT_TO_ALL_EN_ALIASES[_short_en] + (_full_en,)

_GENERIC_REGION_QUERY_TERMS: frozenset[str] = frozenset({
    "특별시",
    "광역시",
    "특별자치시",
    "특별자치도",
    "자치시",
    "자치도",
    "특별",
    "자치",
    "광역",
    "북도",
    "남도",
    "city",
    "province",
    "special",
    "metropolitan",
    "special city",
    "metropolitan city",
    "do",
    "si",
})


@dataclass
class PopularModelEntry:
    """EV model specification, pricing, and regional subsidy samples."""

    model_id: str
    name_ko: str
    manufacturer: str
    battery_type: str
    battery_capacity_kwh: float
    rated_range_km: int
    base_price_krw: int
    price_subsidy_ratio: float
    national_subsidy_krw: int
    regional_subsidy_samples: Dict[str, Dict[str, int]]

    _ALIASES = {
        "id": "model_id",
        "name": "name_ko",
        "model_name": "name_ko",
        "brand": "manufacturer",
        "maker": "manufacturer",
        "price": "base_price_krw",
        "base_price": "base_price_krw",
        "national_subsidy": "national_subsidy_krw",
        "subsidy": "national_subsidy_krw",
        "capacity": "battery_capacity_kwh",
        "capacity_kwh": "battery_capacity_kwh",
        "range": "rated_range_km",
        "range_km": "rated_range_km",
        "samples": "regional_subsidy_samples",
    }

    def __getitem__(self, key: Any) -> Any:
        return _mapping_getitem(self, key)

    def __contains__(self, key: Any) -> bool:
        return _mapping_contains(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def __iter__(self):
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def get_regional_subsidy(self, region_code: str, subsidy_type: str = "local_subsidy_krw") -> int:
        """Safely retrieve local subsidy for a region code, handling missing, case variations, or malformed samples."""
        if not region_code or not self.regional_subsidy_samples or not isinstance(self.regional_subsidy_samples, dict):
            return 0
        raw_code = region_code.value if isinstance(region_code, Enum) else region_code
        code_str = unicodedata.normalize("NFC", str(raw_code)).strip()
        if not code_str:
            return 0
        try:
            entry = self.regional_subsidy_samples.get(raw_code)
        except TypeError:
            entry = None
        if entry is None and code_str != raw_code:
            entry = self.regional_subsidy_samples.get(code_str)
        if entry is None:
            code_upper = code_str.upper()
            canon_iso_upper = _normalize_iso_kr_code(code_str).upper()
            for k, v in self.regional_subsidy_samples.items():
                k_upper = unicodedata.normalize("NFC", str(k)).strip().upper()
                if k_upper == code_upper or k_upper == canon_iso_upper:
                    entry = v
                    break
        if entry is None:
            code_lower = code_str.lower()
            compact_code = re.sub(r"\s+", "", code_str)
            compact_lower = compact_code.lower()
            canon_iso_upper = _normalize_iso_kr_code(code_str).upper()
            candidate_en_keys: List[str] = []
            mapped_en = _ISO_ALIAS_MAP.get(canon_iso_upper) or _ISO_ALIAS_MAP.get(code_str.upper())
            if mapped_en:
                candidate_en_keys.append(mapped_en)
            else:
                for ko_key, en_key in _KO_REGION_ALIAS_MAP.items():
                    if (
                        ko_key in code_str
                        or ko_key in compact_code
                        or en_key in code_lower
                        or en_key in compact_lower
                    ) and en_key not in candidate_en_keys:
                        candidate_en_keys.append(en_key)
                for full_en, short_en in _EN_FULL_PROVINCE_ALIASES.items():
                    if (full_en in code_lower or full_en in compact_lower) and short_en not in candidate_en_keys:
                        candidate_en_keys.append(short_en)
            for en_key in candidate_en_keys:
                en_cands = _EN_SHORT_TO_ALL_EN_ALIASES.get(en_key, (en_key,))
                iso_cands = _EN_TO_ISO_CODES.get(en_key, ())
                ko_cands = _EN_TO_KO_ALIASES.get(en_key, ())
                for k, v in self.regional_subsidy_samples.items():
                    k_lower = unicodedata.normalize("NFC", str(k)).strip().lower()
                    if (
                        any(en_c in k_lower for en_c in en_cands)
                        or k_lower in iso_cands
                        or any(ko_c in k_lower for ko_c in ko_cands)
                    ):
                        entry = v
                        break
                if entry is not None:
                    break
        if entry is None:
            return 0
        if isinstance(entry, (int, float, str, Decimal)) and not isinstance(entry, bool):
            return max(0, _safe_int(entry, 0))
        if isinstance(entry, dict):
            if entry.get(subsidy_type) is not None:
                return max(0, _safe_int(entry.get(subsidy_type), 0))
            if subsidy_type == "local_subsidy_krw":
                if entry.get("local_subsidy_krw") is not None:
                    return max(0, _safe_int(entry.get("local_subsidy_krw"), 0))
                if entry.get("subsidy_krw") is not None:
                    return max(0, _safe_int(entry.get("subsidy_krw"), 0))
                if entry.get("total_subsidy_krw") is not None:
                    tot = max(0, _safe_int(entry.get("total_subsidy_krw"), 0))
                    nat = max(0, _safe_int(self.national_subsidy_krw, 0))
                    return max(0, tot - nat)
            return 0
        return 0

    def calculate_total_subsidy(self, region_code: str) -> int:
        """Calculate total national + local subsidy for this vehicle model in a given region."""
        return max(0, _safe_int(self.national_subsidy_krw, 0)) + self.get_regional_subsidy(region_code)

    def calculate_final_price(self, region_code: str) -> int:
        """Calculate final out-of-pocket price after total subsidies."""
        return max(0, _safe_int(self.base_price_krw, 0) - self.calculate_total_subsidy(region_code))

    def get_subsidy(self, region_code: str) -> int:
        """Alias for calculate_total_subsidy."""
        return self.calculate_total_subsidy(region_code)

    @classmethod
    def from_dict(cls, data: Any) -> PopularModelEntry:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            data = {}
        reg_samples = _first_not_none(data, "regional_subsidy_samples", "samples")
        if not isinstance(reg_samples, dict):
            reg_samples = {}
        return cls(
            model_id=str(data.get("model_id") or data.get("id") or ""),
            name_ko=str(data.get("name_ko") or data.get("name") or data.get("model_name") or ""),
            manufacturer=str(data.get("manufacturer") or data.get("brand") or data.get("maker") or ""),
            battery_type=str(data.get("battery_type") or ""),
            battery_capacity_kwh=max(0.0, _safe_float(_first_not_none(data, "battery_capacity_kwh", "capacity_kwh", "capacity", default=0.0))),
            rated_range_km=max(0, _safe_int(_first_not_none(data, "rated_range_km", "range_km", "range", default=0))),
            base_price_krw=max(0, _safe_int(_first_not_none(data, "base_price_krw", "price_krw", "base_price", "price", default=0))),
            price_subsidy_ratio=max(0.0, min(1.0, _safe_float(data.get("price_subsidy_ratio"), default=1.0))),
            national_subsidy_krw=max(0, _safe_int(_first_not_none(data, "national_subsidy_krw", "national_subsidy", "subsidy", default=0))),
            regional_subsidy_samples=reg_samples,
        )


@dataclass
class HistoricalTrajectoryPoint:
    """Monthly historical progress record of subsidy depletion."""

    date: str
    passenger_rate: float
    commercial_rate: float
    overall_rate: float

    def __getitem__(self, key: Any) -> Any:
        return _mapping_getitem(self, key)

    def __contains__(self, key: Any) -> bool:
        return _mapping_contains(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def __iter__(self):
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> HistoricalTrajectoryPoint:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            data = {}
        return cls(
            date=str(data.get("date") or ""),
            passenger_rate=max(0.0, _safe_float(data.get("passenger_rate", 0.0))),
            commercial_rate=max(0.0, _safe_float(data.get("commercial_rate", 0.0))),
            overall_rate=max(0.0, _safe_float(data.get("overall_rate", 0.0))),
        )


@dataclass
class NationwideSummary:
    """Nationwide aggregates across all 17 regions."""

    total_announced_units: int
    total_applied_units: int
    total_delivered_units: int
    total_remaining_units: int
    nationwide_depletion_rate: float
    total_budget_billion_krw: float
    disbursed_budget_billion_krw: float
    category_totals: Dict[str, Any]
    alert_region_counts: Dict[str, int]
    _total_budget_krw: Optional[int] = field(default=None, repr=False, compare=False)
    _disbursed_budget_krw: Optional[int] = field(default=None, repr=False, compare=False)

    _ALIASES = {
        "announced": "total_announced_units",
        "announced_units": "total_announced_units",
        "total_announced": "total_announced_units",
        "applied": "total_applied_units",
        "applied_units": "total_applied_units",
        "total_applied": "total_applied_units",
        "delivered": "total_delivered_units",
        "delivered_units": "total_delivered_units",
        "total_delivered": "total_delivered_units",
        "remaining": "total_remaining_units",
        "remaining_units": "total_remaining_units",
        "total_remaining": "total_remaining_units",
        "depletion_rate": "nationwide_depletion_rate",
        "rate": "nationwide_depletion_rate",
        "total_budget": "total_budget_billion_krw",
        "disbursed_budget": "disbursed_budget_billion_krw",
    }

    def __getitem__(self, key: Any) -> Any:
        return _mapping_getitem(self, key)

    def __contains__(self, key: Any) -> bool:
        return _mapping_contains(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def __iter__(self):
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_announced_units": self.total_announced_units,
            "total_applied_units": self.total_applied_units,
            "total_delivered_units": self.total_delivered_units,
            "total_remaining_units": self.total_remaining_units,
            "nationwide_depletion_rate": self.nationwide_depletion_rate,
            "total_budget_billion_krw": self.total_budget_billion_krw,
            "disbursed_budget_billion_krw": self.disbursed_budget_billion_krw,
            "total_budget_krw": self.total_budget_krw,
            "disbursed_budget_krw": self.disbursed_budget_krw,
            "category_totals": {
                k: v.to_dict() if hasattr(v, "to_dict") else v
                for k, v in (self.category_totals or {}).items()
            },
            "alert_region_counts": self.alert_region_counts or {},
        }

    @property
    def disbursed_budget_krw(self) -> int:
        """Disbursed statutory budget in KRW (non-negative)."""
        if (
            self._disbursed_budget_krw is not None
            and not isinstance(self._disbursed_budget_krw, bool)
            and _to_finite_decimal(self._disbursed_budget_krw) is not None
        ):
            return max(0, _safe_int(self._disbursed_budget_krw, 0))
        d_val = _to_finite_decimal(self.disbursed_budget_billion_krw)
        if d_val is not None and d_val > 0:
            try:
                krw_dec = (d_val * Decimal(1_000_000_000)).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
                if krw_dec.is_finite() and krw_dec.adjusted() <= 4300:
                    return max(0, int(krw_dec))
            except (DecimalException, ValueError, TypeError, OverflowError):
                return 0
        return 0

    @property
    def total_budget_krw(self) -> int:
        """Total statutory budget in KRW (non-negative)."""
        if (
            self._total_budget_krw is not None
            and not isinstance(self._total_budget_krw, bool)
            and _to_finite_decimal(self._total_budget_krw) is not None
        ):
            return max(0, _safe_int(self._total_budget_krw, 0))
        d_val = _to_finite_decimal(self.total_budget_billion_krw)
        if d_val is not None and d_val > 0:
            try:
                krw_dec = (d_val * Decimal(1_000_000_000)).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
                if krw_dec.is_finite() and krw_dec.adjusted() <= 4300:
                    return max(0, int(krw_dec))
            except (DecimalException, ValueError, TypeError, OverflowError):
                return 0
        return 0

    @classmethod
    def from_dict(cls, data: Any) -> NationwideSummary:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            data = {}
        cat_totals = {}
        cat_totals_raw = data.get("category_totals")
        if not isinstance(cat_totals_raw, dict):
            cat_totals_raw = {}
        for k, v in cat_totals_raw.items():
            if isinstance(v, CategoryMetrics):
                cat_totals[k] = v
            elif isinstance(v, dict):
                cat_totals[k] = CategoryMetrics.from_dict(v)
            else:
                cat_totals[k] = v

        alert_region_counts = data.get("alert_region_counts")
        if not isinstance(alert_region_counts, dict):
            alert_region_counts = {}

        total_ann = max(0, _safe_int(_first_not_none(data, "total_announced_units", "announced", default=0)))
        total_app = max(0, _safe_int(_first_not_none(data, "total_applied_units", "applied", default=0)))
        total_del = max(0, _safe_int(_first_not_none(data, "total_delivered_units", "delivered", default=0)))

        rem_raw = _first_finite_numeric(data, "total_remaining_units", "remaining")
        if rem_raw is None:
            total_rem = max(0, total_ann - total_app)
        else:
            total_rem = max(0, _safe_int(rem_raw, 0))

        rate_raw = _first_finite_numeric(data, "nationwide_depletion_rate", "depletion_rate")
        if rate_raw is not None:
            dep_rate = max(0.0, _safe_float(rate_raw, 0.0))
        elif total_ann > 0 and total_app > 0:
            dep_rate = _safe_rate_percent(total_app, total_ann)
        else:
            dep_rate = 0.0

        tb_krw_raw = _first_finite_numeric(data, "total_budget_krw")
        exact_tb_krw = max(0, _safe_int(tb_krw_raw, 0)) if tb_krw_raw is not None else None
        tb_billion_raw = _first_finite_numeric(data, "total_budget_billion_krw", "total_budget")
        if tb_billion_raw is not None:
            tb_billion = max(0.0, _safe_float(tb_billion_raw, 0.0))
        elif exact_tb_krw is not None:
            tb_billion = _krw_to_billion_rounded(exact_tb_krw)
        else:
            tb_billion = 0.0

        db_krw_raw = _first_finite_numeric(data, "disbursed_budget_krw")
        exact_db_krw = max(0, _safe_int(db_krw_raw, 0)) if db_krw_raw is not None else None
        db_billion_raw = _first_finite_numeric(data, "disbursed_budget_billion_krw", "disbursed_budget")
        if db_billion_raw is not None:
            db_billion = max(0.0, _safe_float(db_billion_raw, 0.0))
        elif exact_db_krw is not None:
            db_billion = _krw_to_billion_rounded(exact_db_krw)
        else:
            db_billion = 0.0

        return cls(
            total_announced_units=total_ann,
            total_applied_units=total_app,
            total_delivered_units=total_del,
            total_remaining_units=total_rem,
            nationwide_depletion_rate=dep_rate,
            total_budget_billion_krw=tb_billion,
            disbursed_budget_billion_krw=db_billion,
            category_totals=cat_totals,
            alert_region_counts=alert_region_counts,
            _total_budget_krw=exact_tb_krw,
            _disbursed_budget_krw=exact_db_krw,
        )


@dataclass
class SubsidyMetadata:
    """Metadata describing the dataset generation context."""

    version: str
    generated_at: str
    policy_year: int
    data_sources: List[str]
    total_regions_tracked: int
    total_municipalities_tracked: int
    currency: str = "KRW"

    def __getitem__(self, key: Any) -> Any:
        return _mapping_getitem(self, key)

    def __contains__(self, key: Any) -> bool:
        return _mapping_contains(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def __iter__(self):
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> SubsidyMetadata:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            data = {}
        ds = data.get("data_sources")
        data_sources = list(ds) if isinstance(ds, (list, tuple, set)) else []
        return cls(
            version=str(data.get("version") or "1.0.0"),
            generated_at=str(data.get("generated_at") or ""),
            policy_year=_safe_int(data.get("policy_year", 2026), default=2026),
            data_sources=data_sources,
            total_regions_tracked=max(0, _safe_int(data.get("total_regions_tracked", 17), default=17)),
            total_municipalities_tracked=max(0, _safe_int(data.get("total_municipalities_tracked", 0))),
            currency=str(data.get("currency") or "KRW"),
        )


@dataclass
class SubsidyPayload:
    """Root data structure conforming to the EV Subsidy JSON Schema."""

    metadata: SubsidyMetadata
    alert_thresholds: Dict[str, AlertThresholdConfig]
    nationwide_summary: NationwideSummary
    regions: List[RegionRecord]
    popular_models_matrix: List[PopularModelEntry]
    historical_depletion_trajectory: List[HistoricalTrajectoryPoint]

    _ALIASES = {
        "summary": "nationwide_summary",
        "models": "popular_models_matrix",
        "popular_models": "popular_models_matrix",
        "vehicles": "popular_models_matrix",
        "trajectory": "historical_depletion_trajectory",
        "history": "historical_depletion_trajectory",
        "thresholds": "alert_thresholds",
    }

    def __getitem__(self, key: Any) -> Any:
        return _mapping_getitem(self, key)

    def __contains__(self, key: Any) -> bool:
        return _mapping_contains(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def __iter__(self):
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())

    def get_region(self, region_id_or_name: str) -> Optional[RegionRecord]:
        """Find region by region_id, iso_code, code, Korean/English name, or common alias."""
        if not region_id_or_name or not self.regions or not isinstance(self.regions, (list, tuple)):
            return None
        raw_target = region_id_or_name.value if isinstance(region_id_or_name, Enum) else region_id_or_name
        target = unicodedata.normalize("NFC", str(raw_target)).strip().lower()
        if not target:
            return None
        canon_iso = _normalize_iso_kr_code(target)
        compact_target = re.sub(r"\s+", "", target)

        # 1. Exact match on ID, ISO code, code, Korean name, or English name
        for r in self.regions:
            if isinstance(r, dict):
                r_id = unicodedata.normalize("NFC", str(r.get("region_id") or r.get("code") or r.get("id") or "")).strip().lower()
                r_iso = unicodedata.normalize("NFC", str(r.get("iso_code") or "")).strip().lower()
                r_code = unicodedata.normalize("NFC", str(r.get("code") or "")).strip().lower()
                r_ko = unicodedata.normalize("NFC", str(r.get("name_ko") or r.get("name") or r.get("region_name") or "")).strip().lower()
                r_en = unicodedata.normalize("NFC", str(r.get("name_en") or "")).strip().lower()
                if (
                    target in (r_id, r_iso, r_code, r_ko, r_en)
                    or canon_iso in (r_id, r_iso, r_code)
                    or (compact_target and compact_target == re.sub(r"\s+", "", r_ko))
                ):
                    return RegionRecord.from_dict(r)
            elif hasattr(r, "region_id"):
                r_id = unicodedata.normalize("NFC", str(r.region_id or "")).strip().lower()
                r_iso = unicodedata.normalize("NFC", str(r.iso_code or "")).strip().lower()
                r_code = unicodedata.normalize("NFC", str(getattr(r, "code", "") or "")).strip().lower()
                r_ko = unicodedata.normalize("NFC", str(r.name_ko or "")).strip().lower()
                r_en = unicodedata.normalize("NFC", str(r.name_en or "")).strip().lower()
                if (
                    target in (r_id, r_iso, r_code, r_ko, r_en)
                    or canon_iso in (r_id, r_iso, r_code)
                    or (compact_target and compact_target == re.sub(r"\s+", "", r_ko))
                ):
                    return r

        # 2. Known statutory alias mapping (normalize suffixes and romanized province prefixes)
        mapped_keys = _REGION_LOOKUP_ALIAS_MAP.get(canon_iso) or _REGION_LOOKUP_ALIAS_MAP.get(target)
        if not mapped_keys and target not in _GENERIC_REGION_QUERY_TERMS:
            if compact_target not in _GENERIC_REGION_QUERY_TERMS:
                mapped_keys = _REGION_LOOKUP_ALIAS_MAP.get(compact_target)
            if not mapped_keys:
                norm_target = target
                for suffix in (
                    " special self-governing province",
                    " special self-governing city",
                    " metropolitan city",
                    " special city",
                    " province",
                    " city",
                    "-do",
                    "_do",
                    " do",
                    "-si",
                    "_si",
                    " si",
                ):
                    if norm_target.endswith(suffix):
                        norm_target = norm_target[: -len(suffix)].strip()
                        break
                if norm_target.endswith("do") and len(norm_target) > 4:
                    stem_without_do = norm_target[:-2]
                    if stem_without_do in _EN_FULL_PROVINCE_ALIASES or stem_without_do in _REGION_LOOKUP_ALIAS_MAP:
                        norm_target = stem_without_do
                compact_norm = re.sub(r"\s+", "", norm_target)
                if compact_norm.endswith("자치도") and not compact_norm.endswith("특별자치도"):
                    compact_norm = compact_norm[:-3] + "특별자치도"
                elif compact_norm.endswith("자치시") and not compact_norm.endswith("특별자치시"):
                    compact_norm = compact_norm[:-3] + "특별자치시"
                norm_target = _EN_FULL_PROVINCE_ALIASES.get(compact_norm, compact_norm)
                if norm_target not in _GENERIC_REGION_QUERY_TERMS:
                    mapped_keys = _REGION_LOOKUP_ALIAS_MAP.get(norm_target)
                if not mapped_keys:
                    spaced_norm = _EN_FULL_PROVINCE_ALIASES.get(norm_target, norm_target)
                    if spaced_norm not in _GENERIC_REGION_QUERY_TERMS:
                        mapped_keys = _REGION_LOOKUP_ALIAS_MAP.get(spaced_norm)
        if mapped_keys:
            for cand in mapped_keys:
                for r in self.regions:
                    r_id = unicodedata.normalize("NFC", str((r.get("region_id") or r.get("id") if isinstance(r, dict) else getattr(r, "region_id", "")) or "")).strip().lower()
                    r_iso = unicodedata.normalize("NFC", str((r.get("iso_code") if isinstance(r, dict) else getattr(r, "iso_code", "")) or "")).strip().lower()
                    r_code = unicodedata.normalize("NFC", str((r.get("code") if isinstance(r, dict) else getattr(r, "code", "")) or "")).strip().lower()
                    r_ko = unicodedata.normalize("NFC", str(((r.get("name_ko") or r.get("name") or r.get("region_name")) if isinstance(r, dict) else getattr(r, "name_ko", "")) or "")).strip().lower()
                    r_en = unicodedata.normalize("NFC", str((r.get("name_en") if isinstance(r, dict) else getattr(r, "name_en", "")) or "")).strip().lower()
                    if cand in (r_id, r_iso, r_code, r_ko, r_en):
                        return r if isinstance(r, RegionRecord) else RegionRecord.from_dict(r)

        # 3. Substring match on Korean name or English name (require len >= 2 and non-generic term)
        if len(target) >= 2 and target not in _GENERIC_REGION_QUERY_TERMS:
            for r in self.regions:
                r_ko = unicodedata.normalize("NFC", str(((r.get("name_ko") or r.get("name") or r.get("region_name")) if isinstance(r, dict) else getattr(r, "name_ko", "")) or "")).strip().lower()
                r_en = unicodedata.normalize("NFC", str((r.get("name_en") if isinstance(r, dict) else getattr(r, "name_en", "")) or "")).strip().lower()
                if (r_ko and target in r_ko) or (r_en and target in r_en):
                    return r if isinstance(r, RegionRecord) else RegionRecord.from_dict(r)
                if (r_ko and r_ko in target) or (r_en and r_en in target):
                    return r if isinstance(r, RegionRecord) else RegionRecord.from_dict(r)

        return None

    def get_model(self, model_id_or_name: str) -> Optional[PopularModelEntry]:
        """Find popular vehicle model by model_id, Korean name, or model alias/substring."""
        if not model_id_or_name or not self.popular_models_matrix or not isinstance(self.popular_models_matrix, (list, tuple)):
            return None
        raw_target = model_id_or_name.value if isinstance(model_id_or_name, Enum) else model_id_or_name
        target = unicodedata.normalize("NFC", str(raw_target)).strip().lower()
        if not target:
            return None

        # 1. Exact match on model_id or name_ko
        for m in self.popular_models_matrix:
            if isinstance(m, dict):
                m_id = unicodedata.normalize("NFC", str(m.get("model_id") or m.get("id") or "")).strip().lower()
                m_ko = unicodedata.normalize("NFC", str(m.get("name_ko") or m.get("name") or m.get("model_name") or "")).strip().lower()
                if target in (m_id, m_ko):
                    return PopularModelEntry.from_dict(m)
            elif hasattr(m, "model_id"):
                if target in (
                    unicodedata.normalize("NFC", str(m.model_id or "")).strip().lower(),
                    unicodedata.normalize("NFC", str(m.name_ko or "")).strip().lower(),
                ):
                    return m

        # 2. Substring / prefix match on model_id or name_ko
        clean_target = target.replace(" ", "").replace("-", "").replace("_", "")
        if len(clean_target) < 2:
            return None
        for m in self.popular_models_matrix:
            m_id = unicodedata.normalize("NFC", str((m.get("model_id") or m.get("id") if isinstance(m, dict) else getattr(m, "model_id", "")) or "")).strip().lower()
            m_ko = unicodedata.normalize("NFC", str(((m.get("name_ko") or m.get("name") or m.get("model_name")) if isinstance(m, dict) else getattr(m, "name_ko", "")) or "")).strip().lower()
            clean_id = m_id.replace(" ", "").replace("-", "").replace("_", "")
            clean_ko = m_ko.replace(" ", "").replace("-", "").replace("_", "")
            if (clean_id and clean_target in clean_id) or (clean_ko and clean_target in clean_ko):
                return m if isinstance(m, PopularModelEntry) else PopularModelEntry.from_dict(m)

        return None

    def get_vehicle(self, model_id_or_name: str) -> Optional[PopularModelEntry]:
        """Alias for get_model."""
        return self.get_model(model_id_or_name)

    @staticmethod
    def _extract_status_and_rate(region: Any) -> tuple[str, float]:
        """Extract normalized status string and depletion rate from a RegionRecord or dict."""
        if isinstance(region, dict):
            st_raw = _first_non_blank(region, "overall_status", "status", default="")
            rate_raw = _first_non_blank(region, "overall_depletion_rate", "depletion_rate", default=0.0)
        else:
            st_raw = getattr(region, "overall_status", None)
            if st_raw is None or (isinstance(st_raw, str) and not st_raw.strip()):
                st_raw = getattr(region, "status", "")
            rate_raw = getattr(region, "overall_depletion_rate", None)
            if rate_raw is None:
                rate_raw = getattr(region, "depletion_rate", 0.0)
        st = getattr(st_raw, "value", st_raw)
        st_str = str(st or "").split(".")[-1].strip().upper()
        rate = max(0.0, _safe_float(rate_raw, 0.0))
        return st_str, rate

    def get_critical_regions(self) -> List[RegionRecord]:
        """Return list of regions categorized as CRITICAL or DEPLETED (depletion rate >= 95%)."""
        if not self.regions or not isinstance(self.regions, (list, tuple)):
            return []
        res = []
        for r in self.regions:
            if r is None:
                continue
            st_str, rate = self._extract_status_and_rate(r)
            if st_str in ("CRITICAL", "DEPLETED") or rate >= 95.0:
                res.append(r if isinstance(r, RegionRecord) else RegionRecord.from_dict(r))
        return res

    def get_warning_regions(self) -> List[RegionRecord]:
        """Return list of regions categorized as WARNING (depletion rate 80% to 94.9%)."""
        if not self.regions or not isinstance(self.regions, (list, tuple)):
            return []
        res = []
        for r in self.regions:
            if r is None:
                continue
            st_str, rate = self._extract_status_and_rate(r)
            if st_str in ("CRITICAL", "DEPLETED") or rate >= 95.0:
                continue
            if st_str == "WARNING" or (80.0 <= rate < 95.0):
                res.append(r if isinstance(r, RegionRecord) else RegionRecord.from_dict(r))
        return res

    def get_healthy_regions(self) -> List[RegionRecord]:
        """Return list of regions categorized as HEALTHY or CAUTION (depletion rate < 80%)."""
        if not self.regions or not isinstance(self.regions, (list, tuple)):
            return []
        res = []
        for r in self.regions:
            if r is None:
                continue
            st_str, rate = self._extract_status_and_rate(r)
            if st_str not in ("CRITICAL", "DEPLETED", "WARNING") and rate < 80.0:
                res.append(r if isinstance(r, RegionRecord) else RegionRecord.from_dict(r))
        return res

    def total_regions(self) -> int:
        """Total count of regions in this payload."""
        return len(self.regions) if isinstance(self.regions, (list, tuple)) else 0

    def total_models(self) -> int:
        """Total count of popular vehicle models in this payload."""
        return len(self.popular_models_matrix) if isinstance(self.popular_models_matrix, (list, tuple)) else 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metadata": self.metadata.to_dict() if hasattr(self.metadata, "to_dict") else self.metadata,
            "alert_thresholds": {
                k: v.to_dict() if hasattr(v, "to_dict") else v
                for k, v in (self.alert_thresholds or {}).items()
            },
            "nationwide_summary": (
                self.nationwide_summary.to_dict()
                if hasattr(self.nationwide_summary, "to_dict")
                else self.nationwide_summary
            ),
            "regions": [r.to_dict() if hasattr(r, "to_dict") else r for r in (self.regions or [])],
            "popular_models_matrix": [
                m.to_dict() if hasattr(m, "to_dict") else m for m in (self.popular_models_matrix or [])
            ],
            "historical_depletion_trajectory": [
                h.to_dict() if hasattr(h, "to_dict") else h
                for h in (self.historical_depletion_trajectory or [])
            ],
        }

    @classmethod
    def from_json(cls, json_str_or_bytes: Union[str, bytes]) -> SubsidyPayload:
        """Parse SubsidyPayload directly from a JSON string or bytes with robust decoding."""
        import json
        if isinstance(json_str_or_bytes, (bytes, bytearray)):
            try:
                raw_str = json_str_or_bytes.decode("utf-8-sig")
            except UnicodeDecodeError:
                try:
                    raw_str = json_str_or_bytes.decode("cp949")
                except UnicodeDecodeError:
                    raw_str = json_str_or_bytes.decode("utf-8", errors="replace")
        else:
            raw_str = str(json_str_or_bytes).lstrip("\ufeff")

        try:
            data = json.loads(raw_str)
        except Exception as exc:
            raise ValueError(f"Failed to parse SubsidyPayload JSON: {exc}") from exc
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: Any) -> SubsidyPayload:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            data = {}
        meta_dict = data.get("metadata")
        if isinstance(meta_dict, SubsidyMetadata):
            metadata = meta_dict
        else:
            metadata = SubsidyMetadata.from_dict(meta_dict if isinstance(meta_dict, dict) else {})

        alert_thresholds = {}
        at_dict = data.get("alert_thresholds") or data.get("thresholds") or {}
        if isinstance(at_dict, dict):
            for k, v in at_dict.items():
                if isinstance(v, AlertThresholdConfig):
                    alert_thresholds[k] = v
                elif isinstance(v, dict):
                    alert_thresholds[k] = AlertThresholdConfig.from_dict(v)

        ns_dict = data.get("nationwide_summary") or data.get("summary")
        if isinstance(ns_dict, NationwideSummary):
            summary = ns_dict
        else:
            summary = NationwideSummary.from_dict(ns_dict if isinstance(ns_dict, dict) else {})

        regions_raw = data.get("regions") or data.get("regional_subsidies") or []
        if not isinstance(regions_raw, (list, tuple)):
            regions_raw = []
        regions = [
            RegionRecord.from_dict(r) if isinstance(r, dict) else r
            for r in regions_raw
            if isinstance(r, (dict, RegionRecord))
        ]

        models_raw = data.get("popular_models_matrix") or data.get("vehicles") or data.get("popular_models") or data.get("models") or []
        if not isinstance(models_raw, (list, tuple)):
            models_raw = []
        models = [
            PopularModelEntry.from_dict(m) if isinstance(m, dict) else m
            for m in models_raw
            if isinstance(m, (dict, PopularModelEntry))
        ]

        history_raw = data.get("historical_depletion_trajectory") or data.get("trajectory") or data.get("history") or []
        if not isinstance(history_raw, (list, tuple)):
            history_raw = []
        history = [
            HistoricalTrajectoryPoint.from_dict(h) if isinstance(h, dict) else h
            for h in history_raw
            if isinstance(h, (dict, HistoricalTrajectoryPoint))
        ]

        return cls(
            metadata=metadata,
            alert_thresholds=alert_thresholds,
            nationwide_summary=summary,
            regions=regions,
            popular_models_matrix=models,
            historical_depletion_trajectory=history,
        )


# =============================================================================
# Domain Interoperability Aliases
# =============================================================================
RegionSubsidy = RegionRecord
VehicleSubsidy = PopularModelEntry
SubsidySnapshot = SubsidyPayload

__all__ = [
    "AlertSeverity",
    "AlertThresholdConfig",
    "CategoryMetrics",
    "HistoricalTrajectoryPoint",
    "MunicipalityMetrics",
    "NationwideSummary",
    "PopularModelEntry",
    "RegionRecord",
    "SubsidyMetadata",
    "SubsidyPayload",
    # Aliases
    "RegionSubsidy",
    "VehicleSubsidy",
    "SubsidySnapshot",
]
