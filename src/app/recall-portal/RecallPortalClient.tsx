'use client';

import React, { useState, useMemo, useEffect, useCallback, useRef, Suspense, useDeferredValue } from 'react';
import { useSearchParams } from 'next/navigation';
import ClientTimestamp from '@/components/ClientTimestamp';
import type {
  RecallDatabase,
  VinCheckResult,
  OfficialRecallCampaign,
  BatterySafetyProfile,
  VinPrefixMapping,
} from '@/lib/recallCalculations';
import {
  decodeVinAndCheckRecalls,
  checkRecallsByModel,
  validateVinString,
  verifyVinChecksum,
  getDistinctBrands,
  getModelsForBrand,
  isModelMatchForCampaign,
  normalizeManufacturer,
  DEFAULT_RECALL_METADATA,
  sortRecallsByDate,
} from '@/lib/recallCalculations';
import { sanitizeSafeUrl, sanitizeWhitelistedUrl, isExternalUrl, sanitizeText } from '@/lib/sanitizeUrl';

const OFFICIAL_RECALL_LINK_CATEGORIES = ['government', 'manufacturer', 'internal'] as const;

const BRAND_SYNONYMS: Record<string, string> = {
  tesla: '테슬라',
  hyundai: '현대자동차',
  genesis: '제네시스',
  kia: '기아',
  mercedes: '메르세데스-벤츠',
  benz: '메르세데스-벤츠',
  'mercedes-benz': '메르세데스-벤츠',
  bmw: 'BMW',
  byd: 'BYD',
  chevrolet: '쉐보레',
  chevy: '쉐보레',
  polestar: '폴스타',
  porsche: '포르쉐',
};

// Distinct cell supplier list for filter chips (hoisted to module scope to avoid re-allocation on render)
const supplierFilters = [
  Object.freeze({ key: 'ALL', label: '전체' }),
  Object.freeze({ key: '파라시스', label: '파라시스(Farasis)' }),
  Object.freeze({ key: 'LG', label: 'LG에너지솔루션' }),
  Object.freeze({ key: 'SK', label: 'SK온' }),
  Object.freeze({ key: '삼성', label: '삼성SDI' }),
  Object.freeze({ key: 'CATL', label: 'CATL' }),
  Object.freeze({ key: 'BYD', label: 'BYD FinDreams' }),
];
Object.freeze(supplierFilters);

// Fire safety status filter chips (frozen module scope)
const FIRE_STATUS_FILTERS = Object.freeze([
  Object.freeze({ key: 'ALL', label: '전체' }),
  Object.freeze({ key: 'CRITICAL_MONITORING', label: '🚨 집중 모니터링' }),
  Object.freeze({ key: 'RECALLED_RESOLVED', label: '🔄 조치 완료' }),
  Object.freeze({ key: 'VERIFIED_SAFE', label: '✅ 안전 검증' }),
]);

// Recall risk level filter chips (frozen module scope)
const RISK_LEVEL_FILTERS = Object.freeze([
  Object.freeze({ key: 'ALL', label: '전체' }),
  Object.freeze({ key: 'FIRE_HAZARD', label: '🔥 화재 위험' }),
  Object.freeze({ key: 'LOSS_OF_POWER', label: '⚡ 동력 상실/ICCU' }),
  Object.freeze({ key: 'BRAKE_STEERING', label: '🛑 조향/제동' }),
  Object.freeze({ key: 'SOFTWARE_REGULATION', label: '💻 소프트웨어/규정' }),
]);

// Remedy method filter chips (frozen module scope)
const REMEDY_METHOD_FILTERS = Object.freeze([
  Object.freeze({ key: 'ALL', label: '전체' }),
  Object.freeze({ key: 'HARDWARE_REPLACE', label: '🔧 부품 전량 무상 교체' }),
  Object.freeze({ key: 'SOFTWARE_UPDATE_SERVICE', label: '🛠️ 센터 방문 소프트웨어' }),
  Object.freeze({ key: 'OTA_WIRELESS', label: '📡 무선 소프트웨어 업데이트(OTA)' }),
]);

// Model year dropdown selection options (frozen module scope)
const MODEL_YEAR_OPTIONS = Object.freeze([2026, 2025, 2024, 2023, 2022, 2021, 2020, 2019, 2018, 2017]);

// Frozen fallback collections (Zero-GC)
const EMPTY_BATTERY_PROFILES: BatterySafetyProfile[] = Object.freeze([]) as unknown as BatterySafetyProfile[];
const EMPTY_RECALLS: OfficialRecallCampaign[] = Object.freeze([]) as unknown as OfficialRecallCampaign[];
const EMPTY_VIN_PREFIXES: VinPrefixMapping[] = Object.freeze([]) as unknown as VinPrefixMapping[];

// Progressive virtualization page sizes
const PAGE_SIZE_BATTERIES = 12;
const PAGE_SIZE_RECALLS = 10;

/**
 * Normalizes search text by removing whitespace, hyphens, and common punctuation
 * for robust, resilient matching with special characters.
 */
function normalizeSearchText(text?: string | null): string {
  if (!text || typeof text !== 'string') return '';
  return text.normalize('NFC').toLowerCase().replace(/[\s\-_\/()+[\],.*&]/g, '');
}

/**
 * Normalizes raw VIN input/paste strings across full-width Unicode forms (NFKC),
 * invisible characters (ZWSP, soft-hyphen, word-joiner, BOM), bidi overrides, whitespace, and dashes.
 */
function normalizeVinInput(raw: unknown, maxLength?: number): string {
  if (typeof raw !== 'string') return '';
  const normalized = sanitizeText(raw)
    .normalize('NFKC')
    .toUpperCase()
    .replace(/[\s\-\u00AD\u2010-\u2015\u200B-\u200D\u2060\uFEFF]/g, '');
  return typeof maxLength === 'number' ? normalized.slice(0, maxLength) : normalized;
}

/**
 * Clamps a numeric SoC limit percentage strictly to [0, 100], falling back to 100 when missing/invalid.
 */
function clampSocLimitPercent(val: unknown): number {
  if (typeof val !== 'number' || !Number.isFinite(val)) return 100;
  const clamped = Math.min(100, Math.max(0, Math.round(val)));
  return clamped === 0 ? 0 : clamped;
}

function resolveBrand(inputBrand: string, availableBrands: string[]): string | undefined {
  if (!inputBrand || typeof inputBrand !== 'string' || !Array.isArray(availableBrands)) {
    return undefined;
  }
  const trimmed = inputBrand.trim().normalize('NFC').slice(0, 100);
  const normalized = trimmed.toLowerCase();
  if (!normalized) return undefined;

  const direct = availableBrands.find((b) => b && typeof b === 'string' && b.normalize('NFC').toLowerCase() === normalized);
  if (direct) return direct;

  if (typeof normalizeManufacturer === 'function') {
    const canonical = normalizeManufacturer(trimmed);
    if (canonical) {
      const canonicalLower = canonical.normalize('NFC').toLowerCase();
      const canonicalMatch = availableBrands.find(
        (b) => b && typeof b === 'string' && b.normalize('NFC').toLowerCase() === canonicalLower
      );
      if (canonicalMatch) return canonicalMatch;
    }
  }

  const synonym = Object.prototype.hasOwnProperty.call(BRAND_SYNONYMS, normalized)
    ? BRAND_SYNONYMS[normalized]
    : undefined;
  if (typeof synonym === 'string') {
    const synonymMatch = availableBrands.find(
      (b) => b && typeof b === 'string' && b.normalize('NFC').toLowerCase() === synonym.normalize('NFC').toLowerCase()
    );
    if (synonymMatch) return synonymMatch;
  }

  const partial = availableBrands.find(
    (b) =>
      b &&
      typeof b === 'string' &&
      (b.normalize('NFC').toLowerCase().includes(normalized) || normalized.includes(b.normalize('NFC').toLowerCase()))
  );
  if (partial) return partial;

  return undefined;
}

function resolveModelAndBrand(
  modelParam: string | null,
  brandParam: string | null,
  initialDatabase: RecallDatabase,
  availableBrands: string[]
): { brand: string; model: string } | null {
  let resolvedBrand: string | undefined = brandParam
    ? resolveBrand(brandParam, availableBrands)
    : undefined;

  let resolvedModel: string | undefined;

  if (modelParam) {
    const cleanModel = modelParam.trim().normalize('NFC').slice(0, 200);
    const cleanLower = cleanModel.toLowerCase();
    const withoutParens = cleanLower.replace(/\([^)]*\)/g, '').trim();

    // Generate normalization variants
    const variants = Array.from(
      new Set([
        cleanLower,
        withoutParens,
        cleanLower.replace(/^model\s*/i, '모델 '),
        cleanLower.replace(/^모델\s*/i, 'model '),
        cleanLower.replace(/^모델\s*([a-z0-9]+)/i, '모델 $1'),
        cleanLower.replace(/^model\s*([a-z0-9]+)/i, '모델 $1'),
        withoutParens.replace(/^model\s*/i, '모델 '),
        withoutParens.replace(/^모델\s*/i, 'model '),
        withoutParens.replace(/^모델\s*([a-z0-9]+)/i, '모델 $1'),
        withoutParens.replace(/^model\s*([a-z0-9]+)/i, '모델 $1'),
        cleanLower.replace(/아이오닉\s*([0-9]+)/i, '아이오닉 $1'),
        withoutParens.replace(/아이오닉\s*([0-9]+)/i, '아이오닉 $1'),
      ])
    ).filter(Boolean);

    // Collect all candidate items with their brand and model defensively
    const candidates: Array<{ brand: string; model: string }> = [];
    const safeBatteryProfiles = Array.isArray(initialDatabase?.battery_profiles) ? initialDatabase.battery_profiles : [];
    const safeVinPrefixes = Array.isArray(initialDatabase?.vin_prefixes) ? initialDatabase.vin_prefixes : [];
    const safeRecalls = Array.isArray(initialDatabase?.recalls) ? initialDatabase.recalls : [];
    safeBatteryProfiles.forEach((p) => {
      if (typeof p?.brand === 'string' && p.brand && typeof p?.model_name === 'string' && p.model_name) {
        candidates.push({ brand: p.brand, model: p.model_name });
      }
    });
    safeVinPrefixes.forEach((vp) => {
      if (typeof vp?.brand === 'string' && vp.brand && typeof vp?.model_name === 'string' && vp.model_name) {
        candidates.push({ brand: vp.brand, model: vp.model_name });
      }
    });
    safeRecalls.forEach((r) => {
      if (typeof r?.brand === 'string' && r.brand && typeof r?.target_model === 'string' && r.target_model) {
        r.target_model.split(',').forEach((mStr) => {
          const clean = mStr.trim();
          if (clean) candidates.push({ brand: r.brand, model: clean });
        });
      }
    });

    // 1. Exact match on model variant
    let matchedCandidate: { brand: string; model: string } | undefined;
    for (const v of variants) {
      matchedCandidate = candidates.find((c) => {
        if (!c?.model || typeof c.model !== 'string') return false;
        const cLower = c.model.toLowerCase();
        const brandMatch =
          !resolvedBrand ||
          c.brand === resolvedBrand ||
          normalizeManufacturer(c.brand) === resolvedBrand;
        return brandMatch && cLower === v;
      });
      if (matchedCandidate) break;
    }

    // 1.5. Space/punctuation-normalized exact match (e.g. "모델Y" -> "모델 Y", "EV 6" -> "EV6")
    if (!matchedCandidate) {
      for (const v of variants) {
        const normV = normalizeSearchText(v);
        if (!normV) continue;
        matchedCandidate = candidates.find((c) => {
          if (!c?.model || typeof c.model !== 'string') return false;
          const brandMatch =
            !resolvedBrand ||
            c.brand === resolvedBrand ||
            normalizeManufacturer(c.brand) === resolvedBrand;
          return brandMatch && normalizeSearchText(c.model) === normV;
        });
        if (matchedCandidate) break;
      }
    }

    const passesModelCollisionGuard = (queryVariant: string, candidateModel: string): boolean => {
      if (typeof isModelMatchForCampaign === 'function') {
        return isModelMatchForCampaign(queryVariant, candidateModel);
      }
      // Inline fallback when resolveModelAndBrand is extracted standalone in unit tests
      const extractNums = (s: string) =>
        s
          .replace(/\b(?:19|20)\d{2}(?:my)?\b/gi, '')
          .replace(/\b[24]wd\b/gi, '')
          .replace(/(?<![0-9])\d+\s*세대(?![0-9])/g, '')
          .replace(/\b\d+(?:\.\d+)?\s*kwh\b/gi, '')
          .match(/\d+/g) || [];
      const qNums = extractNums(queryVariant);
      const cNums = extractNums(candidateModel);
      if (qNums.length > 0 && cNums.length > 0 && qNums.join(',') !== cNums.join(',')) {
        return false;
      }
      const tokensQ = queryVariant.toLowerCase().split(/[^a-z0-9가-힣]+/).filter(Boolean);
      const tokensC = candidateModel.toLowerCase().split(/[^a-z0-9가-힣]+/).filter(Boolean);
      for (const bare of tokensQ) {
        if (!/^[a-z가-힣]+$/.test(bare)) continue;
        for (const tok of tokensC) {
          const m = tok.match(/^([a-z가-힣]+)(\d+)$/);
          if (m && m[1] === bare) return false;
        }
      }
      for (const bare of tokensC) {
        if (!/^[a-z가-힣]+$/.test(bare)) continue;
        for (const tok of tokensQ) {
          const m = tok.match(/^([a-z가-힣]+)(\d+)$/);
          if (m && m[1] === bare) return false;
        }
      }
      return true;
    };

    // 2. StartsWith match on model variant
    if (!matchedCandidate) {
      for (const v of variants) {
        matchedCandidate = candidates.find((c) => {
          if (!c?.model || typeof c.model !== 'string') return false;
          const cLower = c.model.toLowerCase();
          const brandMatch =
            !resolvedBrand ||
            c.brand === resolvedBrand ||
            normalizeManufacturer(c.brand) === resolvedBrand;
          return (
            brandMatch &&
            (cLower.startsWith(v) || v.startsWith(cLower)) &&
            passesModelCollisionGuard(v, c.model)
          );
        });
        if (matchedCandidate) break;
      }
    }

    // 3. Includes match
    if (!matchedCandidate) {
      for (const v of variants) {
        matchedCandidate = candidates.find((c) => {
          if (!c?.model || typeof c.model !== 'string') return false;
          const cLower = c.model.toLowerCase();
          const brandMatch =
            !resolvedBrand ||
            c.brand === resolvedBrand ||
            normalizeManufacturer(c.brand) === resolvedBrand;
          return (
            brandMatch &&
            (cLower.includes(v) || v.includes(cLower)) &&
            passesModelCollisionGuard(v, c.model)
          );
        });
        if (matchedCandidate) break;
      }
    }

    if (matchedCandidate) {
      if (!resolvedBrand) resolvedBrand = resolveBrand(matchedCandidate.brand, availableBrands);
      resolvedModel = matchedCandidate.model;
    } else {
      resolvedModel = cleanModel;
    }
  }

  // If brand is resolved but not model, take the first model of this brand
  if (resolvedBrand && !resolvedModel) {
    const brandModels = getModelsForBrand(resolvedBrand, initialDatabase);
    resolvedModel = brandModels[0] || '';
  }

  if (resolvedBrand && resolvedModel) {
    const targetModelLower = resolvedModel.toLowerCase();
    const targetModelNorm = normalizeSearchText(resolvedModel);
    const brandModels = getModelsForBrand(resolvedBrand, initialDatabase);
    const matchedBrandModel =
      brandModels.find(
        (m) => typeof m === 'string' && m.toLowerCase() === targetModelLower
      ) ||
      brandModels.find(
        (m) => typeof m === 'string' && Boolean(targetModelNorm) && normalizeSearchText(m) === targetModelNorm
      ) ||
      brandModels.find((m) => {
        if (!m || typeof m !== 'string') return false;
        const mLower = m.toLowerCase();
        const matchesPartial =
          mLower.startsWith(targetModelLower) ||
          targetModelLower.startsWith(mLower) ||
          mLower.includes(targetModelLower) ||
          targetModelLower.includes(mLower);
        if (!matchesPartial) return false;
        return typeof isModelMatchForCampaign === 'function'
          ? isModelMatchForCampaign(resolvedModel!, m)
          : true;
      });
    if (matchedBrandModel) {
      resolvedModel = matchedBrandModel;
    }

    return { brand: resolvedBrand, model: resolvedModel };
  }

  return null;
}

/**
 * Aligns a requested brand/model pair with the selectable Mode B dropdown options
 * so the form selects and diagnostic result banner never diverge.
 */
function resolveAlignedBrandAndModel(
  brand: string,
  model: string,
  availableBrands: string[],
  initialDatabase: RecallDatabase
): { brand: string; model: string } {
  if (!Array.isArray(availableBrands) || availableBrands.length === 0) {
    return { brand: '', model: '' };
  }
  const alignedBrand = availableBrands.includes(brand) ? brand : availableBrands[0];
  const brandModels = getModelsForBrand(alignedBrand, initialDatabase);
  if (brandModels.length === 0) {
    return { brand: alignedBrand, model: '' };
  }
  const alignedModel = brandModels.includes(model) ? model : brandModels[0];
  return { brand: alignedBrand, model: alignedModel };
}

interface SearchParamsWatcherProps {
  onSelectBrandModel: (brand: string, model: string, year?: number, isCatalogued?: boolean) => void;
  onSelectVin?: (vin: string) => void;
  initialDatabase: RecallDatabase;
  availableBrands: string[];
}

function SearchParamsWatcher({
  onSelectBrandModel,
  onSelectVin,
  initialDatabase,
  availableBrands,
}: SearchParamsWatcherProps) {
  const searchParams = useSearchParams();
  const lastAppliedRef = useRef<string>('');

  useEffect(() => {
    const currentParamString = searchParams?.toString?.() ?? '';
    if (!currentParamString) {
      lastAppliedRef.current = '';
      return;
    }
    if (currentParamString === lastAppliedRef.current) return;

    const rawVinParam = searchParams?.get?.('vin') ?? null;
    const vinParam = rawVinParam ? sanitizeText(rawVinParam).slice(0, 100) : null;
    if (vinParam && normalizeVinInput(vinParam) && onSelectVin) {
      lastAppliedRef.current = currentParamString;
      onSelectVin(vinParam);
      return;
    }

    const rawModelParam = searchParams?.get?.('model') ?? null;
    const rawBrandParam = searchParams?.get?.('brand') ?? null;
    const rawYearParam = searchParams?.get?.('year') ?? null;

    if (!rawModelParam && !rawBrandParam) return;

    lastAppliedRef.current = currentParamString;

    const modelParam = rawModelParam ? sanitizeText(rawModelParam) : null;
    const brandParam = rawBrandParam ? sanitizeText(rawBrandParam) : null;
    const yearParam = rawYearParam ? sanitizeText(rawYearParam) : null;

    const resolved = resolveModelAndBrand(
      modelParam,
      brandParam,
      initialDatabase,
      availableBrands
    );

    const cleanYearParam = yearParam ? yearParam.trim() : '';
    const parsedYear = /^\d{4}$/.test(cleanYearParam) ? parseInt(cleanYearParam, 10) : undefined;
    const validYear =
      typeof parsedYear === 'number' && !isNaN(parsedYear) && MODEL_YEAR_OPTIONS.includes(parsedYear)
        ? parsedYear
        : undefined;

    if (resolved) {
      const brandModels = getModelsForBrand(resolved.brand, initialDatabase);
      const isCatalogued = brandModels.includes(resolved.model);
      onSelectBrandModel(
        resolved.brand,
        resolved.model,
        validYear,
        isCatalogued
      );
    } else if (modelParam && /[a-zA-Z0-9가-힣]/.test(modelParam)) {
      const cleanFallbackModel = modelParam.trim().slice(0, 200);
      const fallbackBrand =
        (brandParam ? resolveBrand(brandParam, availableBrands) || brandParam.trim().slice(0, 100) : '') ||
        '미확인 브랜드';
      onSelectBrandModel(fallbackBrand, cleanFallbackModel, validYear, false);
    }
  }, [searchParams, initialDatabase, availableBrands, onSelectBrandModel, onSelectVin]);

  return null;
}


interface RecallPortalClientProps {
  initialDatabase: RecallDatabase;
}

export default function RecallPortalClient({ initialDatabase }: RecallPortalClientProps) {
  // Mode selection: Mode A (VIN) or Mode B (Model / Year)
  const [activeCheckerMode, setActiveCheckerMode] = useState<'VIN' | 'MODEL'>('VIN');

  // Mode A state
  const [vinInput, setVinInput] = useState<string>('');
  const [vinTouched, setVinTouched] = useState<boolean>(false);
  const [vinBlurred, setVinBlurred] = useState<boolean>(false);
  const [vinSubmitted, setVinSubmitted] = useState<boolean>(false);
  const [isSearchingVin, setIsSearchingVin] = useState<boolean>(false);

  // Mode B state
  const [selectedBrand, setSelectedBrand] = useState<string>('메르세데스-벤츠');
  const [selectedModel, setSelectedModel] = useState<string>('EQE 350+');
  const [selectedYear, setSelectedYear] = useState<number | ''>(2023);

  // Active check result
  const [checkResult, setCheckResult] = useState<VinCheckResult | null>(null);

  // Battery directory search and filters
  const [batterySearch, setBatterySearch] = useState<string>('');
  const [selectedSupplierFilter, setSelectedSupplierFilter] = useState<string>('ALL');
  const [selectedFireStatusFilter, setSelectedFireStatusFilter] = useState<string>('ALL');

  // View modes: Card vs Table
  const [batteryViewMode, setBatteryViewMode] = useState<'card' | 'table'>('card');
  const [recallViewMode, setRecallViewMode] = useState<'card' | 'table'>('card');

  // Recalls catalog brand filter
  const [selectedRecallBrandFilter, setSelectedRecallBrandFilter] = useState<string>('ALL');

  // Recalls catalog search and filters
  const [recallSearch, setRecallSearch] = useState<string>('');
  const [selectedRiskFilter, setSelectedRiskFilter] = useState<string>('ALL');
  const [selectedRemedyFilter, setSelectedRemedyFilter] = useState<string>('ALL');

  // Progressive virtualization visible counts (60fps DOM chunking)
  const [visibleBatteryCount, setVisibleBatteryCount] = useState<number>(PAGE_SIZE_BATTERIES);
  const [visibleRecallCount, setVisibleRecallCount] = useState<number>(PAGE_SIZE_RECALLS);

  // Reset pagination window when search or filters change
  useEffect(() => {
    setVisibleBatteryCount(PAGE_SIZE_BATTERIES);
  }, [batterySearch, selectedSupplierFilter, selectedFireStatusFilter]);

  useEffect(() => {
    setVisibleRecallCount(PAGE_SIZE_RECALLS);
  }, [recallSearch, selectedRecallBrandFilter, selectedRiskFilter, selectedRemedyFilter]);

  // Expanded recall card IDs for accordion view
  const [expandedRecallIds, setExpandedRecallIds] = useState<Set<string>>(new Set());

  // Scroll timer ref to track and clear timeouts
  const scrollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Debounce timer ref for VIN auto-lookup
  const vinDebounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Latest VIN value ref so input/paste handlers stay stable across keystrokes
  const vinInputRef = useRef<string>(vinInput);
  vinInputRef.current = vinInput;
  // Pagination containers and pending focus indices so expanding the final batch preserves keyboard focus
  const batteryListContainerRef = useRef<HTMLDivElement | null>(null);
  const recallListContainerRef = useRef<HTMLDivElement | null>(null);
  const pendingBatteryFocusIdxRef = useRef<number | null>(null);
  const pendingRecallFocusIdxRef = useRef<number | null>(null);

  // Clear pending timers on unmount to prevent memory leaks
  useEffect(() => {
    return () => {
      if (scrollTimerRef.current) {
        clearTimeout(scrollTimerRef.current);
      }
      if (vinDebounceTimerRef.current) {
        clearTimeout(vinDebounceTimerRef.current);
      }
    };
  }, []);

  // Focus helper to move focus and scroll smoothly to the search result section (respecting reduced motion)
  const focusResultSection = useCallback(() => {
    if (scrollTimerRef.current) {
      clearTimeout(scrollTimerRef.current);
      scrollTimerRef.current = null;
    }
    scrollTimerRef.current = setTimeout(() => {
      scrollTimerRef.current = null;
      const el = document.getElementById('search-result-section');
      if (el) {
        if (typeof el.scrollIntoView === 'function') {
          const prefersReducedMotion =
            typeof window !== 'undefined' &&
            typeof window.matchMedia === 'function' &&
            window.matchMedia('(prefers-reduced-motion: reduce)').matches;
          el.scrollIntoView({ behavior: prefersReducedMotion ? 'auto' : 'smooth', block: 'start' });
        }
        el.focus({ preventScroll: true });
      }
    }, 100);
  }, []);

  // Available brands and models for Mode B
  const availableBrands = useMemo(() => getDistinctBrands(initialDatabase), [initialDatabase]);
  const availableModels = useMemo(
    () => (selectedBrand ? getModelsForBrand(selectedBrand, initialDatabase) : []),
    [selectedBrand, initialDatabase]
  );

  // Keep Mode B brand/model aligned with available options in case database lacks defaults
  useEffect(() => {
    if (availableBrands.length === 0) {
      if (selectedBrand !== '') setSelectedBrand('');
      if (selectedModel !== '') setSelectedModel('');
      return;
    }
    if (!availableBrands.includes(selectedBrand)) {
      const nextBrand = availableBrands[0];
      setSelectedBrand(nextBrand);
      const nextModels = getModelsForBrand(nextBrand, initialDatabase);
      setSelectedModel(nextModels[0] || '');
    } else if (availableModels.length === 0 && selectedModel !== '') {
      setSelectedModel('');
    } else if (availableModels.length > 0 && !availableModels.includes(selectedModel)) {
      setSelectedModel(availableModels[0]);
    }
  }, [availableBrands, availableModels, selectedBrand, selectedModel, initialDatabase]);

  // Defensive fallbacks for database collections and metadata (Zero-GC)
  const batteryProfiles = useMemo(
    () => (Array.isArray(initialDatabase?.battery_profiles) ? initialDatabase.battery_profiles : EMPTY_BATTERY_PROFILES),
    [initialDatabase?.battery_profiles]
  );
  const recalls = useMemo(
    () => (Array.isArray(initialDatabase?.recalls) ? initialDatabase.recalls : EMPTY_RECALLS),
    [initialDatabase?.recalls]
  );
  const vinPrefixes = useMemo(
    () => (Array.isArray(initialDatabase?.vin_prefixes) ? initialDatabase.vin_prefixes : EMPTY_VIN_PREFIXES),
    [initialDatabase?.vin_prefixes]
  );
  const sampleVinPrefixes = useMemo(
    () =>
      vinPrefixes
        .filter((item): item is VinPrefixMapping => Boolean(item && typeof item === 'object'))
        .slice(0, 6),
    [vinPrefixes]
  );
  const metadata = useMemo(
    () => initialDatabase?.metadata ?? DEFAULT_RECALL_METADATA,
    [initialDatabase?.metadata]
  );

  const cancelPendingVinSearch = useCallback(() => {
    if (vinDebounceTimerRef.current) {
      clearTimeout(vinDebounceTimerRef.current);
      vinDebounceTimerRef.current = null;
    }
    setIsSearchingVin(false);
  }, []);

  // Handler for query parameter auto-selection (?model=..., ?brand=...)
  const handleSelectFromParams = useCallback(
    (brand: string, model: string, year?: number, isCatalogued = true) => {
      cancelPendingVinSearch();
      const aligned = resolveAlignedBrandAndModel(brand, model, availableBrands, initialDatabase);
      setSelectedBrand(aligned.brand);
      setSelectedModel(aligned.model);
      setSelectedYear(typeof year === 'number' && Number.isFinite(year) ? year : '');
      setActiveCheckerMode('MODEL');
      const result = isCatalogued
        ? checkRecallsByModel(aligned.brand, aligned.model, year, initialDatabase)
        : checkRecallsByModel(brand || '미확인 브랜드', model, year, initialDatabase);
      setCheckResult(result);
      focusResultSection();
    },
    [availableBrands, initialDatabase, focusResultSection, cancelPendingVinSearch]
  );

  // Handler for VIN query parameter auto-selection (?vin=...)
  const handleSelectVinFromParams = useCallback(
    (vin: string) => {
      if (vinDebounceTimerRef.current) {
        clearTimeout(vinDebounceTimerRef.current);
        vinDebounceTimerRef.current = null;
      }
      setIsSearchingVin(false);
      const cleanVin = normalizeVinInput(vin, 17);
      const isExactLength = cleanVin.length === 17;
      vinInputRef.current = cleanVin;
      setVinInput(cleanVin);
      setVinTouched(cleanVin.length > 0);
      setVinBlurred(cleanVin.length > 0 && !isExactLength);
      setVinSubmitted(false);
      setActiveCheckerMode('VIN');
      if (cleanVin.length > 0) {
        const result = decodeVinAndCheckRecalls(cleanVin, initialDatabase);
        setCheckResult(result);
        focusResultSection();
      }
    },
    [initialDatabase, focusResultSection]
  );

  // Deferred values for stutter-free filtering on large datasets
  const deferredBatterySearch = useDeferredValue(batterySearch);
  const deferredRecallSearch = useDeferredValue(recallSearch);

  // Live validation for VIN input (computed synchronously to avoid 1-frame alert flash on 17th char)
  const vinValidation = useMemo(() => {
    if (!vinInput) return { valid: false, normalized: '', error: '' };
    return validateVinString(vinInput);
  }, [vinInput]);

  // Realtime ISO / US 9th check digit checksum verification
  const vinChecksum = useMemo(() => {
    if (!vinInput) return null;
    const clean = normalizeVinInput(vinInput);
    if (clean.length !== 17) return null;
    return verifyVinChecksum(clean);
  }, [vinInput]);

  // Debounced input change handler for VIN search
  const handleVinChange = useCallback((value: string) => {
    const clean = normalizeVinInput(value, 17);
    if (clean === vinInputRef.current) {
      return;
    }
    vinInputRef.current = clean;
    setVinInput(clean);
    setVinTouched(true);
    setVinBlurred(false);
    setVinSubmitted(false);

    if (vinDebounceTimerRef.current) {
      clearTimeout(vinDebounceTimerRef.current);
      vinDebounceTimerRef.current = null;
    }

    // Invalidate stale VIN check result if length is incomplete
    if (clean.length < 17) {
      setIsSearchingVin(false);
      setCheckResult((prev) => (prev && prev.mode === 'VIN' ? null : prev));
      return;
    }

    // When 17 characters entered, validate before scheduling debounce auto-search
    if (clean.length === 17) {
      const valResult = validateVinString(clean);
      if (!valResult.valid) {
        setIsSearchingVin(false);
        setCheckResult((prev) => (prev && prev.mode === 'VIN' ? null : prev));
        return;
      }
      setIsSearchingVin(true);
      vinDebounceTimerRef.current = setTimeout(() => {
        vinDebounceTimerRef.current = null;
        setIsSearchingVin(false);
        const result = decodeVinAndCheckRecalls(clean, initialDatabase);
        setCheckResult(result);
      }, 350);
    }
  }, [initialDatabase]);

  // Clean pasted VINs (including hyphens/spaces/Unicode dashes/selection replacement) before maxLength=17 truncates them
  const handleVinPaste = useCallback(
    (e: React.ClipboardEvent<HTMLInputElement>) => {
      const pastedText = e.clipboardData?.getData('text/plain') || e.clipboardData?.getData('text');
      if (!pastedText) return;
      e.preventDefault();
      const input = e.currentTarget;
      const baseValue = input.value ?? vinInputRef.current;
      const start = input.selectionStart ?? baseValue.length;
      const end = input.selectionEnd ?? baseValue.length;
      const combined = baseValue.slice(0, start) + pastedText + baseValue.slice(end);
      handleVinChange(combined);
    },
    [handleVinChange]
  );

  // Handle Mode A lookup
  const handleVinSubmit = useCallback((e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setVinTouched(true);
    setVinBlurred(true);
    setVinSubmitted(true);
    if (vinDebounceTimerRef.current) {
      clearTimeout(vinDebounceTimerRef.current);
      vinDebounceTimerRef.current = null;
    }
    setIsSearchingVin(false);
    const clean = normalizeVinInput(vinInput, 17);
    const result = decodeVinAndCheckRecalls(clean, initialDatabase);
    setCheckResult(result);
    focusResultSection();
  }, [vinInput, initialDatabase, focusResultSection]);

  // Quick 1-click sample VIN handler
  const handleSelectSampleVin = useCallback((sampleVin: string) => {
    const cleanSample = normalizeVinInput(sampleVin, 17);
    if (!cleanSample) return;
    if (vinDebounceTimerRef.current) {
      clearTimeout(vinDebounceTimerRef.current);
      vinDebounceTimerRef.current = null;
    }
    setIsSearchingVin(false);
    setActiveCheckerMode('VIN');
    vinInputRef.current = cleanSample;
    setVinInput(cleanSample);
    setVinTouched(true);
    setVinBlurred(false);
    setVinSubmitted(false);
    const result = decodeVinAndCheckRecalls(cleanSample, initialDatabase);
    setCheckResult(result);
    focusResultSection();
  }, [initialDatabase, focusResultSection]);

  // Handle Mode B lookup
  const handleModelSubmit = useCallback((e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!selectedBrand || !selectedModel) {
      setCheckResult({
        valid: false,
        query: `${selectedBrand || ''} ${selectedModel || ''} ${selectedYear || ''}`.trim(),
        mode: 'MODEL',
        validationError: '제조사와 모델을 모두 선택해 주십시오.',
        recalls: [],
        activeCampaignsCount: 0,
        hasFireRisk: false,
        hasPowerLoss: false,
        overallRiskGrade: 'SAFE',
        timestamp: new Date().toISOString(),
      });
      focusResultSection();
      return;
    }

    const yr = typeof selectedYear === 'number' && Number.isFinite(selectedYear) ? selectedYear : undefined;
    const result = checkRecallsByModel(selectedBrand, selectedModel, yr, initialDatabase);
    setCheckResult(result);
    focusResultSection();
  }, [selectedBrand, selectedModel, selectedYear, initialDatabase, focusResultSection]);

  // Toggle card expansion
  const toggleRecallExpansion = useCallback((id: string) => {
    setExpandedRecallIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  // Pre-indexed battery profiles for stutter-free, Zero-GC search filtering
  const indexedBatteryProfiles = useMemo(
    () =>
      batteryProfiles
        .filter((profile): profile is BatterySafetyProfile => Boolean(profile))
        .map((profile) => {
          const brandStr = typeof profile.brand === 'string' ? profile.brand : '';
          const modelStr = typeof profile.model_name === 'string' ? profile.model_name : '';
          const supplierStr = typeof profile.cell_supplier === 'string' ? profile.cell_supplier : '';
          const chemStr = typeof profile.cell_chemistry === 'string' ? profile.cell_chemistry : '';
          const combinedRaw = `${brandStr} ${modelStr} ${supplierStr} ${chemStr}`.normalize('NFC').toLowerCase();
          return {
            profile,
            supplierLower: supplierStr.normalize('NFC').toLowerCase(),
            combinedRaw,
            combinedNorm: normalizeSearchText(combinedRaw),
          };
        }),
    [batteryProfiles]
  );

  // Filtered Battery Safety Profiles (deferred search with multi-token & special char resilience)
  const filteredBatteryProfiles = useMemo(() => {
    const rawQ = sanitizeText(deferredBatterySearch).trim().normalize('NFC').toLowerCase().slice(0, 100);
    const normQ = normalizeSearchText(rawQ);
    const tokens = rawQ ? rawQ.split(/\s+/).filter(Boolean) : [];
    const normTokens = tokens.map((tok) => normalizeSearchText(tok));
    const supplierFilterLower = selectedSupplierFilter.normalize('NFC').toLowerCase();

    const matched: BatterySafetyProfile[] = [];
    for (const entry of indexedBatteryProfiles) {
      if (selectedSupplierFilter !== 'ALL' && !entry.supplierLower.includes(supplierFilterLower)) {
        continue;
      }
      if (
        selectedFireStatusFilter !== 'ALL' &&
        entry.profile.fire_incident_status !== selectedFireStatusFilter
      ) {
        continue;
      }
      if (rawQ) {
        const rawMatch = entry.combinedRaw.includes(rawQ);
        const normMatch = normQ ? entry.combinedNorm.includes(normQ) : false;
        const tokenMatch =
          tokens.length > 0 &&
          tokens.every(
            (tok, idx) =>
              entry.combinedRaw.includes(tok) ||
              (Boolean(normTokens[idx]) && entry.combinedNorm.includes(normTokens[idx]))
          );
        if (!rawMatch && !normMatch && !tokenMatch) {
          continue;
        }
      }
      matched.push(entry.profile);
    }
    return matched;
  }, [indexedBatteryProfiles, deferredBatterySearch, selectedSupplierFilter, selectedFireStatusFilter]);

  const displayedBatteryProfiles = useMemo(
    () => filteredBatteryProfiles.slice(0, visibleBatteryCount),
    [filteredBatteryProfiles, visibleBatteryCount]
  );

  // Pre-sorted & pre-indexed recalls to avoid O(N log N) re-sorting and regex overhead on every keystroke
  const indexedSortedRecalls = useMemo(() => {
    const sorted = sortRecallsByDate(recalls, 'desc');
    return sorted
      .filter((r): r is OfficialRecallCampaign => Boolean(r))
      .map((recall) => {
        const canonicalBrand = normalizeManufacturer(recall.brand);
        const targetModelStr = typeof recall.target_model === 'string' ? recall.target_model : '';
        const targetModelLower = targetModelStr.normalize('NFC').toLowerCase();
        const campaignNoStr = typeof recall.campaign_no === 'string' ? recall.campaign_no : '';
        const brandStr = typeof recall.brand === 'string' ? recall.brand : '';
        const defectTitleStr = typeof recall.defect_title === 'string' ? recall.defect_title : '';
        const defectDetailStr = typeof recall.defect_detail === 'string' ? recall.defect_detail : '';
        const riskLevelKoStr = typeof recall.risk_level_ko === 'string' ? recall.risk_level_ko : '';
        const remedyTypeKoStr = typeof recall.remedy_type_ko === 'string' ? recall.remedy_type_ko : '';
        const combinedRaw = `${campaignNoStr} ${brandStr} ${targetModelStr} ${defectTitleStr} ${defectDetailStr} ${riskLevelKoStr} ${remedyTypeKoStr}`.normalize('NFC').toLowerCase();
        return {
          recall,
          canonicalBrand,
          brandLower: brandStr.normalize('NFC').toLowerCase(),
          mentionsGenesis:
            canonicalBrand === '현대자동차' &&
            (targetModelLower.includes('제네시스') || targetModelLower.includes('genesis')),
          combinedRaw,
          combinedNorm: normalizeSearchText(combinedRaw),
        };
      });
  }, [recalls]);

  // Filtered Recalls (deferred search with multi-token & special char resilience)
  const filteredRecalls = useMemo(() => {
    const rawQ = sanitizeText(deferredRecallSearch).trim().normalize('NFC').toLowerCase().slice(0, 100);
    const normQ = normalizeSearchText(rawQ);
    const tokens = rawQ ? rawQ.split(/\s+/).filter(Boolean) : [];
    const normTokens = tokens.map((tok) => normalizeSearchText(tok));
    const brandFilterLower = selectedRecallBrandFilter.normalize('NFC').toLowerCase();

    const matched: OfficialRecallCampaign[] = [];
    for (const entry of indexedSortedRecalls) {
      const r = entry.recall;
      if (
        selectedRecallBrandFilter !== 'ALL' &&
        entry.canonicalBrand !== selectedRecallBrandFilter &&
        !entry.brandLower.includes(brandFilterLower) &&
        r.brand !== selectedRecallBrandFilter &&
        !(selectedRecallBrandFilter === '제네시스' && entry.mentionsGenesis)
      ) {
        continue;
      }
      if (selectedRiskFilter !== 'ALL' && r.risk_level !== selectedRiskFilter) {
        continue;
      }
      if (selectedRemedyFilter !== 'ALL' && r.remedy_type !== selectedRemedyFilter) {
        continue;
      }
      if (rawQ) {
        const rawMatch = entry.combinedRaw.includes(rawQ);
        const normMatch = normQ ? entry.combinedNorm.includes(normQ) : false;
        const tokenMatch =
          tokens.length > 0 &&
          tokens.every(
            (tok, idx) =>
              entry.combinedRaw.includes(tok) ||
              (Boolean(normTokens[idx]) && entry.combinedNorm.includes(normTokens[idx]))
          );
        if (!rawMatch && !normMatch && !tokenMatch) {
          continue;
        }
      }
      matched.push(r);
    }
    return matched;
  }, [indexedSortedRecalls, deferredRecallSearch, selectedRecallBrandFilter, selectedRiskFilter, selectedRemedyFilter]);

  const displayedRecalls = useMemo(
    () => filteredRecalls.slice(0, visibleRecallCount),
    [filteredRecalls, visibleRecallCount]
  );

  // Restore focus to the first newly revealed item if pagination buttons unmount after showing all items
  useEffect(() => {
    if (pendingBatteryFocusIdxRef.current === null) return;
    const targetIdx = pendingBatteryFocusIdxRef.current;
    pendingBatteryFocusIdxRef.current = null;
    const targetEl = batteryListContainerRef.current?.querySelector<HTMLElement>(
      `[data-battery-item-idx="${targetIdx}"]`
    );
    targetEl?.focus({ preventScroll: true });
  }, [displayedBatteryProfiles.length, batteryViewMode]);

  useEffect(() => {
    if (pendingRecallFocusIdxRef.current === null) return;
    const targetIdx = pendingRecallFocusIdxRef.current;
    pendingRecallFocusIdxRef.current = null;
    const targetEl = recallListContainerRef.current?.querySelector<HTMLElement>(
      `[data-recall-item-idx="${targetIdx}"]`
    );
    targetEl?.focus({ preventScroll: true });
  }, [displayedRecalls.length, recallViewMode]);

  const handleShowMoreBatteries = useCallback(() => {
    const prevCount = displayedBatteryProfiles.length;
    const nextCount = Math.min(filteredBatteryProfiles.length, visibleBatteryCount + PAGE_SIZE_BATTERIES);
    if (nextCount >= filteredBatteryProfiles.length && prevCount < filteredBatteryProfiles.length) {
      pendingBatteryFocusIdxRef.current = prevCount;
    }
    setVisibleBatteryCount((prev) => prev + PAGE_SIZE_BATTERIES);
  }, [displayedBatteryProfiles.length, filteredBatteryProfiles.length, visibleBatteryCount]);

  const handleShowAllBatteries = useCallback(() => {
    const prevCount = displayedBatteryProfiles.length;
    if (prevCount < filteredBatteryProfiles.length) {
      pendingBatteryFocusIdxRef.current = prevCount;
    }
    setVisibleBatteryCount(filteredBatteryProfiles.length);
  }, [displayedBatteryProfiles.length, filteredBatteryProfiles.length]);

  const handleShowMoreRecalls = useCallback(() => {
    const prevCount = displayedRecalls.length;
    const nextCount = Math.min(filteredRecalls.length, visibleRecallCount + PAGE_SIZE_RECALLS);
    if (nextCount >= filteredRecalls.length && prevCount < filteredRecalls.length) {
      pendingRecallFocusIdxRef.current = prevCount;
    }
    setVisibleRecallCount((prev) => prev + PAGE_SIZE_RECALLS);
  }, [displayedRecalls.length, filteredRecalls.length, visibleRecallCount]);

  const handleShowAllRecalls = useCallback(() => {
    const prevCount = displayedRecalls.length;
    if (prevCount < filteredRecalls.length) {
      pendingRecallFocusIdxRef.current = prevCount;
    }
    setVisibleRecallCount(filteredRecalls.length);
  }, [displayedRecalls.length, filteredRecalls.length]);

  const matchedCheckResultRecalls = useMemo(
    () =>
      Array.isArray(checkResult?.recalls)
        ? checkResult.recalls.filter((c): c is OfficialRecallCampaign => Boolean(c && typeof c === 'object'))
        : EMPTY_RECALLS,
    [checkResult?.recalls]
  );

  // Active VIN error state for accessible form feedback
  // Only display intrusive error alerts when illegal characters (I, O, Q or non-alphanumeric) are entered,
  // when blur occurs on an incomplete VIN, or when submitted.
  const cleanVinNormalized = normalizeVinInput(vinInput);
  const cleanVinLength = cleanVinNormalized.length;
  const hasIllegalVinChars = /[IOQ]/i.test(cleanVinNormalized);
  const hasInvalidNonAlnumChars = cleanVinLength > 0 && /[^A-HJ-NPR-Z0-9]/.test(cleanVinNormalized);
  const showVinError =
    hasIllegalVinChars ||
    hasInvalidNonAlnumChars ||
    (vinSubmitted && !vinValidation.valid) ||
    (vinBlurred && cleanVinLength > 0 && !vinValidation.valid) ||
    (vinTouched && cleanVinLength === 17 && !vinValidation.valid);
  const vinError = showVinError
    ? (hasInvalidNonAlnumChars && !hasIllegalVinChars && cleanVinLength !== 17
        ? '차대번호는 영문 대문자와 숫자(I, O, Q 제외)로만 구성되어야 합니다.'
        : (vinValidation.error || '차대번호(VIN) 17자리를 입력해 주십시오.'))
    : '';

  // Directory filter active checks & accessible reset helpers
  const isBatteryFiltered =
    batterySearch.trim() !== '' || selectedSupplierFilter !== 'ALL' || selectedFireStatusFilter !== 'ALL';

  const handleResetBatteryFilters = useCallback(() => {
    setBatterySearch('');
    setSelectedSupplierFilter('ALL');
    setSelectedFireStatusFilter('ALL');
    document.getElementById('battery-search-input')?.focus();
  }, []);

  const isRecallFiltered =
    recallSearch.trim() !== '' ||
    selectedRecallBrandFilter !== 'ALL' ||
    selectedRiskFilter !== 'ALL' ||
    selectedRemedyFilter !== 'ALL';

  const handleResetRecallFilters = useCallback(() => {
    setRecallSearch('');
    setSelectedRecallBrandFilter('ALL');
    setSelectedRiskFilter('ALL');
    setSelectedRemedyFilter('ALL');
    document.getElementById('recall-catalog-search-input')?.focus();
  }, []);

  const handleModeKeyDown = (e: React.KeyboardEvent, currentMode: 'VIN' | 'MODEL') => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    let nextMode: 'VIN' | 'MODEL' | null = null;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
      e.preventDefault();
      nextMode = currentMode === 'VIN' ? 'MODEL' : 'VIN';
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
      e.preventDefault();
      nextMode = currentMode === 'VIN' ? 'MODEL' : 'VIN';
    } else if (e.key === 'Home') {
      e.preventDefault();
      nextMode = 'VIN';
    } else if (e.key === 'End') {
      e.preventDefault();
      nextMode = 'MODEL';
    }
    if (nextMode && nextMode !== currentMode) {
      cancelPendingVinSearch();
      setActiveCheckerMode(nextMode);
      setCheckResult(null);
      const nextId = nextMode === 'VIN' ? 'vin-checker-tab' : 'model-checker-tab';
      document.getElementById(nextId)?.focus();
    }
  };

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100 font-sans pb-16">
      <Suspense fallback={null}>
        <SearchParamsWatcher
          onSelectBrandModel={handleSelectFromParams}
          onSelectVin={handleSelectVinFromParams}
          initialDatabase={initialDatabase}
          availableBrands={availableBrands}
        />
      </Suspense>

      {/* 1. Header & Live Alert Hero */}
      <header className="border-b border-slate-800 bg-slate-950/80 backdrop-blur-md relative z-30">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
          <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold bg-red-900/60 text-red-200 border border-red-700/50">
                  🚨 대한민국 국토교통부 및 미국 도로교통안전국(NHTSA) 공시 연동
                </span>
                <span className="text-xs text-slate-300">기준: 2026 최신 개정판</span>
              </div>
              <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight text-white flex items-center gap-2.5">
                <span>전기차 공식 리콜 및 배터리 화재 안전 포털 (통합 리콜 현황)</span>
              </h1>
              <p className="text-sm text-slate-300 mt-1 max-w-3xl">
                17자리 차대번호(VIN) 및 차종별 배터리 제조사(파라시스, LG, SK, 삼성, CATL 등), 화재 결함 이력,
                ICCU 동력상실 리콜 및 아파트 지하주차장 충전 가이드를 즉시 확인하십시오.
              </p>
            </div>

            {/* Quick action buttons */}
            <div className="flex flex-wrap items-center gap-2">
              <a
                href={sanitizeSafeUrl('https://www.car.go.kr')}
                target="_blank"
                rel="noopener noreferrer"
                aria-label="대한민국 국토교통부 자동차리콜센터 공식 웹사이트 (새 창에서 열림)"
                className="inline-flex items-center gap-1.5 px-3.5 py-2 min-h-[44px] rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-100 border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
              >
                <svg className="w-4 h-4 text-blue-400" width="16" height="16" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                </svg>
                자동차리콜센터 공식
                <span className="sr-only"> (새 창에서 열림)</span>
              </a>
              <a
                href="#battery-directory"
                className="inline-flex items-center gap-1.5 px-3.5 py-2 min-h-[44px] rounded-lg text-xs font-semibold bg-blue-600/20 hover:bg-blue-600/30 text-blue-300 border border-blue-400 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
              >
                <span aria-hidden="true">🔋</span> 배터리 제조사 공개표
              </a>
            </div>
          </div>

          {/* Key Safety Metrics Grid */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-6">
            <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-3.5 shadow-sm">
              <span className="text-xs text-slate-300 font-medium">분석 리콜 캠페인</span>
              <div className="text-xl sm:text-2xl font-black text-white mt-0.5">
                {Number.isFinite(metadata?.total_campaigns)
                  ? (metadata.total_campaigns === 0 ? 0 : metadata.total_campaigns)
                  : 0}
                <span className="text-xs font-normal text-slate-300 ml-1">건 (정부 공시)</span>
              </div>
            </div>

            <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-3.5 shadow-sm">
              <span className="text-xs text-slate-300 font-medium">국내 출시(KDM) 대상 차량</span>
              <div className="text-xl sm:text-2xl font-black text-amber-400 mt-0.5">
                {Number.isFinite(metadata?.total_affected_vehicles_kdm)
                  ? (metadata.total_affected_vehicles_kdm === 0 ? 0 : metadata.total_affected_vehicles_kdm).toLocaleString('ko-KR')
                  : '0'}
                <span className="text-xs font-normal text-slate-300 ml-1">대</span>
              </div>
            </div>

            <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-3.5 shadow-sm">
              <span className="text-xs text-slate-300 font-medium">긴급 화재 특별주의보</span>
              <div className="text-xl sm:text-2xl font-black text-red-400 mt-0.5">
                {Number.isFinite(metadata?.active_fire_campaigns)
                  ? (metadata.active_fire_campaigns === 0 ? 0 : metadata.active_fire_campaigns)
                  : 0}
                <span className="text-xs font-normal text-slate-300 ml-1">개 차종</span>
              </div>
            </div>

            <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-3.5 shadow-sm">
              <span className="text-xs text-slate-300 font-medium">OTA 무선 조치 지원율</span>
              <div className="text-xl sm:text-2xl font-black text-emerald-400 mt-0.5">
                {Number.isFinite(metadata?.ota_remedy_rate_pct)
                  ? (metadata.ota_remedy_rate_pct === 0 ? 0 : metadata.ota_remedy_rate_pct)
                  : 0}
                <span className="text-xs font-normal text-slate-300 ml-1">% (방문 불필요)</span>
              </div>
            </div>
          </div>
        </div>
      </header>

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-12">
        {/* 2. Dual-Mode Verification Tool */}
        <section aria-labelledby="recall-checker-heading" className="bg-slate-950 border border-slate-800 rounded-2xl p-6 sm:p-8 shadow-xl">
          <div className="max-w-3xl mb-6">
            <h2 id="recall-checker-heading" className="text-xl sm:text-2xl font-bold text-white flex items-center gap-2">
              <svg className="w-6 h-6 text-blue-400" width="24" height="24" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
              </svg>
              <span>차량 결함 및 리콜 즉시 판정기</span>
            </h2>
            <p className="text-sm text-slate-300 mt-1">
              차량등록증의 차대번호 17자리를 입력하거나 제조사·차종을 선택하면 매칭 리콜과 배터리 정보를 즉시 분석합니다.
            </p>
          </div>

          {/* Mode Switcher Tabs */}
          <div role="tablist" aria-label="리콜 조회 방식 선택" className="flex flex-col sm:flex-row border-b border-slate-800 mb-6 gap-1 sm:gap-0">
            <button
              type="button"
              role="tab"
              aria-selected={activeCheckerMode === 'VIN'}
              aria-controls="vin-checker-panel"
              id="vin-checker-tab"
              tabIndex={activeCheckerMode === 'VIN' ? 0 : -1}
              onKeyDown={(e) => handleModeKeyDown(e, 'VIN')}
              onClick={() => {
                if (activeCheckerMode !== 'VIN') {
                  cancelPendingVinSearch();
                  setActiveCheckerMode('VIN');
                  setCheckResult(null);
                }
              }}
              className={`py-3 px-5 min-h-[44px] text-sm font-semibold border-b-2 transition flex items-center justify-center sm:justify-start gap-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
                activeCheckerMode === 'VIN'
                  ? 'border-blue-500 text-blue-400 bg-blue-950/20'
                  : 'border-transparent text-slate-300 hover:text-slate-200'
              }`}
            >
              <svg className="w-4 h-4" width="16" height="16" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M10 20l4-16m4 4l4 4-4 4M6 16l-4-4 4-4" />
              </svg>
              <span>[모드 A] 17자리 차대번호(VIN) 정밀 조회</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeCheckerMode === 'MODEL'}
              aria-controls="model-checker-panel"
              id="model-checker-tab"
              tabIndex={activeCheckerMode === 'MODEL' ? 0 : -1}
              onKeyDown={(e) => handleModeKeyDown(e, 'MODEL')}
              onClick={() => {
                if (activeCheckerMode !== 'MODEL') {
                  cancelPendingVinSearch();
                  setActiveCheckerMode('MODEL');
                  setCheckResult(null);
                }
              }}
              className={`py-3 px-5 min-h-[44px] text-sm font-semibold border-b-2 transition flex items-center justify-center sm:justify-start gap-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
                activeCheckerMode === 'MODEL'
                  ? 'border-blue-500 text-blue-400 bg-blue-950/20'
                  : 'border-transparent text-slate-300 hover:text-slate-200'
              }`}
            >
              <svg className="w-4 h-4" width="16" height="16" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" />
              </svg>
              <span>[모드 B] 제조사 / 차종 / 연식 간편 선택</span>
            </button>
          </div>

          {/* MODE A Form */}
          <div
            id="vin-checker-panel" role="tabpanel" aria-labelledby="vin-checker-tab" tabIndex={0}
            hidden={activeCheckerMode !== 'VIN'}
            className={`${activeCheckerMode !== 'VIN' ? 'hidden ' : ''}focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 rounded-2xl`}
          >
            <form role="search" aria-label="차대번호(VIN) 17자리 기반 리콜 및 배터리 진단 검색" onSubmit={handleVinSubmit} className="space-y-4">
              <div>
                <label htmlFor="vin-input" className="block text-sm font-medium text-slate-200 mb-2">
                  차대번호 17자리 입력 (영문 대문자 및 숫자)
                </label>
                <div className="relative">
                  <input
                    id="vin-input"
                    type="text"
                    maxLength={17}
                    value={vinInput}
                    aria-label="차대번호 17자리 입력 (영문 대문자 및 숫자)"
                    aria-invalid={!!vinError}
                    aria-describedby={vinError ? "vin-error-feedback vin-format-hint" : "vin-format-hint"}
                    onBlur={() => setVinBlurred(true)}
                    onChange={(e) => handleVinChange(e.target.value)}
                    onPaste={handleVinPaste}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape' && vinInput) {
                        e.stopPropagation();
                        cancelPendingVinSearch();
                        vinInputRef.current = '';
                        setVinInput('');
                        setVinTouched(false);
                        setVinBlurred(false);
                        setVinSubmitted(false);
                        setCheckResult(null);
                      }
                    }}
                    placeholder="예: KM8KN4AE4NU123456 또는 W1K295112PF123456"
                    autoComplete="off"
                    spellCheck={false}
                    autoCapitalize="characters"
                    className={`w-full bg-slate-900 border rounded-xl px-4 py-3.5 min-h-[44px] text-base pr-20 font-mono tracking-wider text-white placeholder-slate-400 focus:outline-none focus:ring-2 focus-visible:ring-2 transition ${
                      vinError
                        ? 'border-red-500 focus:ring-red-500/50 focus-visible:ring-red-500/50'
                        : 'border-slate-500 focus:ring-blue-500/50 focus-visible:ring-blue-500/50 focus:border-blue-500'
                    }`}
                  />
                  <p id="vin-format-hint" className="sr-only">영문 대문자와 숫자로 구성된 17자리 차량 식별 번호 (I, O, Q 제외)</p>
                  <div className="absolute inset-y-0 right-3 flex items-center gap-2 pointer-events-none">
                    <span role="status" aria-live="polite" className="inline-flex items-center gap-1 text-xs text-blue-400">
                      {isSearchingVin && (
                        <>
                          <svg className="animate-spin h-3.5 w-3.5 text-blue-400 motion-reduce:hidden" width="14" height="14" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z"></path>
                          </svg>
                          <span className="sr-only">차대번호 분석 중...</span>
                        </>
                      )}
                    </span>
                    <span className="text-xs font-mono text-slate-300">
                      <span className="sr-only">
                        현재 입력된 자리수: {cleanVinLength} / 17
                      </span>
                      <span aria-hidden="true">
                        {cleanVinLength}/17
                      </span>
                    </span>
                  </div>
                </div>

                {/* Realtime validation feedback */}
                {vinError ? (
                  <p id="vin-error-feedback" role="alert" aria-live="assertive" className="mt-2 text-xs text-red-400 flex items-center gap-1.5 font-medium">
                    <svg className="w-4 h-4 flex-shrink-0 text-red-400" width="16" height="16" fill="currentColor" viewBox="0 0 20 20" aria-hidden="true" focusable="false">
                      <path fillRule="evenodd" d="M18 10a8 8 0 11-16 0 8 8 0 0116 0zm-7 4a1 1 0 11-2 0 1 1 0 012 0zm-1-9a1 1 0 00-1 1v4a1 1 0 102 0V6a1 1 0 00-1-1z" clipRule="evenodd" />
                    </svg>
                    {vinError}
                  </p>
                ) : vinValidation.valid ? (
                  <p id="vin-success-feedback" role="status" aria-live="polite" className="mt-2 text-xs text-emerald-400 flex items-center gap-1.5 font-medium">
                    <svg className="w-4 h-4 flex-shrink-0 text-emerald-400" width="16" height="16" fill="currentColor" viewBox="0 0 20 20" aria-hidden="true" focusable="false">
                      <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
                    </svg>
                    유효한 ISO 3779 17자리 차대번호 형식입니다.
                    {vinChecksum?.isValidCheckDigit && (
                      <span className="ml-1 text-emerald-300 font-semibold">(북미/ISO 9번째 체크섬 일치)</span>
                    )}
                  </p>
                ) : cleanVinLength > 0 ? (
                  <p id="vin-counter-hint" className="mt-2 text-xs text-slate-300 flex items-center gap-1.5 font-medium">
                    <span>
                      <span aria-hidden="true">ℹ️</span> 차대번호 17자리 중 {cleanVinLength}자리 입력 중 (남은 자리: {17 - cleanVinLength}자리)
                    </span>
                  </p>
                ) : null}
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center gap-3 pt-2">
                <button
                  type="submit"
                  aria-busy={isSearchingVin}
                  aria-label="차대번호로 리콜 및 배터리 진단"
                  className="w-full sm:w-auto px-6 py-3 min-h-[44px] rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-semibold text-sm transition shadow-lg flex items-center justify-center gap-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950"
                >
                  <svg className="w-4 h-4" width="16" height="16" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                  </svg>
                  차대번호로 리콜 및 배터리 진단
                </button>

                <button
                  type="button"
                  aria-label="차대번호 입력 초기화"
                  onClick={() => {
                    cancelPendingVinSearch();
                    vinInputRef.current = '';
                    setVinInput('');
                    setVinTouched(false);
                    setVinBlurred(false);
                    setVinSubmitted(false);
                    setCheckResult(null);
                    document.getElementById('vin-input')?.focus();
                  }}
                  className="px-4 py-3 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-500 text-sm font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                >
                  초기화
                </button>
              </div>
            </form>

            {/* 1-Click Sample VIN Quick Selector Buttons */}
            {sampleVinPrefixes.length > 0 && (
              <div className="mt-6 pt-6 border-t border-slate-800/80">
                <div className="flex flex-wrap items-center justify-between gap-1 mb-3">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                    💡 차대번호가 기억나지 않으시나요? 예시 차대번호 1초 선택:
                  </span>
                  <span className="text-[11px] text-slate-300">실제 KDM 출고 규격</span>
                </div>
                <div role="group" aria-label="실제 KDM 출고 규격 예시 차대번호 빠른 선택 목록" className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
                  {sampleVinPrefixes.map((item, idx) => {
                    const normalizedSample = normalizeVinInput(item.sample_full_vin, 17);
                    const isSampleSelected = Boolean(normalizedSample) && vinInput === normalizedSample;
                    const displayModelName = item.model_name || '차종 미상';
                    const displayBrand = item.brand || '제조사 미상';
                    const displayPrefix = `${item.prefix}...`;
                    return (
                      <button
                        key={item.sample_full_vin || `${item.prefix}-${idx}`}
                        type="button"
                        aria-pressed={isSampleSelected}
                        aria-label={`${displayModelName} ${displayBrand} ${displayPrefix} 샘플 차대번호(${item.sample_full_vin || '미등록'}) 자동 입력`}
                        onClick={() => item.sample_full_vin && handleSelectSampleVin(item.sample_full_vin)}
                        className={`p-2.5 rounded-lg border text-left transition group focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 min-h-[44px] ${
                          isSampleSelected
                            ? 'bg-blue-950/60 border-blue-500 ring-1 ring-blue-500'
                            : 'bg-slate-900 hover:bg-blue-900/40 border-slate-500 hover:border-blue-700'
                        }`}
                      >
                        <span className="block text-xs font-bold text-white group-hover:text-blue-300 truncate">
                          {displayModelName}
                        </span>
                        <span className="block text-[10px] text-slate-300 truncate mt-0.5">
                          {displayBrand}
                        </span>
                        <span className="block text-[10px] font-mono text-blue-300 truncate mt-1">
                          {displayPrefix}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* MODE B Form */}
          <div
            id="model-checker-panel" role="tabpanel" aria-labelledby="model-checker-tab" tabIndex={0}
            hidden={activeCheckerMode !== 'MODEL'}
            className={`${activeCheckerMode !== 'MODEL' ? 'hidden ' : ''}focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 rounded-2xl`}
          >
            <form role="search" aria-label="제조사 및 차종 선택 기반 리콜 및 배터리 진단 검색" onSubmit={handleModelSubmit} className="space-y-4">
              <fieldset className="grid grid-cols-1 sm:grid-cols-3 gap-4 border-0 p-0 m-0">
                <legend className="sr-only">제조사, 모델, 생산 연식 선택 필터</legend>
                {/* Brand */}
                <div>
                  <label htmlFor="brand-select" className="block text-xs font-semibold text-slate-300 uppercase mb-2">
                    1. 제조사 선택
                  </label>
                  <select
                      id="brand-select"
                    aria-label="1. 제조사 선택"
                    value={selectedBrand}
                    onChange={(e) => {
                      const newBrand = e.target.value;
                      setSelectedBrand(newBrand);
                      const models = getModelsForBrand(newBrand, initialDatabase);
                      setSelectedModel(models[0] || '');
                    }}
                    className="w-full bg-slate-900 border border-slate-500 rounded-xl px-3 py-3 text-sm text-white min-h-[44px] focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950"
                  >
                    {availableBrands.length === 0 ? (
                      <option value="">등록된 제조사 없음</option>
                    ) : (
                      availableBrands.map((b) => (
                        <option key={b} value={b}>
                          {b}
                        </option>
                      ))
                    )}
                  </select>
                </div>

                {/* Model */}
                <div>
                  <label htmlFor="model-select" className="block text-xs font-semibold text-slate-300 uppercase mb-2">
                    2. 모델 선택
                  </label>
                  <select
                    id="model-select"
                    aria-label="2. 모델 선택"
                    value={selectedModel}
                    onChange={(e) => setSelectedModel(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-500 rounded-xl px-3 py-3 text-sm text-white min-h-[44px] focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950"
                  >
                    {availableModels.length === 0 ? (
                      <option value="">등록된 모델 없음</option>
                    ) : (
                      availableModels.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))
                    )}
                  </select>
                </div>

                {/* Production Year */}
                <div>
                  <label htmlFor="year-select" className="block text-xs font-semibold text-slate-300 uppercase mb-2">
                    3. 생산 연식 선택
                  </label>
                  <select
                    id="year-select"
                    aria-label="3. 생산 연식 선택"
                    value={selectedYear}
                    onChange={(e) => {
                      if (!e.target.value) {
                        setSelectedYear('');
                        return;
                      }
                      const parsed = Number(e.target.value);
                      setSelectedYear(Number.isFinite(parsed) ? parsed : '');
                    }}
                    className="w-full bg-slate-900 border border-slate-500 rounded-xl px-3 py-3 text-sm text-white min-h-[44px] focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950"
                  >
                    <option value="">전체 연식 확인</option>
                    {MODEL_YEAR_OPTIONS.map((yr) => (
                      <option key={yr} value={yr}>
                        {yr}년식
                      </option>
                    ))}
                  </select>
                </div>
              </fieldset>

              <div className="pt-2">
                <button
                  type="submit"
                  aria-label="선택 차종 결함 및 리콜 진단"
                  className="w-full sm:w-auto px-6 py-3 min-h-[44px] rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-semibold text-sm transition shadow-lg flex items-center justify-center gap-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950"
                >
                  <svg className="w-4 h-4" width="16" height="16" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2" />
                  </svg>
                  선택 차종 결함 및 리콜 진단
                </button>
              </div>
            </form>
          </div>
        </section>

        {/* 3. Live Search Result Display (permanently mounted aria-live container for reliable SR announcements) */}
        <div className="space-y-6">
          <section
            id="search-result-section"
            tabIndex={-1}
            aria-live="polite"
            aria-atomic="true"
            aria-labelledby="search-result-heading"
            style={checkResult ? { scrollMarginTop: 'calc(var(--header-height, 68px) + 1rem)' } : undefined}
            className={checkResult ? 'space-y-6 scroll-mt-24 focus:outline-none' : 'sr-only'}
          >
            {!checkResult ? (
              <h2 id="search-result-heading" className="sr-only">
                차대번호 및 차종 리콜 진단 결과
              </h2>
            ) : !checkResult.valid ? (
                <div
                  className="rounded-2xl p-6 sm:p-8 shadow-2xl border border-red-700 bg-gradient-to-br from-red-950 via-red-900 to-slate-950 text-white space-y-4"
                >
                  <div className="flex items-start gap-4">
                    <div className="p-3 rounded-xl bg-black/40 text-2xl flex-shrink-0" aria-hidden="true">
                      ⚠️
                    </div>
                    <div className="space-y-2 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-extrabold uppercase tracking-wider px-2 py-0.5 rounded bg-red-950 text-red-200 border border-red-700">
                          {checkResult.mode === 'MODEL' ? '차종 선택 검증 안내' : '차대번호(VIN) 유효성 검증 실패'}
                        </span>
                        <span className="text-xs text-slate-300 break-all">
                          입력값: <span className="font-mono text-amber-300 font-bold">{checkResult.query || '(선택 없음)'}</span>
                        </span>
                      </div>

                      <h2 id="search-result-heading" className="text-xl sm:text-2xl font-black text-white">
                        {checkResult.mode === 'MODEL'
                          ? '차종 선택 정보 확인 안내'
                          : '차대번호 표준 규격(ISO 3779) 불일치 안내'}
                      </h2>

                      <p className="text-sm text-red-200 leading-relaxed font-medium">
                        {checkResult.validationError ||
                          (checkResult.mode === 'MODEL'
                            ? '제조사 및 모델명을 올바르게 선택해 주십시오.'
                            : '입력하신 차대번호가 국제 표준 17자리 형식과 일치하지 않습니다.')}
                      </p>

                      <div className="pt-2 text-xs text-slate-300 space-y-1 bg-black/40 p-4 rounded-xl border border-red-800/60">
                        <p className="font-semibold text-amber-300 flex items-center gap-1.5">
                          <span aria-hidden="true">💡</span>{' '}
                          {checkResult.mode === 'MODEL' ? '차종 선택 요령:' : '올바른 차대번호 확인 및 입력 요령:'}
                        </p>
                        {checkResult.mode === 'MODEL' ? (
                          <ul className="list-disc list-inside space-y-1 text-slate-300 pt-1">
                            <li>위 드롭다운에서 조회하실 <strong>제조사</strong>(예: 현대자동차, 기아, 테슬라 등)를 먼저 선택하십시오.</li>
                            <li>이후 해당 제조사의 <strong>상세 모델</strong>(예: 아이오닉 5, EV6 등)을 선택해 주십시오.</li>
                            <li>필요한 경우 특정 생산 연식을 지정하여 정밀 진단할 수 있습니다.</li>
                          </ul>
                        ) : (
                          <ul className="list-disc list-inside space-y-1 text-slate-300 pt-1">
                            <li>자동차등록증(차량등록증) 5번 항목 [차대번호] 17자리를 확인해 주십시오.</li>
                            <li>차량 운전석 전면 유리창 하단 또는 운전석 B필러 도어 스티커에서도 확인 가능합니다.</li>
                            <li>국제 규격상 숫자 1, 0과의 혼동을 막기 위해 <strong>I(아이), O(오), Q(큐)</strong>는 사용되지 않습니다.</li>
                          </ul>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              ) : (
                /* Overall Risk Banner */
                <div
                  className={`rounded-2xl p-6 shadow-2xl border ${
                    checkResult.overallRiskGrade === 'CRITICAL'
                      ? 'bg-gradient-to-br from-red-950 via-red-900 to-slate-950 border-red-700 text-white'
                      : checkResult.overallRiskGrade === 'WARNING'
                      ? 'bg-gradient-to-br from-amber-950 via-amber-900 to-slate-950 border-amber-700 text-white'
                      : 'bg-gradient-to-br from-emerald-950 via-emerald-900 to-slate-950 border-emerald-700 text-white'
                  }`}
                >
                  <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                    <div className="flex items-start gap-4">
                      <div className="p-3 rounded-xl bg-black/40 text-2xl flex-shrink-0" aria-hidden="true">
                        {checkResult.overallRiskGrade === 'CRITICAL'
                          ? '🚨'
                          : checkResult.overallRiskGrade === 'WARNING'
                          ? '⚠️'
                          : '✅'}
                      </div>
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-extrabold uppercase tracking-wider px-2 py-0.5 rounded bg-black/50">
                            {checkResult.overallRiskGrade === 'CRITICAL'
                              ? '긴급 안전 주의보 발령'
                              : checkResult.overallRiskGrade === 'WARNING'
                              ? '안전 리콜 조치 권고'
                              : '안전 검증 완료'}
                          </span>
                          <span className="text-xs text-slate-300">
                            조회 일시:{' '}
                            <ClientTimestamp
                              isoString={checkResult.timestamp}
                              fallback="최근"
                              options={{ year: 'numeric', month: 'numeric', day: 'numeric' }}
                            />
                          </span>
                        </div>

                        <h2 id="search-result-heading" className="text-xl sm:text-2xl font-black mt-1">
                          {checkResult.decodedBrand || '미확인 브랜드'} {checkResult.decodedModel?.trim() ? checkResult.decodedModel : '미확인 모델'}{' '}
                          {typeof checkResult.decodedYear === 'number' && Number.isFinite(checkResult.decodedYear) && checkResult.decodedYear > 0
                            ? `${checkResult.decodedYear}년식`
                            : ''} 판정 결과
                        </h2>

                        <p className="text-sm text-slate-200 mt-1 max-w-3xl leading-relaxed">
                          {checkResult.mode === 'VIN' && !checkResult.decodedModel && (
                            <span className="block text-amber-300 text-xs font-semibold mb-1">
                              {checkResult.decodedBrand === '기타/미확인 브랜드'
                                ? 'ℹ️ 차대번호(VIN) 형식은 유효하나 등록된 데이터베이스에 매핑된 제조사 및 세부 모델 정보가 없습니다.'
                                : 'ℹ️ 차대번호(VIN) 기준 제조사는 식별되었으나 세부 모델 정보가 데이터베이스에 매핑되지 않았습니다.'}
                            </span>
                          )}
                          {checkResult.mode === 'MODEL' &&
                            checkResult.decodedModel &&
                            (!checkResult.decodedBrand ||
                              !availableBrands.includes(checkResult.decodedBrand) ||
                              !getModelsForBrand(checkResult.decodedBrand, initialDatabase).includes(
                                checkResult.decodedModel
                              )) && (
                              <span className="block text-sky-200 text-xs font-semibold mb-1">
                                ℹ️ 조회하신 차종({checkResult.decodedModel})은 리콜·배터리 데이터베이스에 등록된 결함 이력이 없는 미등록(0건) 차종입니다.
                              </span>
                            )}
                          {checkResult.hasFireRisk
                            ? '배터리 열폭주 화재 위험 또는 정부 특별 안전점검 대상 모델입니다. 즉시 완충 한도 설정 및 공식 서비스센터 점검을 완료하십시오.'
                            : checkResult.hasPowerLoss
                            ? '통합충전제어장치(ICCU) 파손 또는 주행 중 동력 상실 결함 관련 공식 리콜이 발령되어 있습니다. 센터 방문 무상 소프트웨어 업데이트가 필요합니다.'
                            : matchedCheckResultRecalls.length > 0
                            ? `총 ${matchedCheckResultRecalls.length}건의 안전 리콜 및 무상수리 캠페인이 확인되었습니다.`
                            : '현재 정부 국토교통부 및 해외 규제당국에 등록된 긴급 안전 리콜 대상이 확인되지 않았습니다.'}
                        </p>
                      </div>
                    </div>

                    <div className="flex flex-row md:flex-col items-end justify-between md:justify-center border-t md:border-t-0 md:border-l border-white/10 pt-3 md:pt-0 md:pl-6 gap-2">
                      <div className="text-right">
                        <span className="text-xs text-slate-300">매칭 리콜</span>
                        <div className="text-2xl font-black">{matchedCheckResultRecalls.length}건</div>
                      </div>
                      {checkResult.decodedCountry && (
                        <span className="text-xs px-2 py-1 rounded bg-black/40 text-slate-300">
                          제조국: {checkResult.decodedCountry}
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              )}
          </section>

          {/* Interactive & detailed search result cards kept outside the aria-live region */}
          {checkResult?.valid && (
              <div className="space-y-6">

                {/* Battery Safety Profile Card & Underground Parking Advisory */}
                {checkResult.batteryProfile && (
                  <div className="bg-slate-950 border border-slate-800 rounded-2xl p-6 sm:p-7 shadow-lg space-y-4">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-4 border-b border-slate-800 gap-2">
                      <div>
                        <span className="text-xs font-semibold text-blue-400 uppercase tracking-wider">
                          배터리 공급사 및 셀 상세 정보
                        </span>
                        <h3 className="text-lg font-bold text-white mt-0.5">
                          {checkResult.batteryProfile.model_name} 배터리 안전 제원
                        </h3>
                      </div>
                      <div className="flex items-center gap-2">
                        <span
                          className={`text-xs px-3 py-1 rounded-full font-bold border ${
                            checkResult.batteryProfile.fire_incident_status === 'CRITICAL_MONITORING'
                              ? 'bg-red-950/80 text-rose-200 border-red-700'
                              : checkResult.batteryProfile.fire_incident_status === 'RECALLED_RESOLVED'
                              ? 'bg-amber-950/80 text-amber-200 border-amber-700'
                              : 'bg-emerald-950/80 text-emerald-200 border-emerald-700'
                          }`}
                        >
                          {checkResult.batteryProfile.fire_incident_status_ko || '모니터링 대상'}
                        </span>
                        <span className="text-xs px-3 py-1 rounded-full font-bold bg-blue-950 text-blue-200 border border-blue-700">
                          완충 권장 한도: {clampSocLimitPercent(checkResult.batteryProfile.recommended_soc_limit)}%
                        </span>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-sm">
                      <div className="bg-slate-900/90 rounded-xl p-4 border border-slate-800 space-y-2">
                        <div className="flex justify-between">
                          <span className="text-slate-300">배터리 셀 제조사:</span>
                          <span className="font-bold text-white">{checkResult.batteryProfile.cell_supplier || '정보 없음'}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-300">배터리 셀 화학(Chemistry):</span>
                          <span className="font-medium text-slate-200">{checkResult.batteryProfile.cell_chemistry || '정보 없음'}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-300">적용 생산 기간:</span>
                          <span className="font-mono text-slate-300">{checkResult.batteryProfile.years || '전체 연식'}</span>
                        </div>
                        <div className="pt-2 border-t border-slate-800/80 text-xs text-slate-300">
                          <span className="font-semibold text-blue-400">BMS 안전 보호 기술:</span>{' '}
                          {checkResult.batteryProfile.bms_safety_features || 'BMS 안전 제어 시스템 탑재'}
                        </div>
                      </div>

                      <div className="bg-amber-950/30 border border-amber-800/50 rounded-xl p-4 space-y-2">
                        <div className="flex items-center gap-2 text-amber-300 font-bold text-xs">
                          <svg className="w-4 h-4 text-amber-400 flex-shrink-0" width="16" height="16" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                          </svg>
                          <span aria-hidden="true">🏢</span> 아파트 지하주차장 이용 및 충전 가이드
                        </div>
                        <p className="text-xs text-slate-200 leading-relaxed font-medium">
                          {checkResult.batteryProfile.underground_parking_advisory || '아파트 관리사무소 화재 예방 수칙 준수 권장'}
                        </p>
                        <div className="pt-2 text-[11px] text-amber-300">
                          * 아파트 관리사무소 화재 예방 수칙 및 국토교통부 권고 기준 준수 권장.
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {/* VIN Empty Battery Info note */}
                {checkResult.mode === 'VIN' && !checkResult.batteryProfile && (
                  <div className="bg-slate-950 border border-slate-800 rounded-2xl p-5 text-sm space-y-2">
                    <div className="flex items-center gap-2 text-blue-400 font-semibold text-xs">
                      <span aria-hidden="true">🔋</span>
                      <span>배터리 실명제 공시 안내</span>
                    </div>
                    <p className="text-xs text-slate-300 leading-relaxed">
                      {checkResult.decodedBrand === '기타/미확인 브랜드'
                        ? '입력하신 차대번호의 제조사 코드(WMI)가 국내 주요 전기차 데이터베이스에 등록되어 있지 않습니다. 하단의 [배터리 제조사 공개표]에서 차종명으로 직접 검색하시거나 자동차등록증의 제원표를 확인해 주십시오.'
                        : `차대번호 기준 제조사(${checkResult.decodedBrand || '해당 제조사'})는 식별되었으나, 본 세부 트림의 배터리 셀 제조사 정보는 하단의 [배터리 제조사 공개표]에서 차종명으로 직접 검색하시거나 차량등록증의 제원표를 확인해 주십시오.`}
                    </p>
                  </div>
                )}

                {/* Matched Recall Campaign Cards */}
                <div className="space-y-4">
                  <h3 className="text-lg font-bold text-white flex items-center gap-2">
                    <span>해당 차종 대상 정부 공시 리콜 세부 내역 ({matchedCheckResultRecalls.length}건)</span>
                  </h3>

                  {matchedCheckResultRecalls.length === 0 ? (
                    <div className="bg-slate-950 border border-emerald-900/50 rounded-2xl p-8 text-center space-y-3">
                      <div className="inline-flex items-center justify-center w-12 h-12 rounded-full bg-emerald-950/80 border border-emerald-700/60 text-2xl text-emerald-300 mx-auto" aria-hidden="true">
                        ✓
                      </div>
                      <div className="space-y-1">
                        <p className="text-base font-bold text-emerald-300">
                          조회된 차종 조건에 등록된 공식 안전 리콜이 없습니다
                        </p>
                        <p className="text-xs text-slate-300 max-w-xl mx-auto leading-relaxed">
                          대한민국 국토교통부(MOLIT) 및 미국 NHTSA 공시 데이터베이스 대조 결과, 현재 발령된 긴급 안전 리콜 또는 시정명령 캠페인이 없습니다.
                        </p>
                      </div>
                      <div className="pt-2 flex flex-wrap items-center justify-center gap-3 text-xs">
                        <span className="text-slate-300">
                          * 정기적인 무선 소프트웨어(OTA) 업데이트 및 제조사 공식 서비스센터 정기점검을 권장합니다.
                        </span>
                        <a
                          href={sanitizeSafeUrl('https://www.car.go.kr')}
                          target="_blank"
                          rel="noopener noreferrer"
                          aria-label="대한민국 국토교통부 자동차리콜센터(car.go.kr) 실시간 1:1 확인 (새 창에서 열림)"
                          className="inline-flex items-center gap-1.5 px-3.5 py-2 min-h-[44px] rounded-lg text-xs font-semibold bg-slate-900 hover:bg-slate-800 text-blue-300 border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                        >
                          <span>자동차리콜센터(car.go.kr) 실시간 1:1 확인</span>
                          <svg className="w-3.5 h-3.5" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                          </svg>
                          <span className="sr-only"> (새 창에서 열림)</span>
                        </a>
                      </div>
                    </div>
                  ) : (
                    matchedCheckResultRecalls.map((campaign, idx) => (
                      <RecallCard
                        key={campaign.id || `${campaign.campaign_no}-${idx}`}
                        campaign={campaign}
                        isExpanded={expandedRecallIds.has(campaign.id)}
                        toggleRecallExpansion={toggleRecallExpansion}
                        panelIdPrefix="campaign-search-detail-"
                      />
                    ))
                  )}
                </div>
              </div>
          )}
        </div>

        {/* 4. Battery Safety Directory (공개 배터리 제조사 및 지하주차장 안전 가이드) */}
        <section
          id="battery-directory"
          aria-labelledby="battery-directory-heading"
          style={{ scrollMarginTop: 'calc(var(--header-height, 68px) + 1rem)' }}
          className="bg-slate-950 border border-slate-800 rounded-2xl p-6 sm:p-8 shadow-xl space-y-6 scroll-mt-24 md:scroll-mt-36"
        >
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <span className="text-xs font-semibold px-2 py-0.5 rounded bg-blue-950 text-blue-200 border border-blue-700">
                  전기차 차종별 배터리 실명제 공시 대장
                </span>
                <span
                  role="status"
                  aria-live="polite"
                  aria-atomic="true"
                  className="text-xs text-slate-300"
                >
                  {batterySearch.trim() || isBatteryFiltered
                    ? `검색 결과: ${filteredBatteryProfiles.length}개 차종 (전체 ${batteryProfiles.length}개)`
                    : `총 ${batteryProfiles.length}개 차종`}
                </span>
                <span role="status" aria-live="polite" aria-atomic="true" className="sr-only">
                  {visibleBatteryCount > PAGE_SIZE_BATTERIES && filteredBatteryProfiles.length > 0
                    ? `배터리 목록 확장됨: ${filteredBatteryProfiles.length}개 중 ${displayedBatteryProfiles.length}개 표시 중`
                    : ''}
                </span>
              </div>
              <h2 id="battery-directory-heading" className="text-xl sm:text-2xl font-bold text-white">
                🔋 전기차 배터리 제조사 및 지하주차장 안전 가이드
              </h2>
              <p className="text-sm text-slate-300 mt-0.5">
                국내 판매 주요 전기차의 실제 탑재 배터리 셀 제조사(파라시스, LG, SK, 삼성, CATL, BYD) 및 화재 모니터링 상태를 검색하십시오.
              </p>
            </div>

            {/* View Switcher & Search Input */}
            <div className="flex flex-wrap items-center gap-3">
              <div role="group" aria-label="배터리 제원 보기 방식 선택" className="flex items-center gap-1 bg-slate-900 p-1 rounded-xl border border-slate-800">
                <button
                  type="button"
                  aria-label="배터리 제원 카드형 보기"
                  aria-pressed={batteryViewMode === 'card'}
                  onClick={() => setBatteryViewMode('card')}
                  className={`px-3 py-1.5 min-h-[44px] rounded-lg text-xs font-semibold transition inline-flex items-center gap-1.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
                    batteryViewMode === 'card'
                      ? 'bg-blue-600 text-white font-bold'
                      : 'text-slate-300 hover:text-white'
                  }`}
                >
                  <span aria-hidden="true">⊞</span> 카드형
                </button>
                <button
                  type="button"
                  aria-label="배터리 제원 테이블형 보기"
                  aria-pressed={batteryViewMode === 'table'}
                  onClick={() => setBatteryViewMode('table')}
                  className={`px-3 py-1.5 min-h-[44px] rounded-lg text-xs font-semibold transition inline-flex items-center gap-1.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
                    batteryViewMode === 'table'
                      ? 'bg-blue-600 text-white font-bold'
                      : 'text-slate-300 hover:text-white'
                  }`}
                >
                  <span aria-hidden="true">☰</span> 테이블형
                </button>
              </div>

              {/* Search Input */}
              <form role="search" aria-label="배터리 제조사 및 모델 검색" onSubmit={(e) => e.preventDefault()} className="w-full sm:w-64 md:w-72 relative">
                <label htmlFor="battery-search-input" className="sr-only">배터리 제조사 및 모델 검색</label>
                <input
                  id="battery-search-input"
                  type="search"
                  maxLength={100}
                  value={batterySearch}
                  onChange={(e) => setBatterySearch(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape' && batterySearch) {
                      e.stopPropagation();
                      setBatterySearch('');
                    }
                  }}
                  aria-label="배터리 제조사 및 모델 검색"
                  placeholder="모델명, 제조사, 배터리명 검색..."
                  className={`w-full bg-slate-900 border border-slate-500 rounded-xl px-3.5 py-2.5 min-h-[44px] text-sm text-white placeholder-slate-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 ${batterySearch ? 'pr-11' : ''}`}
                />
                {batterySearch && (
                  <button
                    type="button"
                    aria-label="배터리 검색어 지우기"
                    onClick={() => {
                      setBatterySearch('');
                      document.getElementById('battery-search-input')?.focus();
                    }}
                    className="absolute inset-y-0 right-0 flex items-center justify-center min-h-[44px] min-w-[44px] text-slate-300 hover:text-white rounded-r-xl focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                  >
                    <span aria-hidden="true">×</span>
                  </button>
                )}
              </form>
            </div>
          </div>

          {/* Filter Chips: Suppliers & Status */}
          <div role="group" aria-label="배터리 셀 제조사 필터" className="flex flex-wrap items-center gap-2 pt-1 border-t border-slate-800">
            <span className="text-xs font-semibold text-slate-300 mr-2">제조사 필터:</span>
            {supplierFilters.map((s) => (
              <button
                key={s.key}
                type="button"
                onClick={() => setSelectedSupplierFilter(s.key)}
                aria-pressed={selectedSupplierFilter === s.key}
                aria-label={s.key === 'ALL' ? '배터리 셀 제조사 전체 보기' : `배터리 셀 제조사 ${s.label} 필터`}
                className={`px-3 py-1.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-lg text-xs font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
                  selectedSupplierFilter === s.key
                    ? 'bg-blue-600 text-white font-bold'
                    : 'bg-slate-900 text-slate-300 hover:bg-slate-800 border border-slate-500'
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>

          <div role="group" aria-label="화재 리스크 상태별 필터" className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-slate-300 mr-2">화재 리스크 상태:</span>
            {FIRE_STATUS_FILTERS.map((f) => (
              <button
                key={f.key}
                type="button"
                onClick={() => setSelectedFireStatusFilter(f.key)}
                aria-pressed={selectedFireStatusFilter === f.key}
                aria-label={f.key === 'ALL' ? '화재 리스크 상태 전체 보기' : `화재 리스크 ${f.label} 필터`}
                className={`px-3 py-1.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-lg text-xs font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
                  selectedFireStatusFilter === f.key
                    ? 'bg-blue-600 text-white font-bold'
                    : 'bg-slate-900 text-slate-300 hover:bg-slate-800 border border-slate-500'
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>

          {/* Cards Grid */}
          <div ref={batteryListContainerRef} className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 pt-2">
            {filteredBatteryProfiles.length === 0 ? (
              <div className="col-span-full bg-slate-950/80 border border-slate-800 rounded-2xl p-8 text-center text-slate-300">
                <span className="text-3xl block mb-2" aria-hidden="true">🔋</span>
                <p className="text-base font-semibold text-slate-200">
                  {batteryProfiles.length === 0
                    ? '데이터베이스에 등록된 배터리 제원 정보가 없습니다'
                    : '조건에 일치하는 배터리 제조사 정보가 없습니다'}
                </p>
                <p className="text-xs text-slate-300 mt-1">
                  {batteryProfiles.length === 0
                    ? '공식 제원 데이터베이스 동기화 상태를 확인해 주십시오.'
                    : '검색어 또는 배터리 공급사/모니터링 필터를 변경해 보세요.'}
                </p>
                {isBatteryFiltered && (
                  <button
                    type="button"
                    aria-label="배터리 필터 및 검색 초기화"
                    className="mt-3 px-3.5 py-2 min-h-[44px] inline-flex items-center text-xs font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    onClick={handleResetBatteryFilters}
                  >
                    필터 및 검색 초기화
                  </button>
                )}
              </div>
            ) : batteryViewMode === 'table' ? (
              <div className="col-span-full space-y-4">
                <BatterySafetyTableView profiles={displayedBatteryProfiles} />
                {filteredBatteryProfiles.length > visibleBatteryCount && (
                  <div className="pt-4 flex flex-col sm:flex-row items-center justify-center gap-3">
                    <button
                      type="button"
                      onClick={handleShowMoreBatteries}
                      aria-label={`배터리 차종 더보기 (+${Math.min(PAGE_SIZE_BATTERIES, filteredBatteryProfiles.length - visibleBatteryCount)}개) — 현재 ${displayedBatteryProfiles.length}개 / 전체 ${filteredBatteryProfiles.length}개`}
                      className="px-5 py-2.5 min-h-[44px] rounded-xl text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-blue-300 border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    >
                      더보기 (+{Math.min(PAGE_SIZE_BATTERIES, filteredBatteryProfiles.length - visibleBatteryCount)}개)
                    </button>
                    <button
                      type="button"
                      onClick={handleShowAllBatteries}
                      aria-label={`배터리 차종 전체 보기 (${filteredBatteryProfiles.length}개 차종)`}
                      className="px-4 py-2.5 min-h-[44px] rounded-xl text-xs font-medium text-slate-300 hover:text-slate-200 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    >
                      전체 보기 ({filteredBatteryProfiles.length}개 차종)
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <>
                {displayedBatteryProfiles.map((p, idx) => (
                  <BatterySafetyCard
                    key={p.model_id || `${p.brand}-${p.model_name}-${idx}`}
                    profile={p}
                    itemIndex={idx}
                  />
                ))}
                {filteredBatteryProfiles.length > visibleBatteryCount && (
                  <div className="col-span-full pt-4 flex flex-col sm:flex-row items-center justify-center gap-3">
                    <button
                      type="button"
                      onClick={handleShowMoreBatteries}
                      aria-label={`배터리 차종 더보기 (+${Math.min(PAGE_SIZE_BATTERIES, filteredBatteryProfiles.length - visibleBatteryCount)}개) — 현재 ${displayedBatteryProfiles.length}개 / 전체 ${filteredBatteryProfiles.length}개`}
                      className="px-5 py-2.5 min-h-[44px] rounded-xl text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-blue-300 border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    >
                      더보기 (+{Math.min(PAGE_SIZE_BATTERIES, filteredBatteryProfiles.length - visibleBatteryCount)}개)
                    </button>
                    <button
                      type="button"
                      onClick={handleShowAllBatteries}
                      aria-label={`배터리 차종 전체 보기 (${filteredBatteryProfiles.length}개 차종)`}
                      className="px-4 py-2.5 min-h-[44px] rounded-xl text-xs font-medium text-slate-300 hover:text-slate-200 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    >
                      전체 보기 ({filteredBatteryProfiles.length}개 차종)
                    </button>
                  </div>
                )}
              </>
            )}
          </div>
        </section>

        {/* 5. All Recalls Directory (전체 공식 리콜 캠페인 탐색기) */}
        <section aria-labelledby="all-recalls-heading" className="bg-slate-950 border border-slate-800 rounded-2xl p-6 sm:p-8 shadow-xl space-y-6">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <span className="text-xs font-semibold px-2 py-0.5 rounded bg-red-950 text-rose-200 border border-red-700">
                  국토교통부 자동차안전연구원 공시
                </span>
                <span
                  role="status"
                  aria-live="polite"
                  aria-atomic="true"
                  className="text-xs text-slate-300"
                >
                  {recallSearch.trim() || isRecallFiltered
                    ? `검색 결과: ${filteredRecalls.length}건 (전체 ${recalls.length}건)`
                    : `전체 공시 리콜 대장 (${recalls.length}건)`}
                </span>
                <span role="status" aria-live="polite" aria-atomic="true" className="sr-only">
                  {visibleRecallCount > PAGE_SIZE_RECALLS && filteredRecalls.length > 0
                    ? `리콜 목록 확장됨: ${filteredRecalls.length}건 중 ${displayedRecalls.length}건 표시 중`
                    : ''}
                </span>
              </div>
              <h2 id="all-recalls-heading" className="text-xl sm:text-2xl font-bold text-white">
                📋 전체 전기차 리콜 캠페인 카탈로그
              </h2>
              <p className="text-sm text-slate-300 mt-0.5">
                현대, 기아, 테슬라, 벤츠, BMW, BYD, 쉐보레, 폴스타, 포르쉐 등 주요 브랜드의 결함 내역을 탐색하십시오.
              </p>
            </div>

            {/* View Switcher & Search Input */}
            <div className="flex flex-wrap items-center gap-3">
              <div role="group" aria-label="리콜 캠페인 목록 보기 방식 선택" className="flex items-center gap-1 bg-slate-900 p-1 rounded-xl border border-slate-800">
                <button
                  type="button"
                  aria-label="리콜 캠페인 카드형 보기"
                  aria-pressed={recallViewMode === 'card'}
                  onClick={() => setRecallViewMode('card')}
                  className={`px-3 py-1.5 min-h-[44px] rounded-lg text-xs font-semibold transition inline-flex items-center gap-1.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
                    recallViewMode === 'card'
                      ? 'bg-blue-600 text-white font-bold'
                      : 'text-slate-300 hover:text-white'
                  }`}
                >
                  <span aria-hidden="true">⊞</span> 카드형
                </button>
                <button
                  type="button"
                  aria-label="리콜 캠페인 테이블형 보기"
                  aria-pressed={recallViewMode === 'table'}
                  onClick={() => setRecallViewMode('table')}
                  className={`px-3 py-1.5 min-h-[44px] rounded-lg text-xs font-semibold transition inline-flex items-center gap-1.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
                    recallViewMode === 'table'
                      ? 'bg-blue-600 text-white font-bold'
                      : 'text-slate-300 hover:text-white'
                  }`}
                >
                  <span aria-hidden="true">☰</span> 테이블형
                </button>
              </div>

              {/* Search Input */}
              <form role="search" aria-label="전기차 리콜 캠페인 검색" onSubmit={(e) => e.preventDefault()} className="w-full sm:w-64 md:w-72 relative">
                <label htmlFor="recall-catalog-search-input" className="sr-only">전기차 공식 리콜 캠페인 검색</label>
                <input
                  id="recall-catalog-search-input"
                  type="search"
                  maxLength={100}
                  value={recallSearch}
                  onChange={(e) => setRecallSearch(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape' && recallSearch) {
                      e.stopPropagation();
                      setRecallSearch('');
                    }
                  }}
                  aria-label="전기차 공식 리콜 캠페인 검색"
                  placeholder="리콜번호, 제목, 차종 검색..."
                  className={`w-full bg-slate-900 border border-slate-500 rounded-xl px-3.5 py-2.5 min-h-[44px] text-sm text-white placeholder-slate-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 ${recallSearch ? 'pr-11' : ''}`}
                />
                {recallSearch && (
                  <button
                    type="button"
                    aria-label="리콜 검색어 지우기"
                    onClick={() => {
                      setRecallSearch('');
                      document.getElementById('recall-catalog-search-input')?.focus();
                    }}
                    className="absolute inset-y-0 right-0 flex items-center justify-center min-h-[44px] min-w-[44px] text-slate-300 hover:text-white rounded-r-xl focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                  >
                    <span aria-hidden="true">×</span>
                  </button>
                )}
              </form>
            </div>
          </div>

          {/* Brand Filter */}
          <div role="group" aria-label="제조사 브랜드별 리콜 필터" className="flex flex-wrap items-center gap-2 pt-1 border-t border-slate-800">
            <label htmlFor="recall-brand-filter" className="text-xs font-semibold text-slate-300 mr-2">제조사 필터:</label>
            <select
              id="recall-brand-filter"
              aria-label="제조사 필터 (브랜드별 리콜 선택)"
              value={selectedRecallBrandFilter}
              onChange={(e) => setSelectedRecallBrandFilter(e.target.value)}
              className="bg-slate-900 border border-slate-500 rounded-lg px-3 py-2 text-xs text-white min-h-[44px] focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
            >
              <option value="ALL">전체 제조사 (브랜드 전체)</option>
              {availableBrands.map((b) => (
                <option key={b} value={b}>{b}</option>
              ))}
            </select>
          </div>

          {/* Filter Chips: Risk & Remedy */}
          <div role="group" aria-label="리콜 위험 등급별 필터" className="flex flex-wrap items-center gap-2 pt-1 border-t border-slate-800">
            <span className="text-xs font-semibold text-slate-300 mr-2">위험 등급:</span>
            {RISK_LEVEL_FILTERS.map((rf) => (
              <button
                key={rf.key}
                type="button"
                onClick={() => setSelectedRiskFilter(rf.key)}
                aria-pressed={selectedRiskFilter === rf.key}
                aria-label={rf.key === 'ALL' ? '위험 등급 전체 보기' : `위험 등급 ${rf.label} 필터`}
                className={`px-3 py-1.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-lg text-xs font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
                  selectedRiskFilter === rf.key
                    ? 'bg-blue-600 text-white font-bold'
                    : 'bg-slate-900 text-slate-300 hover:bg-slate-800 border border-slate-500'
                }`}
              >
                {rf.label}
              </button>
            ))}
          </div>

          <div role="group" aria-label="시정 조치 유형별 필터" className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-slate-300 mr-2">조치 유형:</span>
            {REMEDY_METHOD_FILTERS.map((rm) => (
              <button
                key={rm.key}
                type="button"
                onClick={() => setSelectedRemedyFilter(rm.key)}
                aria-pressed={selectedRemedyFilter === rm.key}
                aria-label={rm.key === 'ALL' ? '조치 유형 전체 보기' : `조치 유형 ${rm.label} 필터`}
                className={`px-3 py-1.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-lg text-xs font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
                  selectedRemedyFilter === rm.key
                    ? 'bg-blue-600 text-white font-bold'
                    : 'bg-slate-900 text-slate-300 hover:bg-slate-800 border border-slate-500'
                }`}
              >
                {rm.label}
              </button>
            ))}
          </div>

          {/* List of Recalls */}
          <div ref={recallListContainerRef} className="space-y-3 pt-2">
            <h3 className="sr-only">국토교통부 공시 리콜 캠페인 목록</h3>
            {filteredRecalls.length === 0 ? (
              <div className="bg-slate-950/80 border border-slate-800 rounded-2xl p-8 text-center text-slate-300">
                <span className="text-3xl block mb-2" aria-hidden="true">📋</span>
                <p className="text-base font-semibold text-slate-200">
                  {recalls.length === 0
                    ? '데이터베이스에 등록된 리콜 캠페인 정보가 없습니다'
                    : '일치하는 공시 리콜 및 무상수리 내역이 없습니다'}
                </p>
                <p className="text-xs text-slate-300 mt-1">
                  {recalls.length === 0
                    ? '국토교통부 및 자동차안전연구원 공시 데이터 연동 상태를 확인해 주십시오.'
                    : '검색 키워드 또는 위험도/조치 유형 필터를 재설정해 보세요.'}
                </p>
                {isRecallFiltered && (
                  <button
                    type="button"
                    aria-label="리콜 필터 및 검색 초기화"
                    className="mt-3 px-3.5 py-2 min-h-[44px] inline-flex items-center text-xs font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    onClick={handleResetRecallFilters}
                  >
                    필터 및 검색 초기화
                  </button>
                )}
              </div>
            ) : recallViewMode === 'table' ? (
              <div className="space-y-4 pt-2">
                <RecallTableView
                  recalls={displayedRecalls}
                  expandedRecallIds={expandedRecallIds}
                  toggleRecallExpansion={toggleRecallExpansion}
                  panelIdPrefix="campaign-list-detail-"
                />
                {filteredRecalls.length > visibleRecallCount && (
                  <div className="pt-4 flex flex-col sm:flex-row items-center justify-center gap-3">
                    <button
                      type="button"
                      onClick={handleShowMoreRecalls}
                      aria-label={`리콜 캠페인 더보기 (+${Math.min(PAGE_SIZE_RECALLS, filteredRecalls.length - visibleRecallCount)}건) — 현재 ${displayedRecalls.length}건 / 전체 ${filteredRecalls.length}건`}
                      className="px-5 py-2.5 min-h-[44px] rounded-xl text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-blue-300 border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    >
                      더보기 (+{Math.min(PAGE_SIZE_RECALLS, filteredRecalls.length - visibleRecallCount)}건)
                    </button>
                    <button
                      type="button"
                      onClick={handleShowAllRecalls}
                      aria-label={`리콜 캠페인 전체 보기 (${filteredRecalls.length}건 리콜)`}
                      className="px-4 py-2.5 min-h-[44px] rounded-xl text-xs font-medium text-slate-300 hover:text-slate-200 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    >
                      전체 보기 ({filteredRecalls.length}건 리콜)
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <>
                {displayedRecalls.map((campaign, idx) => (
                  <RecallCard
                    key={campaign.id || `${campaign.campaign_no}-${idx}`}
                    campaign={campaign}
                    isExpanded={expandedRecallIds.has(campaign.id)}
                    toggleRecallExpansion={toggleRecallExpansion}
                    panelIdPrefix="campaign-list-detail-"
                    itemIndex={idx}
                  />
                ))}
                {filteredRecalls.length > visibleRecallCount && (
                  <div className="pt-4 flex flex-col sm:flex-row items-center justify-center gap-3">
                    <button
                      type="button"
                      onClick={handleShowMoreRecalls}
                      aria-label={`리콜 캠페인 더보기 (+${Math.min(PAGE_SIZE_RECALLS, filteredRecalls.length - visibleRecallCount)}건) — 현재 ${displayedRecalls.length}건 / 전체 ${filteredRecalls.length}건`}
                      className="px-5 py-2.5 min-h-[44px] rounded-xl text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-blue-300 border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    >
                      더보기 (+{Math.min(PAGE_SIZE_RECALLS, filteredRecalls.length - visibleRecallCount)}건)
                    </button>
                    <button
                      type="button"
                      onClick={handleShowAllRecalls}
                      aria-label={`리콜 캠페인 전체 보기 (${filteredRecalls.length}건 리콜)`}
                      className="px-4 py-2.5 min-h-[44px] rounded-xl text-xs font-medium text-slate-300 hover:text-slate-200 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    >
                      전체 보기 ({filteredRecalls.length}건 리콜)
                    </button>
                  </div>
                )}
              </>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}

export interface BatterySafetyCardProps {
  profile: BatterySafetyProfile;
  itemIndex?: number;
}

export const BatterySafetyCard = React.memo(function BatterySafetyCard({
  profile: p,
  itemIndex,
}: BatterySafetyCardProps) {
  if (!p || typeof p !== 'object') {
    return null;
  }
  const isCritical = p.fire_incident_status === 'CRITICAL_MONITORING';
  const modelName = p.model_name || '차종 미상';
  const brandName = p.brand || '제조사 미상';
  const years = p.years || '전체 연식';
  const cellSupplier = p.cell_supplier || '정보 없음';
  const cellChemistry = p.cell_chemistry || '정보 없음';
  const statusKo = p.fire_incident_status_ko || '모니터링 대상';
  const socLimit = clampSocLimitPercent(p.recommended_soc_limit);
  const advisory = p.underground_parking_advisory || '아파트 관리사무소 화재 예방 수칙 준수 권장';
  const bmsFeatures = p.bms_safety_features || 'BMS 안전 제어 시스템 탑재';

  return (
    <div
      data-battery-item-idx={itemIndex}
      tabIndex={typeof itemIndex === 'number' ? -1 : undefined}
      className={`rounded-2xl p-5 border transition space-y-3 flex flex-col justify-between focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 ${
        isCritical
          ? 'bg-red-950/20 border-red-800/80 shadow-md shadow-red-950/30'
          : 'bg-slate-900/90 border-slate-800 hover:border-slate-700'
      }`}
    >
      <div className="space-y-2">
        <div className="flex items-start justify-between gap-2">
          <div>
            <span className="text-xs text-slate-300 font-medium">{brandName}</span>
            <h3 className="text-base font-bold text-white">{modelName}</h3>
            <span className="text-[11px] font-mono text-slate-300">{years}</span>
          </div>
          <span
            className={`text-[11px] font-bold px-2 py-0.5 rounded border flex-shrink-0 ${
              isCritical
                ? 'bg-red-950 text-rose-200 border-red-700'
                : p.fire_incident_status === 'RECALLED_RESOLVED'
                ? 'bg-amber-950 text-amber-200 border-amber-700'
                : 'bg-emerald-950 text-emerald-200 border-emerald-700'
            }`}
          >
            {statusKo}
          </span>
        </div>

        <div className="bg-black/30 rounded-xl p-3 border border-white/5 space-y-1.5 text-xs">
          <div className="flex justify-between">
            <span className="text-slate-300">셀 제조사:</span>
            <span className="font-bold text-white">{cellSupplier}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-300">셀 화학:</span>
            <span className="text-slate-300">{cellChemistry}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-300">완충 권장 한도:</span>
            <span className="font-bold text-blue-300">{socLimit}%</span>
          </div>
        </div>

        <div className="text-xs text-slate-300 pt-1 leading-relaxed">
          <strong className="text-amber-300">지하주차 가이드: </strong>
          {advisory}
        </div>
      </div>

      <div className="pt-2 border-t border-slate-800 text-[11px] text-slate-300 break-words leading-relaxed">
        <span aria-hidden="true">🛡️ </span>{bmsFeatures}
      </div>
    </div>
  );
});

export interface RecallCardProps {
  campaign: OfficialRecallCampaign;
  isExpanded: boolean;
  toggleRecallExpansion: (id: string) => void;
  panelIdPrefix?: string;
  itemIndex?: number;
}

export const RecallCard = React.memo(function RecallCard({
  campaign,
  isExpanded,
  toggleRecallExpansion,
  panelIdPrefix = 'campaign-detail-',
  itemIndex,
}: RecallCardProps) {
  const toggleButtonRef = useRef<HTMLButtonElement>(null);
  const campaignId = campaign && typeof campaign === 'object' ? campaign.id : '';

  const handleCardKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      if (e.key === 'Escape' && isExpanded) {
        e.stopPropagation();
        e.preventDefault();
        if (typeof toggleRecallExpansion === 'function') {
          toggleRecallExpansion(campaignId);
        }
        toggleButtonRef.current?.focus();
      }
    },
    [campaignId, isExpanded, toggleRecallExpansion]
  );

  if (!campaign || typeof campaign !== 'object') {
    return null;
  }

  const targetModel = campaign.target_model || '해당 차종';
  const brand = campaign.brand || '해당 제조사';
  const defectTitle = campaign.defect_title || '안전 리콜 캠페인';
  const years = campaign.target_model_years || '전체 연식';
  const defectDetail = campaign.defect_detail || '공식 결함 정보 공시 대조 중입니다.';
  const remedyAction = campaign.remedy_action || '제조사 공식 서비스센터 방문 무상 점검 및 시정 조치';
  const emergencyGuide = campaign.consumer_emergency_guide || '이상 징후 발생 시 즉시 안전한 장소에 정차 후 긴급 출동 요청';
  const contact = campaign.service_center_contact || '제조사 고객센터';
  const safeLink = sanitizeWhitelistedUrl(campaign.official_link, [...OFFICIAL_RECALL_LINK_CATEGORIES]);
  const isExternal = isExternalUrl(safeLink);

  return (
    <div
      data-recall-item-idx={itemIndex}
      tabIndex={typeof itemIndex === 'number' ? -1 : undefined}
      onKeyDown={handleCardKeyDown}
      className="bg-slate-900 border border-slate-800 rounded-xl p-5 hover:border-slate-700 transition space-y-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
    >
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2 mb-1">
            <span className="text-xs font-mono px-2.5 py-0.5 rounded bg-blue-950 text-blue-200 border border-blue-700">
              {campaign.campaign_no || '미부여'}
            </span>
            <span className="text-xs font-semibold text-slate-300">
              {brand} • {targetModel} ({years})
            </span>
            <span
              className={`text-[11px] font-bold px-2 py-0.5 rounded border ${
                campaign.risk_level === 'FIRE_HAZARD'
                  ? 'bg-red-950 text-rose-200 border-red-700'
                  : campaign.risk_level === 'LOSS_OF_POWER'
                  ? 'bg-orange-950 text-amber-200 border-orange-700'
                  : campaign.risk_level === 'BRAKE_STEERING'
                  ? 'bg-purple-950 text-purple-200 border-purple-700'
                  : campaign.risk_level === 'SOFTWARE_REGULATION'
                  ? 'bg-cyan-950 text-cyan-200 border-cyan-700'
                  : 'bg-slate-800 text-slate-200 border-slate-700'
              }`}
            >
              {campaign.risk_level_ko || '안전 리콜'}
            </span>
            <span
              className={`text-[11px] font-medium px-2 py-0.5 rounded border ${
                campaign.remedy_type === 'OTA_WIRELESS'
                  ? 'bg-emerald-950 text-emerald-200 border-emerald-700'
                  : campaign.remedy_type === 'HARDWARE_REPLACE'
                  ? 'bg-rose-950 text-rose-200 border-rose-700'
                  : campaign.remedy_type === 'SOFTWARE_UPDATE_SERVICE'
                  ? 'bg-blue-950 text-blue-200 border-blue-700'
                  : 'bg-slate-800 text-slate-200 border-slate-700'
              }`}
            >
              {campaign.remedy_type_ko || '무상 수리'}
            </span>
          </div>
          <h4 id={`${panelIdPrefix}title-${campaign.id}`} className="text-base font-bold text-white">
            {defectTitle}
          </h4>
        </div>

        <button
          ref={toggleButtonRef}
          type="button"
          aria-expanded={isExpanded}
          aria-controls={`${panelIdPrefix}${campaign.id}`}
          aria-label={`${targetModel} ${defectTitle} ${isExpanded ? '상세 닫기' : '상세 및 행동요령 펼치기'}`}
          onClick={() => toggleRecallExpansion(campaign.id)}
          className="self-start text-xs text-blue-300 hover:text-blue-200 font-semibold px-2.5 py-1 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded bg-slate-800 border border-slate-500 hover:bg-slate-700 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
        >
          {isExpanded ? '닫기 ▲' : '상세 및 행동요령 ▼'}
        </button>
      </div>

      <p className={`text-xs text-slate-300 leading-relaxed ${isExpanded ? '' : 'line-clamp-2'}`}>
        {defectDetail}
      </p>

      <div
        id={`${panelIdPrefix}${campaign.id}`}
        role="region"
        aria-labelledby={`${panelIdPrefix}title-${campaign.id}`}
        hidden={!isExpanded}
        className={`${!isExpanded ? 'hidden ' : ''}space-y-3 pt-3 border-t border-slate-800 text-xs`}
      >
        <div>
          <span className="font-semibold text-slate-200">생산 기간: </span>
          <span className="font-mono text-slate-300">{campaign.production_date_range || '공식 공시 참조'}</span>
          <span className="ml-3 font-semibold text-slate-200">대상 대수: </span>
          <span className="text-amber-300 font-semibold">
            {Number.isFinite(campaign?.affected_kdm_units)
              ? (campaign.affected_kdm_units === 0 ? 0 : campaign.affected_kdm_units).toLocaleString('ko-KR')
              : '0'}대
          </span>
        </div>

        <div className="bg-slate-950 rounded-lg p-3 border border-slate-800/80 space-y-1">
          <span className="font-bold text-blue-300">무상 수리 내용: </span>
          <p className="text-slate-300">{remedyAction}</p>
        </div>

        <div className="bg-red-950/30 rounded-lg p-3 border border-red-900/50 space-y-1">
          <span className="font-bold text-red-300"><span aria-hidden="true">🚨 </span>차주 긴급 대처 행동요령: </span>
          <p className="text-slate-300">{emergencyGuide}</p>
        </div>

        <div className="flex flex-col sm:flex-row sm:items-center justify-between text-slate-300 pt-1 gap-2">
          <span>고객센터: <strong className="text-white">{contact}</strong></span>
          {safeLink !== '#' ? (
            isExternal ? (
              <a
                href={safeLink}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`${brand} ${defectTitle} 공식 웹사이트 바로가기 (새 창에서 열림)`}
                className="text-blue-300 hover:text-blue-200 inline-flex items-center gap-1 min-h-[44px] px-2 rounded-lg hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
              >
                공식 웹사이트 바로가기 &rarr;
                <span className="sr-only"> (새 창에서 열림)</span>
              </a>
            ) : (
              <a
                href={safeLink}
                aria-label={`${brand} ${defectTitle} 관련 안내 바로가기`}
                className="text-blue-300 hover:text-blue-200 inline-flex items-center gap-1 min-h-[44px] px-2 rounded-lg hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
              >
                관련 안내 바로가기 &rarr;
              </a>
            )
          ) : null}
        </div>
      </div>
    </div>
  );
});

export interface BatterySafetyTableViewProps {
  profiles: BatterySafetyProfile[];
}

export const BatterySafetyTableView = React.memo(function BatterySafetyTableView({
  profiles,
}: BatterySafetyTableViewProps) {
  const safeProfiles = Array.isArray(profiles)
    ? profiles.filter((p): p is BatterySafetyProfile => Boolean(p && typeof p === 'object'))
    : EMPTY_BATTERY_PROFILES;

  return (
    <div
      tabIndex={0}
      role="region"
      aria-label="전기차 차종별 배터리 셀 제조사 및 안전 공시 대장 스크롤 영역"
      className="overflow-x-auto table-scroll-container rounded-2xl border border-slate-800 bg-slate-950 shadow-xl focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
    >
      <div className="sm:hidden flex items-center justify-between px-3 py-1.5 text-[11px] font-medium text-slate-300 bg-slate-900 border-b border-slate-800 select-none" aria-hidden="true"><span>← 좌우로 밀어서 배터리 제조사 확인</span><span className="text-[10px] text-blue-300 font-semibold">가로 스크롤 ↔</span></div>
      <table
        className="w-full min-w-[760px] text-left text-xs sm:text-sm border-collapse"
        aria-label="전기차 차종별 배터리 실명제 및 화재 안전 공시 표"
      >
        <caption className="sr-only">
          전기차 차종별 배터리 셀 제조사, 배터리 화학 제원, 화재 리스크 모니터링 상태, 권장 완충 한도 및 지하주차 안전 가이드 공시 데이터 표
        </caption>
        <thead>
          <tr className="bg-slate-900 border-b border-slate-800 text-slate-300 text-xs font-bold">
            <th scope="col" className="p-3.5 font-bold">모델명</th>
            <th scope="col" className="p-3.5 font-bold">제조사</th>
            <th scope="col" className="p-3.5 font-bold">셀 공급사</th>
            <th scope="col" className="p-3.5 font-bold">셀 화학</th>
            <th scope="col" className="p-3.5 font-bold">생산 연식</th>
            <th scope="col" className="p-3.5 font-bold text-center">화재 안전 상태</th>
            <th scope="col" className="p-3.5 font-bold text-center">완충 한도</th>
            <th scope="col" className="p-3.5 font-bold">지하주차 가이드</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800/80">
          {safeProfiles.map((p, idx) => {
            const isCritical = p.fire_incident_status === 'CRITICAL_MONITORING';
            return (
              <tr
                key={p.model_id || `${p.brand}-${p.model_name}-${idx}`}
                data-battery-item-idx={idx}
                tabIndex={-1}
                className={`transition hover:bg-slate-900/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-blue-400 ${
                  isCritical ? 'bg-red-950/20' : ''
                }`}
              >
                <th scope="row" className="p-3.5 font-bold text-white whitespace-nowrap">
                  {p.model_name || '차종 미상'}
                </th>
                <td className="p-3.5 text-slate-200 whitespace-nowrap">{p.brand || '제조사 미상'}</td>
                <td className="p-3.5 font-bold text-white whitespace-nowrap">{p.cell_supplier || '정보 없음'}</td>
                <td className="p-3.5 text-slate-300 font-mono text-xs whitespace-nowrap">{p.cell_chemistry || '정보 없음'}</td>
                <td className="p-3.5 text-slate-300 font-mono text-xs whitespace-nowrap">{p.years || '전체 연식'}</td>
                <td className="p-3.5 text-center whitespace-nowrap">
                  <span
                    className={`text-[11px] font-bold px-2.5 py-0.5 rounded border inline-flex items-center justify-center ${
                      isCritical
                        ? 'bg-red-950 text-rose-200 border-red-700'
                        : p.fire_incident_status === 'RECALLED_RESOLVED'
                        ? 'bg-amber-950 text-amber-200 border-amber-700'
                        : 'bg-emerald-950 text-emerald-200 border-emerald-700'
                    }`}
                  >
                    {p.fire_incident_status_ko || '모니터링 대상'}
                  </span>
                </td>
                <td className="p-3.5 text-center font-bold text-blue-300 whitespace-nowrap">
                  {clampSocLimitPercent(p.recommended_soc_limit)}%
                </td>
                <td className="p-3.5 text-xs text-slate-300 min-w-[220px] max-w-sm whitespace-normal leading-relaxed">
                  {p.underground_parking_advisory || '화재 예방 수칙 준수'}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
});

export interface RecallTableViewProps {
  recalls: OfficialRecallCampaign[];
  expandedRecallIds: Set<string>;
  toggleRecallExpansion: (id: string) => void;
  panelIdPrefix?: string;
}

export const RecallTableView = React.memo(function RecallTableView({
  recalls,
  expandedRecallIds,
  toggleRecallExpansion,
  panelIdPrefix = 'table-recall-detail-',
}: RecallTableViewProps) {
  const safeRecalls = Array.isArray(recalls)
    ? recalls.filter((c): c is OfficialRecallCampaign => Boolean(c && typeof c === 'object'))
    : EMPTY_RECALLS;

  return (
    <div
      tabIndex={0}
      role="region"
      aria-label="국토교통부 공시 전기차 리콜 캠페인 카탈로그 대장 스크롤 영역"
      className="overflow-x-auto table-scroll-container rounded-2xl border border-slate-800 bg-slate-950 shadow-xl focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
    >
      <div className="sm:hidden flex items-center justify-between px-3 py-1.5 text-[11px] font-medium text-slate-300 bg-slate-900 border-b border-slate-800 select-none" aria-hidden="true"><span>← 좌우로 밀어서 공식 리콜 내역 확인</span><span className="text-[10px] text-blue-300 font-semibold">가로 스크롤 ↔</span></div>
      <table
        className="w-full min-w-[800px] text-left text-xs sm:text-sm border-collapse"
        aria-label="국토교통부 공시 전기차 결함 리콜 캠페인 카탈로그 표"
      >
        <caption className="sr-only">
          국토교통부 및 자동차안전연구원 공시 전기차 결함 시정조치 캠페인 관리번호, 대상 모델, 결함명, 위험 등급, 시정 조치 유형 및 대상 대수 목록 표
        </caption>
        <thead>
          <tr className="bg-slate-900 border-b border-slate-800 text-slate-300 text-xs font-bold">
            <th scope="col" className="p-3.5 font-bold">관리번호</th>
            <th scope="col" className="p-3.5 font-bold">제조사</th>
            <th scope="col" className="p-3.5 font-bold">대상 모델</th>
            <th scope="col" className="p-3.5 font-bold">결함 내용</th>
            <th scope="col" className="p-3.5 font-bold text-center">위험 등급</th>
            <th scope="col" className="p-3.5 font-bold text-center">조치 유형</th>
            <th scope="col" className="p-3.5 font-bold text-right">대상 대수</th>
            <th scope="col" className="p-3.5 font-bold text-center">상세</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800/80">
          {safeRecalls.map((campaign, idx) => {
            const isExpanded = expandedRecallIds instanceof Set ? expandedRecallIds.has(campaign.id) : false;
            const safeLink = sanitizeWhitelistedUrl(campaign.official_link, [...OFFICIAL_RECALL_LINK_CATEGORIES]);
            const isExternal = isExternalUrl(safeLink);
            const brand = campaign.brand || '해당 제조사';
            const targetModel = campaign.target_model || '해당 차종';
            const defectTitle = campaign.defect_title || '안전 리콜 캠페인';
            return (
              <React.Fragment key={campaign.id || `${campaign.campaign_no}-${idx}`}>
                <tr
                  data-recall-item-idx={idx}
                  tabIndex={-1}
                  className={`transition hover:bg-slate-900/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-blue-400 ${isExpanded ? 'bg-slate-900/40' : ''}`}
                >
                  <th scope="row" className="p-3.5 font-mono text-blue-300 font-bold whitespace-nowrap">
                    {campaign.campaign_no || '미부여'}
                  </th>
                  <td className="p-3.5 text-slate-200 whitespace-nowrap">{brand}</td>
                  <td className="p-3.5 font-medium text-white whitespace-nowrap">
                    {targetModel}{' '}
                    <span className="text-xs text-slate-300">({campaign.target_model_years || '전체 연식'})</span>
                  </td>
                  <td className="p-3.5 text-slate-200 max-w-xs truncate" title={defectTitle}>
                    {defectTitle}
                  </td>
                  <td className="p-3.5 text-center whitespace-nowrap">
                    <span
                      className={`text-[11px] font-bold px-2 py-0.5 rounded border inline-flex items-center justify-center ${
                        campaign.risk_level === 'FIRE_HAZARD'
                          ? 'bg-red-950 text-rose-200 border-red-700'
                          : campaign.risk_level === 'LOSS_OF_POWER'
                          ? 'bg-orange-950 text-amber-200 border-orange-700'
                          : campaign.risk_level === 'BRAKE_STEERING'
                          ? 'bg-purple-950 text-purple-200 border-purple-700'
                          : campaign.risk_level === 'SOFTWARE_REGULATION'
                          ? 'bg-cyan-950 text-cyan-200 border-cyan-700'
                          : 'bg-slate-800 text-slate-200 border-slate-700'
                      }`}
                    >
                      {campaign.risk_level_ko || '안전 리콜'}
                    </span>
                  </td>
                  <td className="p-3.5 text-center whitespace-nowrap">
                    <span
                      className={`text-[11px] font-medium px-2 py-0.5 rounded border inline-flex items-center justify-center ${
                        campaign.remedy_type === 'OTA_WIRELESS'
                          ? 'bg-emerald-950 text-emerald-200 border-emerald-700'
                          : campaign.remedy_type === 'HARDWARE_REPLACE'
                          ? 'bg-rose-950 text-rose-200 border-rose-700'
                          : campaign.remedy_type === 'SOFTWARE_UPDATE_SERVICE'
                          ? 'bg-blue-950 text-blue-200 border-blue-700'
                          : 'bg-slate-800 text-slate-200 border-slate-700'
                      }`}
                    >
                      {campaign.remedy_type_ko || '무상 수리'}
                    </span>
                  </td>
                  <td className="p-3.5 text-right font-mono text-amber-300 font-bold whitespace-nowrap">
                    {Number.isFinite(campaign.affected_kdm_units)
                      ? `${(campaign.affected_kdm_units === 0 ? 0 : campaign.affected_kdm_units).toLocaleString('ko-KR')}대`
                      : '0대'}
                  </td>
                  <td className="p-3.5 text-center whitespace-nowrap">
                    <button
                      type="button"
                      id={`table-toggle-${campaign.id}`}
                      aria-expanded={isExpanded}
                      aria-controls={`${panelIdPrefix}${campaign.id}`}
                      aria-label={`${targetModel} ${defectTitle} ${isExpanded ? '상세 닫기' : '상세 펼치기'}`}
                      onClick={() => toggleRecallExpansion(campaign.id)}
                      onKeyDown={(e) => {
                        if (e.key === 'Escape' && isExpanded) {
                          e.preventDefault();
                          e.stopPropagation();
                          toggleRecallExpansion(campaign.id);
                        }
                      }}
                      className="text-xs text-blue-300 hover:text-blue-200 font-semibold px-2.5 py-1.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded bg-slate-800 border border-slate-500 hover:bg-slate-700 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    >
                      {isExpanded ? '닫기 ▲' : '상세 ▼'}
                    </button>
                  </td>
                </tr>
                <tr
                  id={`${panelIdPrefix}${campaign.id}`}
                  hidden={!isExpanded}
                  className={`${!isExpanded ? 'hidden ' : ''}bg-slate-900/80`}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape' && isExpanded) {
                      e.preventDefault();
                      e.stopPropagation();
                      toggleRecallExpansion(campaign.id);
                      document.getElementById(`table-toggle-${campaign.id}`)?.focus();
                    }
                  }}
                >
                  <td colSpan={8} className="p-4 border-t border-slate-800">
                    <div
                      role="region"
                      tabIndex={0}
                      aria-labelledby={`table-toggle-${campaign.id}`}
                      className="space-y-3 text-xs focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 rounded-lg p-2"
                    >
                        <div className="flex flex-wrap items-center gap-4 text-slate-300">
                          <div>
                            <span className="font-semibold text-slate-200">생산 기간: </span>
                            <span className="font-mono text-slate-300">{campaign.production_date_range || '공식 공시 참조'}</span>
                          </div>
                          <div>
                            <span className="font-semibold text-slate-200">고객센터: </span>
                            <span className="text-white font-bold">{campaign.service_center_contact || '제조사 고객센터'}</span>
                          </div>
                        </div>
                        <p className="text-slate-300 leading-relaxed font-normal">
                          <strong className="text-slate-100 font-semibold">결함 상세: </strong>
                          {campaign.defect_detail || '공식 결함 정보 공시 대조 중입니다.'}
                        </p>
                        <div className="bg-slate-950 rounded-lg p-3 border border-slate-800/80 space-y-1">
                          <span className="font-bold text-blue-300">시정 조치 내용: </span>
                          <p className="text-slate-300">{campaign.remedy_action || '제조사 공식 서비스센터 방문 무상 점검 및 시정 조치'}</p>
                        </div>
                        <div className="bg-red-950/30 rounded-lg p-3 border border-red-900/50 space-y-1">
                          <span className="font-bold text-red-300"><span aria-hidden="true">🚨 </span>차주 긴급 대처 행동요령: </span>
                          <p className="text-slate-300">{campaign.consumer_emergency_guide || '이상 징후 발생 시 즉시 안전한 장소에 정차 후 긴급 출동 요청'}</p>
                        </div>
                        {safeLink !== '#' && (
                          <div className="pt-1">
                            {isExternal ? (
                              <a
                                href={safeLink}
                                target="_blank"
                                rel="noopener noreferrer"
                                aria-label={`${brand} ${defectTitle} 공식 웹사이트 바로가기 (새 창에서 열림)`}
                                className="text-blue-300 hover:text-blue-200 inline-flex items-center gap-1 min-h-[44px] px-2 rounded-lg hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                              >
                                공식 웹사이트 바로가기 &rarr;
                                <span className="sr-only"> (새 창에서 열림)</span>
                              </a>
                            ) : (
                              <a
                                href={safeLink}
                                aria-label={`${brand} ${defectTitle} 관련 안내 바로가기`}
                                className="text-blue-300 hover:text-blue-200 inline-flex items-center gap-1 min-h-[44px] px-2 rounded-lg hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                              >
                                관련 안내 바로가기 &rarr;
                              </a>
                            )}
                          </div>
                        )}
                      </div>
                    </td>
                  </tr>
              </React.Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
});
