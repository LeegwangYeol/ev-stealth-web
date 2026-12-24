'use client';

import React, { useState, useMemo, useDeferredValue, useEffect, useCallback } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import ClientTimestamp from '@/components/ClientTimestamp';
import {
  ReliabilityTrendsDatabase,
  DefectCategoryKey,
  ModelYearVerdict,
  YearEvaluation,
  BrandReliability,
  DefectCategoryMetadata,
  RepairCostMatrixItem,
  EnrichedModelItem,
  getAllEnrichedModels,
  getVerdictBadgeInfo,
  getDsiSeverityLevel,
  getGradeBadgeStyle,
  resolveBrandReliability,
} from '@/lib/reliabilityCalculations';
import { maskAuthor } from '@/lib/reportCalculations';
import { stripHtmlTags, sanitizeText } from '@/lib/sanitizeUrl';

function sanitizeAndMaskText(raw: unknown): string {
  if (typeof raw !== 'string') return '';
  const stripped = sanitizeText(stripHtmlTags(raw));
  if (!stripped) return '';
  const masked = maskAuthor(stripped).replace(/\b\d{6}-[1-4]\d{6}\b/g, '******-*******');
  return masked === '익명 제보자' && stripped !== '익명 제보자' ? '' : masked;
}

interface ReliabilityDashboardClientProps {
  initialData: ReliabilityTrendsDatabase;
}

type ChartTabKey = 'heatmap' | 'brand_ranking' | 'brand_compare' | 'category_share';
export type ReliabilitySortOption = 'DSI_DESC' | 'DSI_ASC' | 'GRADE' | 'NAME';

export const isReliabilitySortOption = (val: string): val is ReliabilitySortOption =>
  ['DSI_DESC', 'DSI_ASC', 'GRADE', 'NAME'].includes(val);

const CHART_TABS: { id: ChartTabKey; label: string }[] = [
  { id: 'heatmap', label: '연식 리스크 히트맵' },
  { id: 'brand_ranking', label: '브랜드 결함 심각도(DSI) 랭킹' },
  { id: 'brand_compare', label: '브랜드 1:1 레이더 비교' },
  { id: 'category_share', label: '부문별 결함 비중' },
];

export const RELIABILITY_SORT_OPTIONS: { id: ReliabilitySortOption; label: string }[] = [
  { id: 'DSI_DESC', label: 'DSI 위험순' },
  { id: 'DSI_ASC', label: 'DSI 안전순' },
  { id: 'GRADE', label: '등급순' },
  { id: 'NAME', label: '이름순' },
];

const CATEGORY_BG_COLORS: Record<DefectCategoryKey, string> = {
  BATTERY_CHARGING: 'bg-rose-600',
  DRIVING_POWERTRAIN: 'bg-amber-600',
  SOFTWARE_ELECTRONICS: 'bg-blue-600',
  BUILD_QUALITY: 'bg-purple-600',
  SERVICE_REPAIR_COST: 'bg-emerald-700',
  COLD_WEATHER: 'bg-cyan-700',
};

const CATEGORY_TAG_COLORS: Record<DefectCategoryKey, { bg: string; text: string; border: string }> = {
  BATTERY_CHARGING: { bg: 'bg-rose-50', text: 'text-rose-800', border: 'border-rose-200' },
  DRIVING_POWERTRAIN: { bg: 'bg-amber-50', text: 'text-amber-900', border: 'border-amber-200' },
  SOFTWARE_ELECTRONICS: { bg: 'bg-blue-50', text: 'text-blue-800', border: 'border-blue-200' },
  BUILD_QUALITY: { bg: 'bg-purple-50', text: 'text-purple-800', border: 'border-purple-200' },
  SERVICE_REPAIR_COST: { bg: 'bg-emerald-50', text: 'text-emerald-800', border: 'border-emerald-200' },
  COLD_WEATHER: { bg: 'bg-cyan-50', text: 'text-cyan-900', border: 'border-cyan-200' },
};

const CATEGORY_KEYWORDS: Record<string, string[]> = {
  BATTERY_CHARGING: ['배터리', '충전', 'iccu', '화재', '열폭주', '방전', '인렛'],
  DRIVING_POWERTRAIN: ['모터', '감속기', 'iccu', '구동계', '동력', '인버터', '출력'],
  SOFTWARE_ELECTRONICS: ['소프트웨어', 'ota', 'bms', '인포테인먼트', '디스플레이', '통신'],
  BUILD_QUALITY: ['단차', '도장', '누수', '소음', '유격', '마감', '잡소리'],
  SERVICE_REPAIR_COST: ['수리비', '정비', '부품', '공임', '보증'],
  COLD_WEATHER: ['혹한기', '동절기', '저온', '히트펌프', '옥토밸브', '난방'],
};

const CATEGORY_KEYWORD_ENTRIES = Object.entries(CATEGORY_KEYWORDS);

/**
 * Fuzzy brand resolver for deep-linking query parameter (?brand=...)
 */
export function resolveBrandId(input: string, brands: BrandReliability[] = []): string | null {
  if (typeof input !== 'string' || !input || !Array.isArray(brands)) return null;
  const clean = input.slice(0, 100).trim().toLowerCase();
  if (!clean) return null;
  if (clean === 'all') return 'ALL';

  const resolved = resolveBrandReliability(clean, { brands } as ReliabilityTrendsDatabase);
  if (resolved?.id) return resolved.id;

  if (clean.includes('hyundai') || clean.includes('현대')) return 'hyundai';
  if (clean.includes('kia') || clean.includes('기아')) return 'kia';
  if (clean.includes('genesis') || clean.includes('제네시스')) return 'genesis';
  if (clean.includes('tesla') || clean.includes('테슬라')) return 'tesla';
  if (clean.includes('byd') || clean.includes('비야디')) return 'byd';
  if (clean.includes('benz') || clean.includes('벤츠') || clean.includes('mercedes')) return 'mercedes-benz';
  if (clean.includes('bmw')) return 'bmw';
  if (clean.includes('polestar') || clean.includes('폴스타')) return 'polestar';
  if (/(?:^|[^a-z])gm(?:[^a-z]|$)/.test(clean) || clean.includes('chevrolet') || clean.includes('쉐보레')) {
    return (
      brands.find(
        (b) => typeof b?.id === 'string' && /(?:^|[^a-z])gm(?:[^a-z]|$)/.test(b.id.toLowerCase())
      )?.id || 'gm-chevrolet'
    );
  }

  return null;
}

/**
 * Fuzzy category resolver for deep-linking query parameter (?category=...)
 */
function resolveCategoryKey(input: string, categories: DefectCategoryMetadata[] = []): string | null {
  if (typeof input !== 'string' || !input || !Array.isArray(categories)) return null;
  const bounded = input.slice(0, 100);
  const clean = bounded.trim().toUpperCase();
  if (!clean) return null;
  if (clean === 'ALL') return 'ALL';

  const exact = categories.find((c) => c?.code?.toUpperCase() === clean);
  if (exact) return exact.code;

  const lower = bounded.trim().toLowerCase();
  const labelMatch = categories.find((c) => {
    const labelKo = (c?.label_ko || '').trim().toLowerCase();
    return Boolean(c && labelKo.length > 0 && (labelKo.includes(lower) || lower.includes(labelKo)));
  });
  if (labelMatch) return labelMatch.code;

  if (lower.includes('battery') || lower.includes('충전') || lower.includes('배터리')) return 'BATTERY_CHARGING';
  if (lower.includes('power') || lower.includes('drive') || lower.includes('구동') || lower.includes('모터') || lower.includes('iccu')) return 'DRIVING_POWERTRAIN';
  if (lower.includes('soft') || lower.includes('ota') || lower.includes('bms')) return 'SOFTWARE_ELECTRONICS';
  if (lower.includes('build') || lower.includes('단차') || lower.includes('품질')) return 'BUILD_QUALITY';
  if (lower.includes('cost') || lower.includes('repair') || lower.includes('수리')) return 'SERVICE_REPAIR_COST';
  if (lower.includes('cold') || lower.includes('heat') || lower.includes('저온') || lower.includes('혹한')) return 'COLD_WEATHER';

  return null;
}

/**
 * Returns WCAG 1.4.11 (>= 3:1) compliant progressbar fill classes over bg-slate-200 track.
 */
function getHighContrastDsiBarBgClass(dsi: number): string {
  const { level } = getDsiSeverityLevel(dsi);
  switch (level) {
    case 'CRITICAL':
      return 'bg-rose-600';
    case 'HIGH':
      return 'bg-orange-700';
    case 'MODERATE':
      return 'bg-amber-700';
    default:
      return 'bg-emerald-700';
  }
}

interface IndexedModelItem extends EnrichedModelItem {
  _searchIndex: string;
  _spacelessIndex: string;
  _categoryMatch: Set<string>;
  _verdicts: Set<ModelYearVerdict>;
  _hasEarlyYear: boolean;
  _hasMidYear: boolean;
  _hasLateYear: boolean;
}

// ==========================================
// MEMOIZED SUBCOMPONENTS FOR HIGH RENDERING HYGIENE
// ==========================================

interface HeatmapRowProps {
  model: EnrichedModelItem;
  evalMap?: Map<number, YearEvaluation>;
  heatmapYears: number[];
  selectedYear?: number | null;
  onCellClick: (
    cell: {
      modelName: string;
      brandName: string;
      year: number;
      verdict: ModelYearVerdict;
      dsi: number;
      primaryDefect: string;
      quote: string;
    },
    triggerEl?: HTMLButtonElement | null
  ) => void;
  onCellHover?: (
    preview: {
      modelName: string;
      year: number;
      verdict: ModelYearVerdict;
      dsi: number;
      primaryDefect: string;
    } | null
  ) => void;
}

const HeatmapRow = React.memo(function HeatmapRow({
  model,
  evalMap,
  heatmapYears,
  selectedYear,
  onCellClick,
  onCellHover,
}: HeatmapRowProps) {
  return (
    <tr className="group hover:bg-slate-50/80 transition">
      <th
        scope="row"
        className="p-3 font-bold text-slate-900 sticky left-0 bg-white group-hover:bg-slate-50 z-10 shadow-[2px_0_5px_-2px_rgba(0,0,0,0.05)] text-left"
      >
        <div className="truncate max-w-[130px] sm:max-w-none" title={model.name}>{model.name}</div>
      </th>
      <td className="p-3 text-slate-700 text-xs whitespace-nowrap">
        {model.brand_name_ko}
      </td>
      {heatmapYears.length === 0 ? (
        <td className="p-2 text-center text-xs text-slate-600">
          <span aria-hidden="true">-</span>
          <span className="sr-only">{model.name} 연식별 데이터 없음</span>
        </td>
      ) : (
        heatmapYears.map((yr) => {
          const evalData = evalMap?.get(yr);
          if (!evalData) {
            return (
              <td key={yr} className="p-2 text-center">
                <div
                  className="w-11 h-11 min-w-[44px] min-h-[44px] mx-auto rounded-lg bg-slate-100 border border-slate-200 flex items-center justify-center text-[10px] text-slate-700 font-mono font-medium"
                  title="해당 연식 데이터 없음"
                >
                  <span className="sr-only">{model.name} {yr}년식 데이터 없음</span>
                  <span aria-hidden="true">-</span>
                </div>
              </td>
            );
          }

          const safeDsi = Number.isFinite(evalData.dsi_score)
            ? Math.min(100, Math.max(0, evalData.dsi_score)) + 0
            : 0;
          const primaryDefect = sanitizeAndMaskText(evalData.primary_defect) || '특이 결함 없음';
          const rawQuote = sanitizeAndMaskText(evalData.raw_quote);

          const cellColor =
            evalData.verdict === 'AVOID'
              ? 'bg-rose-700 hover:bg-rose-800 text-white shadow-rose-200'
              : evalData.verdict === 'CAUTION'
              ? 'bg-amber-400 hover:bg-amber-500 text-slate-950 shadow-amber-200 font-bold'
              : evalData.verdict === 'BUY_SAFE'
              ? 'bg-emerald-700 hover:bg-emerald-800 text-white shadow-emerald-200'
              : 'bg-slate-600 hover:bg-slate-700 text-white shadow-slate-200';

          const localizedVerdict =
            evalData.verdict === 'AVOID'
              ? '구매 회피 (AVOID)'
              : evalData.verdict === 'CAUTION'
              ? '주의 요망 (CAUTION)'
              : evalData.verdict === 'BUY_SAFE'
              ? '안심 추천 (BUY SAFE)'
              : '정보 부족';

          const isCellSelected = selectedYear === evalData.year;

          return (
            <td key={yr} className="p-2 text-center">
              <button
                type="button"
                onMouseEnter={() =>
                  onCellHover?.({
                    modelName: model.name,
                    year: evalData.year,
                    verdict: evalData.verdict,
                    dsi: safeDsi,
                    primaryDefect,
                  })
                }
                onMouseLeave={() => onCellHover?.(null)}
                onFocus={() =>
                  onCellHover?.({
                    modelName: model.name,
                    year: evalData.year,
                    verdict: evalData.verdict,
                    dsi: safeDsi,
                    primaryDefect,
                  })
                }
                onBlur={() => onCellHover?.(null)}
                onClick={(e) =>
                  onCellClick(
                    {
                      modelName: model.name,
                      brandName: model.brand_name_ko,
                      year: evalData.year,
                      verdict: evalData.verdict,
                      dsi: safeDsi,
                      primaryDefect,
                      quote: rawQuote,
                    },
                    e.currentTarget
                  )
                }
                aria-expanded={isCellSelected}
                aria-haspopup="dialog"
                aria-label={`${model.name} ${evalData.year}년식 ${evalData.verdict} DSI ${safeDsi}점 (${localizedVerdict}), 주요 결함: ${primaryDefect}${isCellSelected ? ' (현재 선택됨)' : ''}`}
                className={`w-11 h-11 min-w-[44px] min-h-[44px] mx-auto rounded-lg font-bold text-xs flex items-center justify-center shadow-sm cursor-pointer transition transform hover:scale-110 active:scale-95 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 ${cellColor} ${
                  isCellSelected ? 'ring-2 ring-blue-500 ring-offset-2 scale-105' : ''
                }`}
                title={`${model.name} (${evalData.year}): ${evalData.verdict} - DSI ${safeDsi}`}
              >
                {safeDsi}
              </button>
            </td>
          );
        })
      )}
    </tr>
  );
});

interface BrandRankingItemProps {
  brand: BrandReliability;
  idx: number;
  isSelected: boolean;
  onToggle: (brandId: string) => void;
}

const BrandRankingItem = React.memo(function BrandRankingItem({
  brand,
  idx,
  isSelected,
  onToggle,
}: BrandRankingItemProps) {
  const safeDsi = Number.isFinite(brand?.overall_dsi)
    ? Math.min(100, Math.max(0, brand.overall_dsi)) + 0
    : 0;
  const dsiWidth = `${Math.min(100, Math.max(15, safeDsi))}%`;
  const dsiInfo = getDsiSeverityLevel(safeDsi);
  const barColor =
    safeDsi < 50
      ? 'bg-emerald-700'
      : safeDsi < 60
      ? 'bg-amber-700'
      : safeDsi < 65
      ? 'bg-orange-700'
      : 'bg-rose-600';
  const modelCount = Array.isArray(brand?.models) ? brand.models.length : 0;
  const criticalRate = Number.isFinite(brand?.critical_issue_rate)
    ? Math.min(100, Math.max(0, brand.critical_issue_rate)) + 0
    : 0;

  return (
    <button
      type="button"
      onClick={() => onToggle(brand.id)}
      aria-pressed={isSelected}
      aria-label={`${idx + 1}위 ${brand?.name_ko || ''} (${brand?.name_en || ''}), 국가: ${brand?.country || ''}, ${modelCount}개 모델, 치명 결함율 ${criticalRate}%, 평균 DSI ${safeDsi}점 (${dsiInfo.label})${isSelected ? ' (선택됨, 필터 해제하려면 클릭)' : ' (클릭하여 이 브랜드만 필터링)'}`}
      className={`w-full min-h-[44px] text-left p-3 sm:p-4 rounded-2xl border transition cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 ${
        isSelected
          ? 'bg-indigo-50/80 border-indigo-300 ring-2 ring-indigo-200'
          : 'bg-slate-50 hover:bg-slate-100/80 border-slate-200'
      }`}
    >
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1 sm:gap-4 mb-2">
        <span className="flex flex-wrap items-center gap-2">
          <span className="w-6 h-6 shrink-0 rounded-full bg-slate-200 text-slate-800 text-xs font-bold flex items-center justify-center" aria-hidden="true">
            {idx + 1}
          </span>
          <span className="font-bold text-slate-900 text-sm sm:text-base">
            {brand?.name_ko || ''} {brand?.name_en ? `(${brand.name_en})` : ''}
          </span>
          <span className="text-xs text-slate-700 font-normal">
            {brand?.country || ''} · {modelCount}개 모델
          </span>
        </span>
        <span className="flex items-center gap-3 text-xs sm:text-sm">
          <span className="text-slate-700">
            치명 결함율: <strong className="text-rose-800">{criticalRate}%</strong>
          </span>
          <span className="font-black text-slate-900 text-sm sm:text-base">
            DSI {safeDsi}점
          </span>
        </span>
      </div>

      {/* Pure CSS Bar */}
      <span
        aria-hidden="true"
        className="block w-full bg-slate-200 border border-slate-500 rounded-full h-3.5 overflow-hidden relative"
      >
        <span
          className={`block h-full rounded-full transition-all duration-500 motion-reduce:transition-none ${barColor}`}
          style={{ width: dsiWidth }}
        />
      </span>
    </button>
  );
});

interface CategoryShareCardProps {
  cat: DefectCategoryMetadata;
  isSelected: boolean;
  onToggle: (catCode: string) => void;
}

const CategoryShareCard = React.memo(function CategoryShareCard({
  cat,
  isSelected,
  onToggle,
}: CategoryShareCardProps) {
  const color =
    cat?.code && Object.prototype.hasOwnProperty.call(CATEGORY_TAG_COLORS, cat.code)
      ? CATEGORY_TAG_COLORS[cat.code]
      : {
          bg: 'bg-slate-50',
          text: 'text-slate-700',
          border: 'border-slate-200',
        };
  const dotColor =
    cat?.code && Object.prototype.hasOwnProperty.call(CATEGORY_BG_COLORS, cat.code)
      ? CATEGORY_BG_COLORS[cat.code]
      : 'bg-slate-600';
  const sharePct = Number.isFinite(cat?.industry_share_pct)
    ? Math.min(100, Math.max(0, cat.industry_share_pct)) + 0
    : 0;

  return (
    <button
      type="button"
      onClick={() => onToggle(cat.code)}
      aria-pressed={isSelected}
      aria-labelledby={`cat-title-${cat.code}`}
      aria-describedby={`cat-desc-${cat.code} cat-cost-${cat.code}`}
      className={`w-full min-h-[44px] text-left p-4 rounded-2xl border transition cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
        isSelected
          ? 'ring-2 ring-indigo-300 bg-indigo-50/50 border-indigo-300'
          : `${color.bg} ${color.border} hover:shadow-md`
      }`}
    >
      <span className="flex items-center justify-between">
        <span className="flex items-center gap-2">
          <span className={`w-3 h-3 rounded-full ${dotColor} inline-block shadow-sm`} aria-hidden="true" />
          <span id={`cat-title-${cat.code}`} className="font-bold text-sm text-slate-900">{cat.label_ko} ({sharePct}%)</span>
        </span>
        <span className={`text-xs px-2.5 py-0.5 rounded-full font-bold ${color.text} bg-white shadow-sm border ${color.border}`}>
          {sharePct}%
        </span>
      </span>
      <span id={`cat-desc-${cat.code}`} className="block text-xs text-slate-700 mt-2 leading-relaxed">{cat.description || '세부 설명이 등록되지 않았습니다.'}</span>
      <span id={`cat-cost-${cat.code}`} className="block mt-3 pt-2 border-t border-slate-200/60 text-[11px] font-medium text-slate-700">
        평균 예상 수리비: <strong className="text-slate-900">{cat.avg_repair_cost_range || '조사 중'}</strong>
      </span>
    </button>
  );
});

function wrapRadarLabel(label: string): string[] {
  const clean = (label || '').trim();
  if (clean.length <= 11) return [clean];
  const ampIdx = clean.indexOf(' & ');
  if (ampIdx > 0 && ampIdx <= 12) {
    return [clean.slice(0, ampIdx + 2).trim(), clean.slice(ampIdx + 2).trim()];
  }
  const mid = Math.ceil(clean.length / 2);
  let splitIdx = -1;
  let bestDist = Infinity;
  for (let idx = 1; idx < clean.length - 1; idx++) {
    if (clean[idx] === '·' || clean[idx] === ' ') {
      const dist = Math.abs(idx - mid);
      if (dist < bestDist) {
        bestDist = dist;
        splitIdx = idx;
      }
    }
  }
  if (splitIdx > 0) {
    const sepOffset = clean[splitIdx] === '·' ? splitIdx + 1 : splitIdx;
    const first = clean.slice(0, sepOffset).trim();
    const second = clean.slice(sepOffset).trim();
    if (first && second) return [first, second];
  }
  return [clean];
}

interface RepairCostMatrixRowProps {
  item: RepairCostMatrixItem;
}

const RepairCostMatrixRow = React.memo(function RepairCostMatrixRow({ item }: RepairCostMatrixRowProps) {
  const rawModels = Array.isArray(item?.high_risk_models) && item.high_risk_models.length > 0
    ? item.high_risk_models
    : Array.isArray(item?.representative_models)
    ? item.representative_models
    : [];
  const highRiskModels = rawModels.filter((m): m is string => typeof m === 'string' && m.trim().length > 0);

  return (
    <tr className="hover:bg-slate-50 transition group">
      <th
        scope="row"
        className="p-4 font-bold text-slate-900 align-top text-left sm:sticky sm:left-0 bg-white group-hover:bg-slate-50 z-10 shadow-[2px_0_5px_-2px_rgba(0,0,0,0.05)]"
      >
        <div>{item.component_name || '부품명 미지정'}</div>
        <div className="text-[11px] text-slate-700 font-normal mt-1">
          {item.affected_systems || '-'}
        </div>
      </th>
      <td className="p-4 font-extrabold text-rose-800 align-top whitespace-nowrap">
        {item.avg_cost_krw || '-'}
      </td>
      <td className="p-4 text-slate-700 align-top text-xs">
        {item.standard_warranty || '-'}
      </td>
      <td className="p-4 align-top">
        <div className="flex flex-wrap gap-1">
          {highRiskModels.length === 0 ? (
            <span className="text-slate-700 text-xs">전 차종 공통</span>
          ) : (
            highRiskModels.map((m, idx) => (
              <span
                key={`${item.component_name || 'item'}-${m}-${idx}`}
                className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 text-[11px] font-medium"
              >
                {m}
              </span>
            ))
          )}
        </div>
      </td>
      <td className="p-4 text-xs text-slate-700 leading-relaxed align-top">
        <span className="font-semibold text-rose-800 mr-1">주의:</span>
        {sanitizeAndMaskText(item.critical_warning) || '-'}
      </td>
    </tr>
  );
});

// ==========================================
// ROOT DASHBOARD CLIENT COMPONENT
// ==========================================

export default function ReliabilityDashboardClient({ initialData }: ReliabilityDashboardClientProps) {
  const searchParams = useSearchParams();

  // --- Filter States ---
  const [selectedBrand, setSelectedBrand] = useState<string>('ALL');
  const [selectedCategory, setSelectedCategory] = useState<string>('ALL');
  const [selectedVerdict, setSelectedVerdict] = useState<string>('ALL');
  const [selectedYearRange, setSelectedYearRange] = useState<string>('ALL');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const deferredSearchQuery = useDeferredValue(searchQuery);
  const [sortBy, setSortBy] = useState<'DSI_DESC' | 'DSI_ASC' | 'GRADE' | 'NAME'>('DSI_DESC');
  const [activeChartTab, setActiveChartTab] = useState<ChartTabKey>('heatmap');
  const [compareBrandA, setCompareBrandA] = useState<string>('hyundai');
  const [compareBrandB, setCompareBrandB] = useState<string>('tesla');
  const [hoveredRadarCategory, setHoveredRadarCategory] = useState<string | null>(null);
  const [pinnedRadarCategory, setPinnedRadarCategory] = useState<string | null>(null);
  const [focusedRadarCategory, setFocusedRadarCategory] = useState<string | null>(null);
  const [hoveredSvgBrand, setHoveredSvgBrand] = useState<BrandReliability | null>(null);
  const [cellPreview, setCellPreview] = useState<{
    modelName: string;
    year: number;
    verdict: ModelYearVerdict;
    dsi: number;
    primaryDefect: string;
  } | null>(null);
  const [hoveredCell, setHoveredCell] = useState<{
    modelName: string;
    brandName: string;
    year: number;
    verdict: ModelYearVerdict;
    dsi: number;
    primaryDefect: string;
    quote: string;
  } | null>(null);

  // Accessible Focus Management Refs
  const activeTriggerRef = React.useRef<HTMLButtonElement | null>(null);
  const searchInputRef = React.useRef<HTMLInputElement | null>(null);
  const suppressTooltipOnFocusRef = React.useRef<boolean>(false);
  const suppressRadarTooltipOnFocusRef = React.useRef<boolean>(false);

  // Defensive fallbacks for database collections and metadata
  const metadata = useMemo(
    () =>
      initialData?.metadata && typeof initialData.metadata === 'object' && !Array.isArray(initialData.metadata)
        ? initialData.metadata
        : {
            version: '1.0',
            updated_at: '',
            total_records_analyzed: 0,
            brands_count: 0,
            models_count: 0,
            avg_industry_dsi: 0,
          },
    [initialData?.metadata]
  );
  const brands = useMemo(
    () =>
      Array.isArray(initialData?.brands)
        ? initialData.brands.filter((b): b is BrandReliability => Boolean(b && typeof b === 'object' && !Array.isArray(b)))
        : [],
    [initialData?.brands]
  );
  const categories = useMemo(
    () =>
      Array.isArray(initialData?.categories)
        ? initialData.categories.filter((c): c is DefectCategoryMetadata => Boolean(c && typeof c === 'object' && !Array.isArray(c)))
        : [],
    [initialData?.categories]
  );
  const repairCostMatrix = useMemo(
    () =>
      Array.isArray(initialData?.repair_cost_matrix)
        ? initialData.repair_cost_matrix.filter((r): r is RepairCostMatrixItem => Boolean(r && typeof r === 'object' && !Array.isArray(r)))
        : [],
    [initialData?.repair_cost_matrix]
  );

  // Synchronize URL query parameters (?brand=...&category=...)
  useEffect(() => {
    if (!searchParams) return;
    const brandParam = searchParams.get('brand');
    if (brandParam) {
      const resolved = resolveBrandId(brandParam, brands);
      if (resolved && (resolved === 'ALL' || brands.some((b) => b.id === resolved))) {
        setSelectedBrand(resolved);
      }
    }
    const catParam = searchParams.get('category');
    if (catParam) {
      const resolvedCat = resolveCategoryKey(catParam, categories);
      if (resolvedCat) {
        setSelectedCategory(resolvedCat);
      }
    }
  }, [searchParams, brands, categories]);

  // All enriched models loaded from initialData with pre-computed search & filter indexes
  const allModels: IndexedModelItem[] = useMemo(() => {
    const rawModels = initialData ? getAllEnrichedModels(initialData) : [];
    return rawModels.map((m) => {
      const yearEvals = Array.isArray(m.year_evaluations) ? m.year_evaluations : [];
      const categoryMatch = new Set<string>();
      if (m.top_category) {
        categoryMatch.add(m.top_category);
      }

      const verdicts = new Set<ModelYearVerdict>();
      let hasEarlyYear = false;
      let hasMidYear = false;
      let hasLateYear = false;

      const evalTexts: string[] = [];

      for (const y of yearEvals) {
        if (!y || typeof y !== 'object') continue;
        if (y.verdict) verdicts.add(y.verdict);
        if (typeof y.year === 'number' && Number.isFinite(y.year) && y.year > 0) {
          if (y.year <= 2020) hasEarlyYear = true;
          if (y.year >= 2021 && y.year <= 2023) hasMidYear = true;
          if (y.year >= 2024) hasLateYear = true;
        }

        const symptoms = Array.isArray(y.chronic_symptoms) ? y.chronic_symptoms.map((s) => sanitizeAndMaskText(s)).filter(Boolean) : [];
        const cleanDefect = sanitizeAndMaskText(y.primary_defect);
        const cleanQuote = sanitizeAndMaskText(y.raw_quote);
        const defectText = `${cleanDefect} ${symptoms.join(' ')}`.toLowerCase();
        evalTexts.push(defectText);
        if (cleanQuote) evalTexts.push(cleanQuote.toLowerCase());

        for (const [catKey, kws] of CATEGORY_KEYWORD_ENTRIES) {
          if (!categoryMatch.has(catKey)) {
            if (kws.some((kw) => defectText.includes(kw))) {
              categoryMatch.add(catKey);
            }
          }
        }
      }

      const searchCorpus = [
        m.name || '',
        m.brand_name_ko || '',
        m.brand_name_en || '',
        m.segment || '',
        ...evalTexts,
      ]
        .join(' ')
        .normalize('NFC')
        .toLowerCase();

      return {
        ...m,
        _searchIndex: searchCorpus,
        _spacelessIndex: searchCorpus.replace(/\s+/g, ''),
        _categoryMatch: categoryMatch,
        _verdicts: verdicts,
        _hasEarlyYear: hasEarlyYear,
        _hasMidYear: hasMidYear,
        _hasLateYear: hasLateYear,
      };
    });
  }, [initialData]);

  // Pre-indexed evaluation maps per model ID (eliminating redundant Map allocations inside heatmap)
  const modelEvalMaps = useMemo(() => {
    const lookup = new Map<string, Map<number, YearEvaluation>>();
    for (const m of allModels) {
      const mLookup = new Map<number, YearEvaluation>();
      for (const y of m.year_evaluations || []) {
        if (y && typeof y === 'object' && typeof y.year === 'number' && Number.isFinite(y.year) && y.year > 0) {
          mLookup.set(y.year, y);
        }
      }
      lookup.set(m.id, mLookup);
    }
    return lookup;
  }, [allModels]);

  // Unique years for heatmap
  const heatmapYears = useMemo(() => {
    const yearSet = new Set<number>();
    allModels.forEach((m) => {
      (m.year_evaluations || []).forEach((y) => {
        if (y && typeof y === 'object' && typeof y.year === 'number' && Number.isFinite(y.year) && y.year > 0) {
          yearSet.add(y.year);
        }
      });
    });
    return Array.from(yearSet).sort((a, b) => a - b);
  }, [allModels]);

  // Filtered models using pre-computed indexes (zero allocations during filter loop)
  const filteredModels = useMemo(() => {
    const q = deferredSearchQuery.trim().normalize('NFC').toLowerCase().slice(0, 200);
    const qSpaceless = q.replace(/\s+/g, '');
    const queryTokens = q
      ? q
          .split(/\s+/)
          .filter(Boolean)
          .map((tok) => ({
            tok,
            cleanTok: tok.replace(/^#+/, ''),
          }))
      : [];

    return allModels.filter((model) => {
      // Brand filter
      if (selectedBrand !== 'ALL' && model.brand_id !== selectedBrand) {
        return false;
      }

      // Category filter (O(1) Set lookup)
      if (selectedCategory !== 'ALL' && !model._categoryMatch.has(selectedCategory)) {
        return false;
      }

      // Verdict filter (O(1) Set lookup)
      if (selectedVerdict !== 'ALL' && !model._verdicts.has(selectedVerdict as ModelYearVerdict)) {
        return false;
      }

      // Year range filter (O(1) boolean flags)
      if (selectedYearRange === 'EARLY' && !model._hasEarlyYear) return false;
      if (selectedYearRange === 'MID' && !model._hasMidYear) return false;
      if (selectedYearRange === 'LATE' && !model._hasLateYear) return false;

      // Deferred Search query (multi-token search with Korean spacing tolerance)
      if (queryTokens.length > 0) {
        const directMatch =
          model._searchIndex.includes(q) ||
          (Boolean(qSpaceless) && model._spacelessIndex.includes(qSpaceless));
        const tokenMatch =
          directMatch ||
          queryTokens.every(
            ({ tok, cleanTok }) =>
              model._searchIndex.includes(tok) ||
              model._spacelessIndex.includes(tok) ||
              (Boolean(cleanTok) &&
                (model._searchIndex.includes(cleanTok) || model._spacelessIndex.includes(cleanTok)))
          );
        if (!tokenMatch) {
          return false;
        }
      }

      return true;
    });
  }, [
    allModels,
    selectedBrand,
    selectedCategory,
    selectedVerdict,
    selectedYearRange,
    deferredSearchQuery,
  ]);

  // Sorted models with deterministic tie-breakers
  const sortedModels = useMemo(() => {
    const sorted = [...filteredModels];

    if (sortBy === 'DSI_DESC') {
      sorted.sort((a, b) => {
        const dsiA = Number.isFinite(a.avg_dsi) ? Math.min(100, Math.max(0, a.avg_dsi)) + 0 : 0;
        const dsiB = Number.isFinite(b.avg_dsi) ? Math.min(100, Math.max(0, b.avg_dsi)) + 0 : 0;
        if (dsiB !== dsiA) return dsiB - dsiA;
        return (a.name || '').localeCompare(b.name || '', 'ko');
      });
    } else if (sortBy === 'DSI_ASC') {
      sorted.sort((a, b) => {
        const dsiA = Number.isFinite(a.avg_dsi) ? Math.min(100, Math.max(0, a.avg_dsi)) + 0 : 0;
        const dsiB = Number.isFinite(b.avg_dsi) ? Math.min(100, Math.max(0, b.avg_dsi)) + 0 : 0;
        if (dsiA !== dsiB) return dsiA - dsiB;
        return (a.name || '').localeCompare(b.name || '', 'ko');
      });
    } else if (sortBy === 'GRADE') {
      const gradeOrder: Record<string, number> = {
        'A+': 1,
        A: 2,
        B: 3,
        C: 4,
        D: 5,
        F: 6,
      };
      sorted.sort((a, b) => {
        const orderA = Object.prototype.hasOwnProperty.call(gradeOrder, a.overall_grade)
          ? gradeOrder[a.overall_grade]
          : 99;
        const orderB = Object.prototype.hasOwnProperty.call(gradeOrder, b.overall_grade)
          ? gradeOrder[b.overall_grade]
          : 99;
        const diff = orderA - orderB;
        if (diff !== 0) return diff;
        const dsiA = Number.isFinite(a.avg_dsi) ? Math.min(100, Math.max(0, a.avg_dsi)) + 0 : 0;
        const dsiB = Number.isFinite(b.avg_dsi) ? Math.min(100, Math.max(0, b.avg_dsi)) + 0 : 0;
        if (dsiA !== dsiB) return dsiA - dsiB;
        return (a.name || '').localeCompare(b.name || '', 'ko');
      });
    } else if (sortBy === 'NAME') {
      sorted.sort((a, b) => (a.name || '').localeCompare(b.name || '', 'ko'));
    }
    return sorted;
  }, [filteredModels, sortBy]);

  // Sorted brands by overall DSI ascending (best reliability to worst)
  const sortedBrands = useMemo(() => {
    return [...brands].sort((a, b) => {
      const dsiA = Number.isFinite(a.overall_dsi) ? Math.min(100, Math.max(0, a.overall_dsi)) + 0 : 0;
      const dsiB = Number.isFinite(b.overall_dsi) ? Math.min(100, Math.max(0, b.overall_dsi)) + 0 : 0;
      if (dsiA !== dsiB) return dsiA - dsiB;
      return (a.name_ko || '').localeCompare(b.name_ko || '', 'ko');
    });
  }, [brands]);

  // Top defect category computed dynamically with defensive fallback
  const topCategory = useMemo(() => {
    if (!categories.length) return null;
    return [...categories].sort((a, b) => {
      const shareA = Number.isFinite(a.industry_share_pct) ? Math.min(100, Math.max(0, a.industry_share_pct)) + 0 : 0;
      const shareB = Number.isFinite(b.industry_share_pct) ? Math.min(100, Math.max(0, b.industry_share_pct)) + 0 : 0;
      return shareB - shareA;
    })[0];
  }, [categories]);

  // Total category share for safe 100% proportional rendering
  const totalCategoryShare = useMemo(() => {
    return categories.reduce(
      (sum, c) => sum + (Number.isFinite(c.industry_share_pct) ? Math.min(100, Math.max(0, c.industry_share_pct)) + 0 : 0),
      0
    );
  }, [categories]);

  // Brand SVG dynamic dimensions and accessible description
  const brandSvgHeight = useMemo(() => {
    return Math.max(140, 30 + sortedBrands.length * 52 + 45);
  }, [sortedBrands.length]);

  const brandSvgDesc = useMemo(() => {
    if (!sortedBrands.length) return '브랜드별 종합 결함 심각도 지수 시각화 차트입니다.';
    const bestBrand = sortedBrands[0];
    const worstBrand = sortedBrands[sortedBrands.length - 1];
    const bestDsi = Number.isFinite(bestBrand?.overall_dsi) ? Math.min(100, Math.max(0, bestBrand.overall_dsi)) + 0 : 0;
    const worstDsi = Number.isFinite(worstBrand?.overall_dsi) ? Math.min(100, Math.max(0, worstBrand.overall_dsi)) + 0 : 0;
    return `${sortedBrands.length}대 전기차 제조사별 결함 심각도 지수(DSI 0~100점, 낮을수록 우수) 수평 막대 차트입니다. 최저(최우수) DSI는 ${bestBrand?.name_ko || ''}(${bestDsi}점), 최고(주의) DSI는 ${worstBrand?.name_ko || ''}(${worstDsi}점)입니다. 아래에 전체 브랜드별 스크린 리더용 데이터 표가 제공됩니다.`;
  }, [sortedBrands]);

  // Brand comparison selected objects
  const brandAObj = useMemo(
    () => brands.find((b) => b.id === compareBrandA) || brands[0] || null,
    [brands, compareBrandA]
  );
  const brandBObj = useMemo(
    () => brands.find((b) => b.id === compareBrandB) || brands[1] || brands[0] || null,
    [brands, compareBrandB]
  );

  const RADAR_CX = 250;
  const RADAR_CY = 235;
  const RADAR_RADIUS = 104;
  const RADAR_MAX_VAL = 55;

  // Radar chart axes and coordinates computation
  const radarAxes = useMemo(() => {
    if (!categories.length) return [];
    const cx = RADAR_CX;
    const cy = RADAR_CY;
    const radius = RADAR_RADIUS;
    const maxVal = RADAR_MAX_VAL; // 55% percentage ceiling

    return categories.map((cat, i) => {
      const angle = (i * 2 * Math.PI) / categories.length - Math.PI / 2;
      const cos = Math.cos(angle);
      const sin = Math.sin(angle);

      const distA =
        brandAObj?.category_distribution &&
        cat?.code &&
        Object.prototype.hasOwnProperty.call(brandAObj.category_distribution, cat.code)
          ? brandAObj.category_distribution[cat.code]
          : undefined;
      const distB =
        brandBObj?.category_distribution &&
        cat?.code &&
        Object.prototype.hasOwnProperty.call(brandBObj.category_distribution, cat.code)
          ? brandBObj.category_distribution[cat.code]
          : undefined;

      const rawShareA = typeof distA === 'object' && distA ? Number(distA.percentage) : 0;
      const shareA = Number.isFinite(rawShareA) ? Math.max(0, rawShareA) : 0;
      const rawCountA = typeof distA === 'object' && distA ? Number(distA.count) : 0;
      const countA = Number.isFinite(rawCountA) ? Math.max(0, Math.floor(rawCountA)) : 0;

      const rawShareB = typeof distB === 'object' && distB ? Number(distB.percentage) : 0;
      const shareB = Number.isFinite(rawShareB) ? Math.max(0, rawShareB) : 0;
      const rawCountB = typeof distB === 'object' && distB ? Number(distB.count) : 0;
      const countB = Number.isFinite(rawCountB) ? Math.max(0, Math.floor(rawCountB)) : 0;

      const indShare = Number.isFinite(cat.industry_share_pct) ? Math.max(0, cat.industry_share_pct) : 0;

      const rA = (Math.min(maxVal, Math.max(0, shareA)) / maxVal) * radius;
      const rB = (Math.min(maxVal, Math.max(0, shareB)) / maxVal) * radius;
      const rInd = (Math.min(maxVal, Math.max(0, indShare)) / maxVal) * radius;

      let labelX = cx + (radius + 24) * cos;
      const labelY = cy + (radius + 20) * sin;
      let textAnchor: 'start' | 'middle' | 'end' = 'middle';
      if (cos > 0.3) {
        textAnchor = 'start';
        labelX = cx + (radius + 14) * cos;
      } else if (cos < -0.3) {
        textAnchor = 'end';
        labelX = cx + (radius + 14) * cos;
      }

      return {
        code: cat.code,
        label: cat.label_ko,
        description: cat.description || '',
        avgCost: cat.avg_repair_cost_range || '',
        angle,
        cos,
        sin,
        axisX: cx + radius * cos,
        axisY: cy + radius * sin,
        labelX,
        labelY,
        textAnchor,
        shareA,
        countA,
        shareB,
        countB,
        indShare,
        xA: cx + rA * cos,
        yA: cy + rA * sin,
        xB: cx + rB * cos,
        yB: cy + rB * sin,
        xInd: cx + rInd * cos,
        yInd: cy + rInd * sin,
      };
    });
  }, [categories, brandAObj, brandBObj]);

  const radarRings = useMemo(() => {
    if (!categories.length) return [];
    const cx = RADAR_CX;
    const cy = RADAR_CY;
    const radius = RADAR_RADIUS;
    const maxVal = RADAR_MAX_VAL;
    const steps = [10, 20, 30, 40, 50];

    return steps.map((pct) => {
      const r = (pct / maxVal) * radius;
      const points = categories
        .map((_, i) => {
          const angle = (i * 2 * Math.PI) / categories.length - Math.PI / 2;
          return `${(cx + r * Math.cos(angle)).toFixed(1)},${(cy + r * Math.sin(angle)).toFixed(1)}`;
        })
        .join(' ');
      return { pct, points, r };
    });
  }, [categories]);

  const polygonPointsA = useMemo(
    () => radarAxes.map((a) => `${a.xA.toFixed(1)},${a.yA.toFixed(1)}`).join(' '),
    [radarAxes]
  );
  const polygonPointsB = useMemo(
    () => radarAxes.map((a) => `${a.xB.toFixed(1)},${a.yB.toFixed(1)}`).join(' '),
    [radarAxes]
  );
  const polygonPointsInd = useMemo(
    () => radarAxes.map((a) => `${a.xInd.toFixed(1)},${a.yInd.toFixed(1)}`).join(' '),
    [radarAxes]
  );

  const activeRadarCode = pinnedRadarCategory ?? hoveredRadarCategory;

  const activeRadarItem = useMemo(
    () => radarAxes.find((a) => a.code === activeRadarCode) || null,
    [radarAxes, activeRadarCode]
  );

  const radarSvgDesc = useMemo(() => {
    if (!brandAObj || !brandBObj) return '두 제조사의 6대 결함 부문 레이더 차트 비교입니다.';
    const dsiA = Number.isFinite(brandAObj.overall_dsi)
      ? Math.min(100, Math.max(0, brandAObj.overall_dsi)) + 0
      : 0;
    const dsiB = Number.isFinite(brandBObj.overall_dsi)
      ? Math.min(100, Math.max(0, brandBObj.overall_dsi)) + 0
      : 0;
    return `${brandAObj.name_ko}(DSI ${dsiA}점, 청색)와 ${brandBObj.name_ko}(DSI ${dsiB}점, 적색)의 6대 결함 부문(배터리, 구동계, 소프트웨어, 조립품질, 수리비, 혹한기) 점유율을 회색 산업 평균선과 대조한 방사형 레이더 차트입니다. 아래에 상세 비교 데이터 표가 제공됩니다.`;
  }, [brandAObj, brandBObj]);

  // Stabilized Callback Handlers
  const resetFilters = useCallback(() => {
    setSelectedBrand('ALL');
    setSelectedCategory('ALL');
    setSelectedVerdict('ALL');
    setSelectedYearRange('ALL');
    setSearchQuery('');
    setSortBy('DSI_DESC');
  }, []);

  const handleChartTabKeyDown = useCallback((e: React.KeyboardEvent, currentIndex: number) => {
    const count = CHART_TABS.length;
    let nextIndex = -1;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
      e.preventDefault();
      nextIndex = (currentIndex + 1) % count;
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
      e.preventDefault();
      nextIndex = (currentIndex - 1 + count) % count;
    } else if (e.key === 'Home') {
      e.preventDefault();
      nextIndex = 0;
    } else if (e.key === 'End') {
      e.preventDefault();
      nextIndex = count - 1;
    }
    if (nextIndex !== -1) {
      const nextTab = CHART_TABS[nextIndex].id;
      setActiveChartTab(nextTab);
      document.getElementById(`chart-tab-${nextTab}`)?.focus();
    }
  }, []);

  const handleCellClick = useCallback(
    (
      cell: {
        modelName: string;
        brandName: string;
        year: number;
        verdict: ModelYearVerdict;
        dsi: number;
        primaryDefect: string;
        quote: string;
      },
      triggerEl?: HTMLButtonElement | null
    ) => {
      activeTriggerRef.current = triggerEl || (document.activeElement as HTMLButtonElement | null);
      setHoveredCell(cell);
    },
    []
  );

  const handleCloseCell = useCallback(() => {
    setHoveredCell(null);
    if (activeTriggerRef.current?.isConnected && typeof activeTriggerRef.current.focus === 'function') {
      activeTriggerRef.current.focus();
    } else {
      document.getElementById('chart-tabpanel')?.focus();
    }
  }, []);

  // Clear stale heatmap overlays when switching away from heatmap tab
  useEffect(() => {
    if (activeChartTab !== 'heatmap') {
      setHoveredCell(null);
      setCellPreview(null);
    }
    if (activeChartTab !== 'brand_ranking') {
      setHoveredSvgBrand(null);
    }
    if (activeChartTab !== 'brand_compare') {
      setHoveredRadarCategory(null);
      setPinnedRadarCategory(null);
      setFocusedRadarCategory(null);
    }
  }, [activeChartTab]);

  // Focus detail dialog when opened
  useEffect(() => {
    if (hoveredCell) {
      document.getElementById('heatmap-detail-card')?.focus();
    }
  }, [hoveredCell]);

  // Escape key listener for accessible dismissal of detail card with focus return
  const hasHoveredCell = Boolean(hoveredCell);
  useEffect(() => {
    if (!hasHoveredCell || activeChartTab !== 'heatmap') return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        handleCloseCell();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [hasHoveredCell, activeChartTab, handleCloseCell]);

  const focusRadarAxisWithoutTooltip = useCallback((targetId: string) => {
    const axisEl = document.getElementById(targetId);
    if (!axisEl) return;
    suppressRadarTooltipOnFocusRef.current = true;
    try {
      axisEl.focus();
    } finally {
      suppressRadarTooltipOnFocusRef.current = false;
    }
  }, []);

  // Escape key listener to unpin active radar category
  const hasActiveRadar = Boolean(pinnedRadarCategory || hoveredRadarCategory);
  useEffect(() => {
    if (!hasActiveRadar || activeChartTab !== 'brand_compare') return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        const wasInTooltip = Boolean(
          document.activeElement &&
            document.getElementById('radar-compare-tooltip')?.contains(document.activeElement)
        );
        const returnFocusId = activeRadarCode ? `radar-axis-${activeRadarCode}` : null;
        setPinnedRadarCategory(null);
        setHoveredRadarCategory(null);
        if (wasInTooltip && returnFocusId) {
          focusRadarAxisWithoutTooltip(returnFocusId);
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [hasActiveRadar, activeChartTab, activeRadarCode, focusRadarAxisWithoutTooltip]);

  // Escape key listener to dismiss hovered SVG brand detail card
  const hoveredSvgBrandId = hoveredSvgBrand?.id || null;
  useEffect(() => {
    if (!hoveredSvgBrandId || activeChartTab !== 'brand_ranking') return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        const wasInTooltip = Boolean(
          document.activeElement &&
            document.getElementById('brand-dsi-svg-tooltip')?.contains(document.activeElement)
        );
        setHoveredSvgBrand(null);
        if (wasInTooltip) {
          const barEl = document.getElementById(`brand-dsi-bar-${hoveredSvgBrandId}`);
          if (barEl) {
            suppressTooltipOnFocusRef.current = true;
            try {
              barEl.focus();
            } finally {
              suppressTooltipOnFocusRef.current = false;
            }
          }
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [hoveredSvgBrandId, activeChartTab]);

  const handleBrandToggle = useCallback((brandId: string) => {
    if (!brandId) return;
    setSelectedBrand((prev) => (prev === brandId ? 'ALL' : brandId));
  }, []);

  const handleCategoryToggle = useCallback((catCode: string) => {
    setSelectedCategory((prev) => (prev === catCode ? 'ALL' : catCode));
  }, []);

  const hasActiveFilter =
    selectedBrand !== 'ALL' ||
    selectedCategory !== 'ALL' ||
    selectedVerdict !== 'ALL' ||
    selectedYearRange !== 'ALL' ||
    searchQuery.trim() !== '';

  // Memoize heavy card & matrix grids so transient hover/preview states skip array recreation
  const renderedHeatmapRows = useMemo(
    () =>
      allModels.map((model, idx) => (
        <HeatmapRow
          key={model.id || `${model.brand_id}-${model.name}-${idx}`}
          model={model}
          evalMap={modelEvalMaps.get(model.id)}
          heatmapYears={heatmapYears}
          selectedYear={
            hoveredCell?.modelName === model.name && hoveredCell?.brandName === model.brand_name_ko
              ? hoveredCell.year
              : null
          }
          onCellClick={handleCellClick}
          onCellHover={setCellPreview}
        />
      )),
    [allModels, modelEvalMaps, heatmapYears, hoveredCell?.modelName, hoveredCell?.brandName, hoveredCell?.year, handleCellClick]
  );

  const renderedModelCards = useMemo(
    () => sortedModels.map((model, idx) => <ModelCardItem key={model.id || `${model.brand_id}-${model.name}-${idx}`} model={model} />),
    [sortedModels]
  );

  const renderedRepairCostRows = useMemo(
    () =>
      repairCostMatrix.map((item, idx) => (
        <RepairCostMatrixRow key={`${item.component_name || 'repair'}-${idx}`} item={item} />
      )),
    [repairCostMatrix]
  );

  // Single-pass memoized evaluation statistics
  const { totalEvaluationsCount, avoidEvaluationsCount, avoidPercentage } = useMemo(() => {
    let total = 0;
    let avoid = 0;
    for (const m of allModels) {
      if (Array.isArray(m.year_evaluations)) {
        for (const y of m.year_evaluations) {
          if (!y || typeof y !== 'object') continue;
          total++;
          if (y.verdict === 'AVOID') avoid++;
        }
      }
    }
    const rawRatio = total > 0 ? (avoid / total) * 100 : 0;
    return {
      totalEvaluationsCount: total,
      avoidEvaluationsCount: avoid,
      avoidPercentage: Number.isFinite(rawRatio) ? rawRatio.toFixed(1) : '0.0',
    };
  }, [allModels]);

  return (
    <div className="space-y-12">
      {/* 1. HERO HEADER WITH KPI METRICS */}
      <section aria-labelledby="reliability-hero-heading" className="bg-slate-900 text-white rounded-3xl p-6 sm:p-10 shadow-xl border border-slate-800">
        <div className="max-w-3xl space-y-3">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-blue-500/20 text-blue-300 text-xs font-semibold border border-blue-400/30">
            <span aria-hidden="true">🛡️</span>
            <span>중고 전기차 구매자 필수 검증 지침</span>
          </div>
          <h1 id="reliability-hero-heading" className="text-3xl sm:text-4xl font-black tracking-tight leading-tight">
            전기차 연식별 결함 트렌드 &amp; 신뢰성 지수(DSI)
          </h1>
          <p className="text-sm sm:text-base text-slate-300 leading-relaxed">
            배터리 화재·열폭주, ICCU 폭파 및 동력 상실, 혹한기 히트펌프 고착 등 1,280여 건의 실차주 결함 제보 데이터를 분석하여 연식별 &quot;안심 추천(BUY SAFE)&quot;, &quot;주의(CAUTION)&quot;, &quot;구매 회피(AVOID)&quot; 판정을 제공합니다.
          </p>
          <div className="text-xs text-slate-300 flex items-center gap-2 pt-1">
            <span>최종 데이터 동기화:</span>
            <ClientTimestamp
              isoString={metadata?.updated_at || null}
              className="text-slate-200 font-mono"
            />
          </div>
        </div>

        {/* KPI Score Cards */}
        <h2 className="sr-only">주요 결함 통계 지표 요약 (KPI)</h2>

        {/* Visually hidden data summary table for screen readers */}
        <div className="sr-only">
          <table aria-label="주요 결함 통계 핵심 지표 (KPI) 요약 표">
            <caption>전기차 신뢰성 통계 주요 핵심 지표 (KPI)</caption>
            <thead>
              <tr>
                <th scope="col">지표 항목</th>
                <th scope="col">측정 수치</th>
                <th scope="col">상세 설명</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">분석 결함 제보</th>
                <td>{(Number.isFinite(metadata?.total_records_analyzed) ? Math.max(0, Math.floor(metadata.total_records_analyzed)) + 0 : 0).toLocaleString('ko-KR')}건</td>
                <td>{brands.length}개 브랜드 · {metadata.models_count || allModels.length}개 모델 조사</td>
              </tr>
              <tr>
                <th scope="row">산업 평균 DSI 점수</th>
                <td>{Number.isFinite(metadata?.avg_industry_dsi) ? Math.min(100, Math.max(0, metadata.avg_industry_dsi)) + 0 : 0} / 100점</td>
                <td>결함 심각도 지수 (높을수록 위험)</td>
              </tr>
              <tr>
                <th scope="row">구매 회피 (AVOID) 연식</th>
                <td>{avoidPercentage}%</td>
                <td>총 {totalEvaluationsCount}개 중 {avoidEvaluationsCount}개 연식 위험</td>
              </tr>
              <tr>
                <th scope="row">최다 결함 발생 부문</th>
                <td>{topCategory ? `${Number.isFinite(topCategory.industry_share_pct) ? Math.min(100, Math.max(0, topCategory.industry_share_pct)) + 0 : 0}%` : '0%'}</td>
                <td>{topCategory ? topCategory.label_ko : '데이터 없음'}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mt-8 pt-8 border-t border-slate-800">
          <div
            role="region"
            aria-labelledby="kpi-records-heading"
            aria-describedby="kpi-records-desc"
            className="bg-slate-800/80 backdrop-blur rounded-2xl p-4 sm:p-5 border border-slate-700"
          >
            <h3 id="kpi-records-heading" className="text-xs sm:text-sm text-slate-300 font-medium">분석 결함 제보</h3>
            <div className="text-2xl sm:text-3xl font-black text-white mt-1">
              {(Number.isFinite(metadata?.total_records_analyzed) ? Math.max(0, Math.floor(metadata.total_records_analyzed)) + 0 : 0).toLocaleString('ko-KR')}건
            </div>
            <div id="kpi-records-desc" className="text-xs text-blue-300 mt-1 font-medium">
              {brands.length}개 브랜드 · {metadata.models_count || allModels.length}개 모델 조사
            </div>
          </div>

          <div
            role="region"
            aria-labelledby="kpi-dsi-heading"
            aria-describedby="kpi-dsi-desc"
            className="bg-slate-800/80 backdrop-blur rounded-2xl p-4 sm:p-5 border border-slate-700"
          >
            <h3 id="kpi-dsi-heading" className="text-xs sm:text-sm text-slate-300 font-medium">산업 평균 DSI 점수</h3>
            <div className="text-2xl sm:text-3xl font-black text-amber-400 mt-1">
              {Number.isFinite(metadata?.avg_industry_dsi) ? Math.min(100, Math.max(0, metadata.avg_industry_dsi)) + 0 : 0}
              <span className="text-sm font-normal text-slate-300 ml-1">/ 100</span>
            </div>
            <div id="kpi-dsi-desc" className="text-xs text-amber-300 mt-1 font-medium">
              결함 심각도 지수 (높을수록 위험)
            </div>
          </div>

          <div
            role="region"
            aria-labelledby="kpi-avoid-heading"
            aria-describedby="kpi-avoid-desc"
            className="bg-slate-800/80 backdrop-blur rounded-2xl p-4 sm:p-5 border border-slate-700"
          >
            <h3 id="kpi-avoid-heading" className="text-xs sm:text-sm text-slate-300 font-medium">구매 회피 (AVOID) 연식</h3>
            <div className="text-2xl sm:text-3xl font-black text-rose-300 mt-1">
              {avoidPercentage}%
            </div>
            <div id="kpi-avoid-desc" className="text-xs text-rose-300 mt-1 font-medium">
              총 {totalEvaluationsCount}개 중 {avoidEvaluationsCount}개 연식 위험
            </div>
          </div>

          <div
            role="region"
            aria-labelledby="kpi-category-heading"
            aria-describedby="kpi-category-desc"
            className="bg-slate-800/80 backdrop-blur rounded-2xl p-4 sm:p-5 border border-slate-700"
          >
            <h3 id="kpi-category-heading" className="text-xs sm:text-sm text-slate-300 font-medium">최다 결함 발생 부문</h3>
            <div className="text-2xl sm:text-3xl font-black text-emerald-400 mt-1">
              {topCategory ? `${Number.isFinite(topCategory.industry_share_pct) ? Math.min(100, Math.max(0, topCategory.industry_share_pct)) + 0 : 0}%` : '0%'}
            </div>
            <div id="kpi-category-desc" className="text-xs text-emerald-300 mt-1 font-medium">
              {topCategory ? topCategory.label_ko : '데이터 없음'}
            </div>
          </div>
        </div>
      </section>

      {/* 2. VISUAL CHARTS SECTION (PURE CSS/SVG) */}
      <section aria-labelledby="charts-center-heading" className="bg-white rounded-3xl p-6 sm:p-8 shadow-sm border border-slate-200">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-6 border-b border-slate-100">
          <div>
            <h2 id="charts-center-heading" className="text-2xl font-bold text-slate-900 tracking-tight flex items-center gap-2">
              <span aria-hidden="true">📈</span>
              <span>데이터 시각화 차트 센터</span>
            </h2>
            <p className="text-sm text-slate-700 mt-1">
              연식별 위험 매트릭스, 9대 브랜드 결함 랭킹, 부문별 비중을 실시간으로 확인하세요.
            </p>
          </div>

          {/* Chart Tab Selector */}
          <div role="tablist" aria-label="데이터 시각화 차트 선택" className="inline-flex max-w-full overflow-x-auto bg-slate-100 p-1.5 rounded-xl self-start sm:self-auto">
            {CHART_TABS.map((tab, idx) => {
              const isSelected = activeChartTab === tab.id;
              return (
                <button
                  key={tab.id}
                  id={`chart-tab-${tab.id}`}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  aria-controls="chart-tabpanel"
                  tabIndex={isSelected ? 0 : -1}
                  onKeyDown={(e) => handleChartTabKeyDown(e, idx)}
                  onClick={() => setActiveChartTab(tab.id)}
                  className={`px-3.5 py-1.5 min-h-[44px] inline-flex items-center justify-center whitespace-nowrap shrink-0 text-xs sm:text-sm font-semibold rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                    isSelected
                      ? 'bg-white text-indigo-700 shadow-sm'
                      : 'text-slate-700 hover:text-slate-900'
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>
        </div>

        <div
          id="chart-tabpanel"
          role="tabpanel"
          aria-labelledby={`chart-tab-${activeChartTab}`}
          tabIndex={0}
          className="mt-6 focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:outline-none rounded-2xl"
        >
          {/* TAB 1: MODEL-YEAR RISK HEATMAP */}
          {activeChartTab === 'heatmap' && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div id="heatmap-instructions" className="font-medium text-slate-700 flex items-center gap-1.5">
                  <span aria-hidden="true">💡</span>
                  <span>셀을 클릭하거나 엔터키를 누르면 해당 연식의 결함 증상과 차주 코멘트를 확인하실 수 있습니다. (닫기: ESC)</span>
                </div>
                <ul
                  aria-label="히트맵 판정 범례"
                  className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-slate-700 font-semibold list-none m-0 p-0"
                >
                  <li className="flex items-center gap-1.5">
                    <span className="w-3 h-3 rounded-full bg-rose-700 inline-block shadow-sm" aria-hidden="true" />
                    <span>회피 (AVOID)</span>
                  </li>
                  <li className="flex items-center gap-1.5">
                    <span className="w-3 h-3 rounded-full bg-amber-400 inline-block shadow-sm" aria-hidden="true" />
                    <span>주의 (CAUTION)</span>
                  </li>
                  <li className="flex items-center gap-1.5">
                    <span className="w-3 h-3 rounded-full bg-emerald-700 inline-block shadow-sm" aria-hidden="true" />
                    <span>추천 (SAFE)</span>
                  </li>
                  <li className="flex items-center gap-1.5">
                    <span className="w-3 h-3 rounded-full bg-slate-200 border border-slate-300 inline-block" aria-hidden="true" />
                    <span className="text-slate-700 font-medium">미출시</span>
                  </li>
                </ul>
              </div>

              {/* Heatmap Grid Wrapper */}
              <div
                tabIndex={0}
                role="region"
                aria-label="연식별 전기차 신뢰성 및 결함 심각도 매트릭스 표 스크롤 영역"
                className="overflow-x-auto table-scroll-container border border-slate-200 rounded-2xl focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
              >
                <div className="sm:hidden sticky left-0 flex items-center justify-between px-3 py-1.5 text-[11px] font-medium text-slate-600 bg-slate-50 border-b border-slate-200 select-none" aria-hidden="true"><span>← 좌우로 밀어서 {heatmapYears.length > 0 ? `${heatmapYears[0]}~${heatmapYears[heatmapYears.length - 1]} ` : ''}전 연식 확인</span><span className="text-[10px] text-blue-700 font-semibold">가로 스크롤 ↔</span></div>
                <table
                  className="w-full min-w-[680px] text-left text-xs sm:text-sm border-collapse"
                  aria-label="연식별 전기차 신뢰성 및 결함 심각도(DSI) 매트릭스"
                  aria-describedby="heatmap-instructions"
                >
                  <caption className="sr-only">
                    연식별 전기차 신뢰성 및 결함 심각도(DSI) 매트릭스 - 모델별{' '}
                    {heatmapYears.length > 0
                      ? `${heatmapYears[0]}년부터 ${heatmapYears[heatmapYears.length - 1]}년까지의`
                      : '전 연식'}{' '}
                    구매 권장(SAFE), 주의(CAUTION), 회피(AVOID) 평가 현황. 셀의 숫자는 0~100점의 DSI 결함 심각도 점수이며 클릭 시 세부 결함 증상과 리콜 링크가 표시됩니다.
                  </caption>
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200">
                      <th scope="col" className="p-3 font-semibold text-slate-700 min-w-[140px] sticky left-0 bg-slate-50 z-10">
                        모델명
                      </th>
                      <th scope="col" className="p-3 font-semibold text-slate-700 min-w-[70px]">브랜드</th>
                      {heatmapYears.length === 0 ? (
                        <th scope="col" className="p-3 font-semibold text-slate-700 text-center">연식</th>
                      ) : (
                        heatmapYears.map((yr) => (
                          <th key={yr} scope="col" className="p-3 font-semibold text-slate-700 text-center min-w-[60px]">
                            {yr}
                          </th>
                        ))
                      )}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {allModels.length === 0 ? (
                      <tr>
                        <td colSpan={Math.max(3, heatmapYears.length + 2)} className="p-8 text-center text-slate-700 text-sm">
                          등록된 연식별 결함 데이터가 없습니다.
                        </td>
                      </tr>
                    ) : (
                      renderedHeatmapRows
                    )}
                  </tbody>
                </table>
              </div>

              {/* Heatmap Cell Instant Hover Preview Tooltip */}
              <div
                className={
                  cellPreview && !hoveredCell
                    ? 'p-3 bg-slate-900 text-white rounded-xl border border-slate-700 shadow-md text-xs flex flex-wrap items-center justify-between gap-2 animate-fade-in motion-reduce:animate-none'
                    : 'sr-only !m-0'
                }
              >
                {cellPreview && !hoveredCell && (
                  <>
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-blue-300">{cellPreview.modelName} ({cellPreview.year}년식)</span>
                      <span
                        className={`px-2 py-0.5 rounded-full font-bold text-[10px] ${
                          cellPreview.verdict === 'AVOID'
                            ? 'bg-rose-500/30 text-rose-200 border border-rose-500/50'
                            : cellPreview.verdict === 'CAUTION'
                            ? 'bg-amber-400/30 text-amber-100 border border-amber-400/50'
                            : 'bg-emerald-500/30 text-emerald-200 border border-emerald-500/50'
                        }`}
                      >
                        {cellPreview.verdict} (DSI {cellPreview.dsi}점)
                      </span>
                      <span className="text-slate-300 hidden sm:inline">주요 결함: {cellPreview.primaryDefect}</span>
                    </div>
                    <span className="text-[11px] text-blue-300 font-medium">클릭 시 리콜 상세 및 공임 열람 ↵</span>
                  </>
                )}
              </div>

              {/* Heatmap Detail Dialog (if selected) */}
              {hoveredCell && (
                <div
                  id="heatmap-detail-card"
                  role="dialog"
                  aria-modal="false"
                  aria-labelledby="heatmap-dialog-title"
                  aria-describedby="heatmap-dialog-desc"
                  tabIndex={-1}
                  className="p-4 bg-slate-900 text-white rounded-2xl border border-slate-700 shadow-xl animate-fade-in motion-reduce:animate-none flex flex-col sm:flex-row justify-between gap-4 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                >
                  <div className="space-y-1 max-w-2xl">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 id="heatmap-dialog-title" className="font-bold text-base text-blue-300">
                        {hoveredCell.brandName} {hoveredCell.modelName} ({hoveredCell.year}년식)
                      </h3>
                      <span
                        className={`text-xs px-2 py-0.5 rounded-full font-bold ${
                          hoveredCell.verdict === 'AVOID'
                            ? 'bg-rose-500/30 text-rose-200 border border-rose-500/50'
                            : hoveredCell.verdict === 'CAUTION'
                            ? 'bg-amber-400/30 text-amber-100 border border-amber-400/50'
                            : 'bg-emerald-500/30 text-emerald-200 border border-emerald-500/50'
                        }`}
                      >
                        {hoveredCell.verdict} (DSI {hoveredCell.dsi}점)
                      </span>
                    </div>
                    <p id="heatmap-dialog-desc" className="text-sm text-slate-200 font-medium flex items-center gap-1">
                      <span aria-hidden="true">⚠️</span>
                      <span>주요 결함: {hoveredCell.primaryDefect}</span>
                    </p>
                    {hoveredCell.quote && (
                      <p className="text-xs text-slate-300 italic">
                        &quot;{hoveredCell.quote}&quot;
                      </p>
                    )}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <Link
                      href={`/recall-portal?model=${encodeURIComponent(hoveredCell.modelName || '')}&brand=${encodeURIComponent(hoveredCell.brandName || '')}`}
                      prefetch={false}
                      className="px-3 py-1.5 min-h-[44px] bg-blue-600 hover:bg-blue-700 text-white rounded-xl text-xs font-semibold transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 inline-flex items-center gap-1"
                    >
                      <span>공식 리콜 조회</span>
                      <span aria-hidden="true">&rarr;</span>
                    </Link>
                    <button
                      type="button"
                      onClick={handleCloseCell}
                      aria-label="결함 세부정보 닫기 (Esc)"
                      className="px-3 py-1.5 min-w-[44px] min-h-[44px] inline-flex items-center justify-center bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-xl text-xs font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                    >
                      닫기
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB 2: BRAND DSI RANKING COMPARATIVE CHART */}
          {activeChartTab === 'brand_ranking' && (
            <div className="space-y-6">
              <div className="text-xs text-slate-700 leading-relaxed">
                9대 브랜드의 전체 제보와 심각도를 종합 산출한 Defect Severity Index (DSI) 랭킹입니다. 점수가 낮을수록 내구성이 우수하고 결함 발생 빈도가 적음을 나타냅니다.
              </div>

              {/* DSI Severity Color Legend */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3.5 bg-slate-50 border border-slate-200 rounded-xl text-xs">
                <span id="dsi-legend-title" className="font-bold text-slate-800">DSI 위험도 기준:</span>
                <ul
                  aria-labelledby="dsi-legend-title"
                  className="flex flex-wrap items-center gap-4 text-xs font-semibold list-none m-0 p-0"
                >
                  <li className="flex items-center gap-1.5 text-slate-800">
                    <span className="w-3 h-3 rounded-full bg-emerald-700 inline-block shadow-sm" aria-hidden="true" />
                    <span>안전 (&lt;50점)</span>
                  </li>
                  <li className="flex items-center gap-1.5 text-slate-800">
                    <span className="w-3 h-3 rounded-full bg-amber-700 inline-block shadow-sm" aria-hidden="true" />
                    <span>보통 (50~59점)</span>
                  </li>
                  <li className="flex items-center gap-1.5 text-slate-800">
                    <span className="w-3 h-3 rounded-full bg-orange-700 inline-block shadow-sm" aria-hidden="true" />
                    <span>주의 (60~64점)</span>
                  </li>
                  <li className="flex items-center gap-1.5 text-slate-800">
                    <span className="w-3 h-3 rounded-full bg-rose-600 inline-block shadow-sm" aria-hidden="true" />
                    <span>위험 (65점 이상)</span>
                  </li>
                </ul>
              </div>

              {/* SVG Horizontal Comparative Bar Chart */}
              {sortedBrands.length === 0 ? (
                <div className="p-8 text-center text-slate-300 bg-slate-900 border border-slate-800 rounded-2xl text-sm">
                  브랜드별 DSI 결함 통계 데이터가 없습니다.
                </div>
              ) : (
                <div
                  tabIndex={0}
                  role="region"
                  aria-label="브랜드별 DSI 결함 심각도 지수 시각화 차트 스크롤 영역"
                  onMouseLeave={() => setHoveredSvgBrand(null)}
                  onBlur={(e) => {
                    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                      setHoveredSvgBrand(null);
                    }
                  }}
                  className="w-full overflow-x-auto table-scroll-container border border-slate-800 rounded-2xl p-4 sm:p-6 bg-slate-900 text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 shadow-inner"
                >
                  <div className="sm:hidden sticky left-0 flex items-center justify-between pb-2 mb-2 text-[11px] font-medium text-slate-300 border-b border-slate-800 select-none" aria-hidden="true"><span>← 좌우로 밀어서 9대 브랜드 비교</span><span className="text-[10px] text-blue-300 font-semibold">차트 스크롤 ↔</span></div>
                  <svg
                    className="w-full min-w-[640px] h-auto select-none"
                    viewBox={`0 0 680 ${brandSvgHeight}`}
                    width="680"
                    height={brandSvgHeight}
                    role="group"
                    aria-labelledby="brand-dsi-svg-title brand-dsi-svg-desc"
                  >
                    <title id="brand-dsi-svg-title">
                      전기차 9대 제조사 브랜드별 결함 심각도 지수(DSI) 비교 차트
                    </title>
                    <desc id="brand-dsi-svg-desc">
                      {brandSvgDesc}
                    </desc>

                    {/* Grid Lines & Scale Marks */}
                    <g aria-hidden="true">
                      {[0, 25, 50, 75, 100].map((val) => {
                        const x = 120 + (val / 100) * 480;
                        return (
                          <g key={val}>
                            <line
                              x1={x}
                              y1={15}
                              x2={x}
                              y2={brandSvgHeight - 45}
                              stroke="#64748b"
                              strokeDasharray={val === 50 ? '0' : '3 3'}
                              strokeWidth={val === 50 ? '1.5' : '1'}
                            />
                            <text
                              x={x}
                              y={brandSvgHeight - 25}
                              textAnchor="middle"
                              fill="#cbd5e1"
                              fontSize="10"
                              fontWeight="bold"
                            >
                              {val === 50 ? '50 (안전기준)' : `${val}점`}
                            </text>
                          </g>
                        );
                      })}
                    </g>

                    {/* Horizontal Bars */}
                    {sortedBrands.map((brand, i) => {
                      const y = 24 + i * 52;
                      const safeDsi = Number.isFinite(brand.overall_dsi)
                        ? Math.min(100, Math.max(0, brand.overall_dsi)) + 0
                        : 0;
                      const safeCritRate = Number.isFinite(brand.critical_issue_rate)
                        ? Math.min(100, Math.max(0, brand.critical_issue_rate)) + 0
                        : 0;
                      const safeReports = Number.isFinite(brand.total_reports)
                        ? Math.max(0, Math.floor(brand.total_reports)) + 0
                        : 0;
                      const barWidth = Math.max(12, (safeDsi / 100) * 480);
                      const barFill =
                        safeDsi < 50
                          ? '#10b981'
                          : safeDsi < 60
                          ? '#fbbf24'
                          : safeDsi < 65
                          ? '#f97316'
                          : '#f43f5e';

                      const isBarHighlighted = hoveredSvgBrand?.id === brand.id || selectedBrand === brand.id;
                      return (
                        <g
                          key={brand.id}
                          id={`brand-dsi-bar-${brand.id}`}
                          tabIndex={0}
                          role="button"
                          aria-pressed={selectedBrand === brand.id}
                          aria-label={`${brand.name_ko || ''} (${brand.name_en || ''}), DSI ${safeDsi}점, 치명 결함율 ${safeCritRate}%, 총 ${safeReports.toLocaleString('ko-KR')}건 제보`}
                          onMouseEnter={() => setHoveredSvgBrand(brand)}
                          onFocus={() => {
                            if (suppressTooltipOnFocusRef.current) {
                              suppressTooltipOnFocusRef.current = false;
                              return;
                            }
                            setHoveredSvgBrand(brand);
                          }}
                          onClick={() => handleBrandToggle(brand.id)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault();
                              handleBrandToggle(brand.id);
                            } else if (e.key === 'Escape' && hoveredSvgBrand) {
                              e.preventDefault();
                              setHoveredSvgBrand(null);
                            }
                          }}
                          className="transition-opacity hover:opacity-90 cursor-pointer focus:outline-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-400 focus-visible:outline-offset-2"
                        >
                          <rect
                            x="0"
                            y={y - 14}
                            width="680"
                            height="48"
                            fill="transparent"
                          />
                          <text
                            x="110"
                            y={y + 14}
                            textAnchor="end"
                            fill="#f8fafc"
                            fontSize="11"
                            fontWeight="bold"
                          >
                            {brand.name_ko || ''}
                          </text>
                          <rect
                            x="120"
                            y={y}
                            width="480"
                            height="20"
                            rx="4"
                            fill="#1e293b"
                            stroke={isBarHighlighted ? '#60a5fa' : 'none'}
                            strokeWidth={isBarHighlighted ? 2 : 0}
                          />
                          <rect
                            x="120"
                            y={y}
                            width={barWidth}
                            height="20"
                            rx="4"
                            fill={barFill}
                          />
                          <text
                            x={120 + barWidth + 8}
                            y={y + 14}
                            textAnchor="start"
                            fill="#ffffff"
                            fontSize="11"
                            fontWeight="bold"
                          >
                            {safeDsi}점
                          </text>
                        </g>
                      );
                    })}
                  </svg>
                  {/* Live SVG Bar Tooltip Card */}
                  <div
                    id="brand-dsi-svg-tooltip"
                    className={
                      hoveredSvgBrand
                        ? 'mt-4 p-4 bg-slate-800 text-white rounded-xl border border-slate-700 shadow-lg flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs animate-fade-in motion-reduce:animate-none'
                        : 'sr-only !m-0'
                    }
                  >
                    {hoveredSvgBrand && (
                      <>
                        <div className="space-y-1">
                          <div className="font-bold text-sm text-blue-300 flex flex-wrap items-center gap-2">
                            <span>{hoveredSvgBrand.name_ko} ({hoveredSvgBrand.name_en})</span>
                            <span className="text-[11px] px-2 py-0.5 rounded bg-slate-700 text-slate-200">{hoveredSvgBrand.country}</span>
                          </div>
                          <div className="text-slate-300 flex flex-wrap items-center gap-3">
                            <span>종합 DSI: <strong className="text-white">{Number.isFinite(hoveredSvgBrand.overall_dsi) ? Math.min(100, Math.max(0, hoveredSvgBrand.overall_dsi)) + 0 : 0}점</strong></span>
                            <span>치명 결함율: <strong className="text-rose-300">{Number.isFinite(hoveredSvgBrand.critical_issue_rate) ? Math.min(100, Math.max(0, hoveredSvgBrand.critical_issue_rate)) + 0 : 0}%</strong></span>
                            <span>분석 제보: <strong className="text-white">{(Number.isFinite(hoveredSvgBrand.total_reports) ? Math.max(0, Math.floor(hoveredSvgBrand.total_reports)) + 0 : 0).toLocaleString('ko-KR')}건</strong></span>
                            <span>모델 수: <strong className="text-white">{(Array.isArray(hoveredSvgBrand.models) ? hoveredSvgBrand.models : []).length}개</strong></span>
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleBrandToggle(hoveredSvgBrand.id)}
                          className="px-3.5 py-2 min-h-[44px] inline-flex items-center justify-center bg-blue-600 hover:bg-blue-700 text-white rounded-lg font-semibold transition shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                        >
                          {selectedBrand === hoveredSvgBrand.id ? '필터 해제' : '이 브랜드만 보기'}
                        </button>
                      </>
                    )}
                  </div>
                </div>
              )}

              {/* Screen-reader accessible data table alternative for Brand Ranking */}
              <div className="sr-only">
                <table aria-label="전기차 제조사 브랜드별 결함 심각도 지수 랭킹 데이터 표">
                  <caption>9대 전기차 제조사 DSI 내구성 지수 및 치명 결함율 랭킹</caption>
                  <thead>
                    <tr>
                      <th scope="col">순위</th>
                      <th scope="col">제조사 브랜드</th>
                      <th scope="col">국가</th>
                      <th scope="col">분석 모델 수</th>
                      <th scope="col">치명 결함율</th>
                      <th scope="col">종합 DSI 점수</th>
                      <th scope="col">내구성 위험 수준</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedBrands.map((b, i) => {
                      const dsi = Number.isFinite(b.overall_dsi) ? Math.min(100, Math.max(0, b.overall_dsi)) + 0 : 0;
                      const critRate = Number.isFinite(b.critical_issue_rate) ? Math.min(100, Math.max(0, b.critical_issue_rate)) + 0 : 0;
                      const riskLabel = dsi < 50 ? '안전' : dsi < 60 ? '보통' : dsi < 65 ? '주의' : '위험';
                      return (
                        <tr key={b.id}>
                          <td>{i + 1}위</td>
                          <th scope="row">{b.name_ko} ({b.name_en})</th>
                          <td>{b.country}</td>
                          <td>{Array.isArray(b.models) ? b.models.length : 0}개 모델</td>
                          <td>{critRate}%</td>
                          <td>{dsi}점</td>
                          <td>{riskLabel}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="space-y-4">
                {sortedBrands.map((brand, idx) => (
                  <BrandRankingItem
                    key={brand.id || `brand-rank-${idx}`}
                    brand={brand}
                    idx={idx}
                    isSelected={selectedBrand === brand.id}
                    onToggle={handleBrandToggle}
                  />
                ))}
              </div>
            </div>
          )}

          {/* TAB 3: BRAND 1:1 RADAR COMPARISON */}
          {activeChartTab === 'brand_compare' && (
            <div className="space-y-6">
              <div className="text-xs text-slate-700 leading-relaxed">
                두 제조사의 6대 결함 부문(배터리, 구동계, 소프트웨어, 조립품질, 수리비, 혹한기) 점유율과 DSI 결함 심각도를 방사형 레이더 차트로 정밀 대조합니다.
              </div>

              {brands.length === 0 || categories.length === 0 ? (
                <div className="p-8 text-center text-slate-300 bg-slate-900 border border-slate-800 rounded-2xl text-sm">
                  브랜드 1:1 레이더 비교를 위한 브랜드 또는 결함 부문 데이터가 없습니다.
                </div>
              ) : (
                <>
              {/* Brand Comparison Selectors */}
              <div className="p-4 sm:p-5 bg-slate-50 border border-slate-200 rounded-2xl space-y-4">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="space-y-1.5">
                    <label htmlFor="compare-brand-a-select" className="block text-xs font-bold text-blue-900">
                      비교 기준 브랜드 A (청색)
                    </label>
                    <select
                      id="compare-brand-a-select"
                      value={brandAObj?.id || compareBrandA}
                      onChange={(e) => setCompareBrandA(e.target.value)}
                      style={{ colorScheme: 'light' }}
                      className="w-full bg-white border border-slate-500 text-slate-900 rounded-xl px-3 py-2.5 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 min-h-[44px]"
                    >
                      {brands.map((b) => (
                        <option key={`compare-a-${b.id}`} value={b.id}>
                          {b.name_ko} ({b.name_en}) · DSI {Number.isFinite(b.overall_dsi) ? Math.min(100, Math.max(0, b.overall_dsi)) + 0 : 0}점
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="space-y-1.5">
                    <label htmlFor="compare-brand-b-select" className="block text-xs font-bold text-rose-900">
                      비교 대상 브랜드 B (적색)
                    </label>
                    <select
                      id="compare-brand-b-select"
                      value={brandBObj?.id || compareBrandB}
                      onChange={(e) => setCompareBrandB(e.target.value)}
                      style={{ colorScheme: 'light' }}
                      className="w-full bg-white border border-slate-500 text-slate-900 rounded-xl px-3 py-2.5 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 min-h-[44px]"
                    >
                      {brands.map((b) => (
                        <option key={`compare-b-${b.id}`} value={b.id}>
                          {b.name_ko} ({b.name_en}) · DSI {Number.isFinite(b.overall_dsi) ? Math.min(100, Math.max(0, b.overall_dsi)) + 0 : 0}점
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => {
                      const nextA = brandBObj?.id ?? compareBrandB;
                      const nextB = brandAObj?.id ?? compareBrandA;
                      setCompareBrandA(nextA);
                      setCompareBrandB(nextB);
                    }}
                    className="px-3.5 py-2 min-h-[44px] inline-flex items-center gap-1.5 bg-white hover:bg-slate-100 text-slate-800 text-xs font-bold rounded-xl border border-slate-500 shadow-sm transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                    aria-label="비교 브랜드 A와 B 맞바꾸기"
                  >
                    <span aria-hidden="true">⇄</span>
                    <span>비교 브랜드 A와 B 맞바꾸기</span>
                  </button>
                </div>
              </div>

              {/* Radar Chart Visual Container */}
              {brandAObj && brandBObj && (
                <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
                  {`브랜드 1:1 레이더 비교 업데이트: ${brandAObj.name_ko} 종합 DSI ${Number.isFinite(brandAObj.overall_dsi) ? Math.min(100, Math.max(0, brandAObj.overall_dsi)) + 0 : 0}점 대 ${brandBObj.name_ko} 종합 DSI ${Number.isFinite(brandBObj.overall_dsi) ? Math.min(100, Math.max(0, brandBObj.overall_dsi)) + 0 : 0}점`}
                </div>
              )}
              <div className="w-full border border-slate-800 rounded-2xl p-4 sm:p-6 bg-slate-900 text-white shadow-inner">
                {/* Radar Legend */}
                <ul
                  aria-label="레이더 차트 브랜드 범례"
                  className="flex flex-wrap items-center justify-center gap-4 sm:gap-6 pb-4 border-b border-slate-800 text-xs font-semibold list-none m-0 px-0 pt-0"
                >
                  <li className="flex items-center gap-2">
                    <span className="w-3.5 h-3.5 rounded-full bg-blue-500 inline-block shadow-sm ring-2 ring-white/20" aria-hidden="true" />
                    <span className="text-blue-300">{brandAObj?.name_ko || '브랜드 A'} (DSI {brandAObj && Number.isFinite(brandAObj.overall_dsi) ? Math.min(100, Math.max(0, brandAObj.overall_dsi)) + 0 : 0}점)</span>
                  </li>
                  <li className="flex items-center gap-2">
                    <span className="w-3.5 h-3.5 rounded-full bg-rose-500 inline-block shadow-sm ring-2 ring-white/20" aria-hidden="true" />
                    <span className="text-rose-300">{brandBObj?.name_ko || '브랜드 B'} (DSI {brandBObj && Number.isFinite(brandBObj.overall_dsi) ? Math.min(100, Math.max(0, brandBObj.overall_dsi)) + 0 : 0}점)</span>
                  </li>
                  <li className="flex items-center gap-2 text-slate-300">
                    <span className="w-5 h-0.5 border-t-2 border-dashed border-slate-300 inline-block" aria-hidden="true" />
                    <span>산업 평균</span>
                  </li>
                </ul>

                {/* SVG Radar Chart */}
                <div
                  tabIndex={0}
                  role="region"
                  aria-label="브랜드 1:1 결함 프로파일 레이더 비교 차트 스크롤 영역"
                  className="w-full overflow-x-auto table-scroll-container focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                >
                  <div className="sm:hidden sticky left-0 flex items-center justify-between pb-2 mb-2 text-[11px] font-medium text-slate-300 border-b border-slate-800 select-none" aria-hidden="true"><span>← 좌우로 밀어서 레이더 차트 비교</span><span className="text-[10px] text-blue-300 font-semibold">차트 스크롤 ↔</span></div>
                <svg
                  className="w-full min-w-[460px] max-w-[520px] mx-auto h-auto select-none mt-2"
                  viewBox="0 0 500 480"
                  width="500"
                  height="480"
                  role="group"
                  aria-labelledby="radar-brand-svg-title radar-brand-svg-desc"
                >
                  <title id="radar-brand-svg-title">
                    {brandAObj?.name_ko || ''} 대 {brandBObj?.name_ko || ''} 6대 결함 부문 레이더 차트 비교
                  </title>
                  <desc id="radar-brand-svg-desc">{radarSvgDesc}</desc>

                  {/* Concentric Hexagon Rings & Scale Marks */}
                  <g aria-hidden="true">
                    {radarRings.map((ring) => (
                      <g key={ring.pct}>
                        <polygon
                          points={ring.points}
                          fill="none"
                          stroke="#64748b"
                          strokeWidth="1"
                          strokeDasharray="3 3"
                        />
                        <text
                          x={RADAR_CX}
                          y={RADAR_CY - ring.r - 3}
                          textAnchor="middle"
                          fill="#cbd5e1"
                          fontSize="9"
                          fontWeight="bold"
                        >
                          {ring.pct}%
                        </text>
                      </g>
                    ))}
                    {/* Radial Axis Lines */}
                    {radarAxes.map((axis) => (
                      <line
                        key={`line-${axis.code}`}
                        x1={RADAR_CX}
                        y1={RADAR_CY}
                        x2={axis.axisX}
                        y2={axis.axisY}
                        stroke="#64748b"
                        strokeWidth="1"
                      />
                    ))}
                  </g>

                  {/* Polygons (guarded against empty/degenerate axis sets) */}
                  {radarAxes.length >= 3 && (
                    <g aria-hidden="true">
                      {/* Industry Average Polygon */}
                      <polygon
                        points={polygonPointsInd}
                        fill="none"
                        stroke="#94a3b8"
                        strokeWidth="1.5"
                        strokeDasharray="4 4"
                      />

                      {/* Brand A Polygon (Blue) */}
                      <polygon
                        points={polygonPointsA}
                        fill="rgba(59, 130, 246, 0.25)"
                        stroke="#3b82f6"
                        strokeWidth="2.5"
                      />

                      {/* Brand B Polygon (Rose) */}
                      <polygon
                        points={polygonPointsB}
                        fill="rgba(244, 63, 94, 0.25)"
                        stroke="#f43f5e"
                        strokeWidth="2.5"
                      />
                    </g>
                  )}

                  {/* Interactive Vertex Nodes and Labels (1 focusable group per axis with >=44px touch hit targets) */}
                  {radarAxes.map((axis) => {
                    const isActive = activeRadarCode === axis.code;
                    const isFocused = focusedRadarCategory === axis.code;
                    const isPinned = pinnedRadarCategory === axis.code;
                    const isOverlapping = Math.hypot(axis.xA - axis.xB, axis.yA - axis.yB) < 8;
                    const togglePin = () =>
                      setPinnedRadarCategory((prev) => (prev === axis.code ? null : axis.code));
                    const handleVertexKeyDown = (e: React.KeyboardEvent<SVGElement>) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        togglePin();
                      } else if (e.key === 'Escape' && (pinnedRadarCategory || hoveredRadarCategory)) {
                        e.preventDefault();
                        setPinnedRadarCategory(null);
                        setHoveredRadarCategory(null);
                      }
                    };
                    return (
                      <g
                        key={`nodes-${axis.code}`}
                        id={`radar-axis-${axis.code}`}
                        role="button"
                        tabIndex={0}
                        aria-pressed={isPinned}
                        aria-label={`${axis.label} 결함 비중 비교 (${brandAObj?.name_ko || '브랜드 A'} ${axis.shareA.toFixed(1)}%, ${brandBObj?.name_ko || '브랜드 B'} ${axis.shareB.toFixed(1)}%, 산업 평균 ${axis.indShare.toFixed(1)}%)`}
                        className="cursor-pointer focus:outline-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-400 focus-visible:outline-offset-2"
                        onMouseEnter={() => setHoveredRadarCategory(axis.code)}
                        onMouseLeave={() => setHoveredRadarCategory((prev) => (prev === axis.code ? null : prev))}
                        onFocus={() => {
                          setFocusedRadarCategory(axis.code);
                          if (suppressRadarTooltipOnFocusRef.current) {
                            suppressRadarTooltipOnFocusRef.current = false;
                            return;
                          }
                          setHoveredRadarCategory(axis.code);
                        }}
                        onBlur={() => {
                          setHoveredRadarCategory((prev) => (prev === axis.code ? null : prev));
                          setFocusedRadarCategory((prev) => (prev === axis.code ? null : prev));
                        }}
                        onClick={togglePin}
                        onKeyDown={handleVertexKeyDown}
                      >
                        {/* >=44px transparent hit targets for touch & mouse */}
                        <circle cx={axis.labelX} cy={axis.labelY - 4} r={25} fill="transparent" />
                        <circle cx={axis.xA} cy={axis.yA} r={25} fill="transparent" />
                        <circle cx={axis.xB} cy={axis.yB} r={25} fill="transparent" />

                        {/* Category Axis Label (wrapped safely within 500x480 viewBox) */}
                        {(() => {
                          const labelLines = wrapRadarLabel(axis.label);
                          const startY =
                            labelLines.length > 1 && axis.sin < -0.5
                              ? axis.labelY - 10
                              : axis.labelY;
                          return (
                            <text
                              x={axis.labelX}
                              y={startY}
                              textAnchor={axis.textAnchor}
                              fill={isActive || isFocused ? '#93c5fd' : '#f8fafc'}
                              fontSize="11"
                              fontWeight={isActive || isFocused ? 'bold' : '600'}
                              className="transition-colors"
                            >
                              {labelLines.map((line, lineIdx) => (
                                <tspan
                                  key={`${axis.code}-line-${lineIdx}`}
                                  x={axis.labelX}
                                  dy={lineIdx === 0 ? 0 : 13}
                                >
                                  {line}
                                </tspan>
                              ))}
                            </text>
                          );
                        })()}

                        {/* Explicit SVG focus/active rings around vertices for Safari/WebKit visibility */}
                        {(isActive || isFocused) && (
                          <>
                            <circle
                              cx={axis.xA}
                              cy={axis.yA}
                              r={isOverlapping ? 12 : 10}
                              fill="none"
                              stroke="#60a5fa"
                              strokeWidth="2"
                            />
                            <circle
                              cx={axis.xB}
                              cy={axis.yB}
                              r={isOverlapping ? 9 : 10}
                              fill="none"
                              stroke="#fda4af"
                              strokeWidth="2"
                            />
                          </>
                        )}

                        {/* Brand A vertex circle (enlarged ring when overlapping Brand B) */}
                        <circle
                          cx={axis.xA}
                          cy={axis.yA}
                          r={isOverlapping ? (isActive ? 9 : 7) : (isActive ? 7 : 5)}
                          fill="#3b82f6"
                          stroke="#ffffff"
                          strokeWidth="1.5"
                          className="transition-all"
                        />

                        {/* Brand B vertex circle */}
                        <circle
                          cx={axis.xB}
                          cy={axis.yB}
                          r={isOverlapping ? (isActive ? 6 : 4.5) : (isActive ? 7 : 5)}
                          fill="#f43f5e"
                          stroke="#ffffff"
                          strokeWidth="1.5"
                          className="transition-all"
                        />
                      </g>
                    );
                  })}
                </svg>
                </div>

                {/* Interactive Tooltip Popover for Active Category */}
                <div
                  id="radar-compare-tooltip"
                  className={
                    activeRadarItem
                      ? 'mt-4 p-4 bg-slate-800 text-white rounded-xl border border-slate-700 shadow-xl text-xs space-y-2 animate-fade-in motion-reduce:animate-none'
                      : 'sr-only !m-0'
                  }
                >
                  {activeRadarItem && (
                    <>
                      <div className="flex items-center justify-between gap-2 border-b border-slate-700 pb-2">
                        <span className="font-bold text-sm text-blue-300">
                          {activeRadarItem.label} 결함 비중 분석
                        </span>
                        <div className="flex items-center gap-2">
                          <span className="text-[11px] text-slate-300">
                            산업 평균: {activeRadarItem.indShare.toFixed(1)}%
                          </span>
                          {pinnedRadarCategory === activeRadarItem.code && (
                            <button
                              type="button"
                              onClick={() => {
                                const targetId = `radar-axis-${activeRadarItem.code}`;
                                setPinnedRadarCategory(null);
                                setHoveredRadarCategory(null);
                                focusRadarAxisWithoutTooltip(targetId);
                              }}
                              aria-label={`${activeRadarItem.label} 상세 고정 해제`}
                              className="min-h-[44px] min-w-[44px] px-2.5 py-1 inline-flex items-center justify-center rounded-lg bg-slate-700 hover:bg-slate-600 text-slate-200 text-xs font-semibold transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                            >
                              고정 해제
                            </button>
                          )}
                        </div>
                      </div>
                      <p className="text-slate-200 text-xs">{activeRadarItem.description}</p>
                      <div className="grid grid-cols-2 gap-3 pt-1">
                        <div className="p-2.5 rounded-lg bg-blue-950/60 border border-blue-800">
                          <div className="font-bold text-blue-300">{brandAObj?.name_ko}</div>
                          <div className="text-base font-black text-white mt-0.5">
                            {activeRadarItem.shareA.toFixed(1)}%
                            <span className="text-xs font-normal text-slate-300 ml-1">({activeRadarItem.countA}건)</span>
                          </div>
                        </div>
                        <div className="p-2.5 rounded-lg bg-rose-950/60 border border-rose-800">
                          <div className="font-bold text-rose-300">{brandBObj?.name_ko}</div>
                          <div className="text-base font-black text-white mt-0.5">
                            {activeRadarItem.shareB.toFixed(1)}%
                            <span className="text-xs font-normal text-slate-300 ml-1">({activeRadarItem.countB}건)</span>
                          </div>
                        </div>
                      </div>
                      <div className="text-[11px] text-slate-200 pt-1">
                        {activeRadarItem.shareA < activeRadarItem.shareB ? (
                          <span className="text-emerald-300 font-semibold">
                            ✓ {brandAObj?.name_ko}의 해당 결함 비중이 {(activeRadarItem.shareB - activeRadarItem.shareA).toFixed(1)}%p 더 낮아 상대적으로 안전합니다.
                          </span>
                        ) : activeRadarItem.shareA > activeRadarItem.shareB ? (
                          <span className="text-emerald-300 font-semibold">
                            ✓ {brandBObj?.name_ko}의 해당 결함 비중이 {(activeRadarItem.shareA - activeRadarItem.shareB).toFixed(1)}%p 더 낮아 상대적으로 안전합니다.
                          </span>
                        ) : (
                          <span>양사의 해당 결함 발생 비중이 동일한 수준입니다.</span>
                        )}
                      </div>
                    </>
                  )}
                </div>
              </div>

              {/* Screen Reader Accessible Table for Radar Chart */}
              <div className="sr-only">
                <table aria-label="브랜드 1:1 결함 부문별 점유율 레이더 비교 데이터 표">
                  <caption>
                    {brandAObj?.name_ko}와 {brandBObj?.name_ko}의 6대 결함 부문별 산업 점유율 비교 표
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">결함 부문</th>
                      <th scope="col">{brandAObj?.name_ko} 점유율</th>
                      <th scope="col">{brandAObj?.name_ko} 제보 건수</th>
                      <th scope="col">{brandBObj?.name_ko} 점유율</th>
                      <th scope="col">{brandBObj?.name_ko} 제보 건수</th>
                      <th scope="col">산업 전체 평균</th>
                    </tr>
                  </thead>
                  <tbody>
                    {radarAxes.map((a) => (
                      <tr key={`radar-sr-${a.code}`}>
                        <th scope="row">{a.label}</th>
                        <td>{a.shareA.toFixed(1)}%</td>
                        <td>{a.countA}건</td>
                        <td>{a.shareB.toFixed(1)}%</td>
                        <td>{a.countB}건</td>
                        <td>{a.indShare.toFixed(1)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Side-by-Side Stealth Score Comparison Meters */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                {/* Brand A Score Card */}
                {brandAObj && (() => {
                  const safeDsiA = Number.isFinite(brandAObj.overall_dsi)
                    ? Math.min(100, Math.max(0, brandAObj.overall_dsi)) + 0
                    : 0;
                  const safeCritA = Number.isFinite(brandAObj.critical_issue_rate)
                    ? Math.min(100, Math.max(0, brandAObj.critical_issue_rate)) + 0
                    : 0;
                  const safeReportsA = Number.isFinite(brandAObj.total_reports)
                    ? Math.max(0, Math.floor(brandAObj.total_reports)) + 0
                    : 0;
                  return (
                  <div className="bg-slate-50 rounded-2xl p-5 border border-blue-200 shadow-sm space-y-4">
                    <div className="flex items-center justify-between">
                      <div>
                        <span className="text-xs font-semibold text-blue-800 uppercase tracking-wider">비교 브랜드 A</span>
                        <h3 className="text-xl font-extrabold text-slate-900 mt-0.5">
                          {brandAObj.name_ko} ({brandAObj.name_en})
                        </h3>
                        <div className="text-xs text-slate-700 mt-0.5">
                          {brandAObj.country} · {Array.isArray(brandAObj.models) ? brandAObj.models.length : 0}개 모델 분석
                        </div>
                      </div>
                      <div className="text-right">
                        <span className="text-2xl font-black text-slate-900">
                          {safeDsiA}점
                        </span>
                        <div className="text-xs font-bold text-blue-800">종합 DSI</div>
                      </div>
                    </div>

                    {/* DSI Meter */}
                    <div className="space-y-1.5">
                      <div className="flex justify-between text-xs text-slate-700">
                        <span>DSI 심각도 지수</span>
                        <span className="font-bold text-slate-900">{getDsiSeverityLevel(safeDsiA).label}</span>
                      </div>
                      <div
                        role="progressbar"
                        aria-valuenow={Math.min(100, Math.max(0, Math.round(safeDsiA)))}
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-label={`${brandAObj.name_ko} 종합 DSI 지수`}
                        aria-valuetext={`${safeDsiA}점`}
                        className="w-full bg-slate-200 border border-slate-500 rounded-full h-3 overflow-hidden"
                      >
                        <div
                          className={`h-full rounded-full transition-all duration-300 motion-reduce:transition-none ${getHighContrastDsiBarBgClass(safeDsiA)}`}
                          style={{ width: `${Math.min(100, Math.max(10, safeDsiA))}%` }}
                        />
                      </div>
                    </div>

                    {/* Critical Issue Rate Meter */}
                    <div className="space-y-1.5">
                      <div className="flex justify-between text-xs text-slate-700">
                        <span>치명 결함율 (동력상실·화재)</span>
                        <span className="font-bold text-rose-800">{safeCritA}%</span>
                      </div>
                      <div
                        role="progressbar"
                        aria-valuenow={Math.min(100, Math.max(0, Math.round(safeCritA)))}
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-label={`${brandAObj.name_ko} 치명 결함율`}
                        aria-valuetext={`${safeCritA}%`}
                        className="w-full bg-slate-200 border border-slate-500 rounded-full h-2.5 overflow-hidden"
                      >
                        <div
                          className="h-full rounded-full bg-rose-600 transition-all duration-300 motion-reduce:transition-none"
                          style={{ width: `${Math.min(100, Math.max(5, safeCritA))}%` }}
                        />
                      </div>
                    </div>

                    <div className="pt-2 border-t border-slate-200 text-xs text-slate-700 flex flex-wrap items-center justify-between gap-2">
                      <span>총 실차주 제보: <strong className="text-slate-900">{safeReportsA.toLocaleString('ko-KR')}건</strong></span>
                      <button
                        type="button"
                        onClick={() => setSelectedBrand(brandAObj.id)}
                        className="font-bold text-blue-800 hover:text-blue-950 transition min-h-[44px] inline-flex items-center px-2.5 py-1.5 rounded-lg hover:bg-blue-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                      >
                        모델 목록 필터링 &rarr;
                      </button>
                    </div>
                  </div>
                  );
                })()}

                {/* Brand B Score Card */}
                {brandBObj && (() => {
                  const safeDsiB = Number.isFinite(brandBObj.overall_dsi)
                    ? Math.min(100, Math.max(0, brandBObj.overall_dsi)) + 0
                    : 0;
                  const safeCritB = Number.isFinite(brandBObj.critical_issue_rate)
                    ? Math.min(100, Math.max(0, brandBObj.critical_issue_rate)) + 0
                    : 0;
                  const safeReportsB = Number.isFinite(brandBObj.total_reports)
                    ? Math.max(0, Math.floor(brandBObj.total_reports)) + 0
                    : 0;
                  return (
                  <div className="bg-slate-50 rounded-2xl p-5 border border-rose-200 shadow-sm space-y-4">
                    <div className="flex items-center justify-between">
                      <div>
                        <span className="text-xs font-semibold text-rose-800 uppercase tracking-wider">비교 브랜드 B</span>
                        <h3 className="text-xl font-extrabold text-slate-900 mt-0.5">
                          {brandBObj.name_ko} ({brandBObj.name_en})
                        </h3>
                        <div className="text-xs text-slate-700 mt-0.5">
                          {brandBObj.country} · {Array.isArray(brandBObj.models) ? brandBObj.models.length : 0}개 모델 분석
                        </div>
                      </div>
                      <div className="text-right">
                        <span className="text-2xl font-black text-slate-900">
                          {safeDsiB}점
                        </span>
                        <div className="text-xs font-bold text-rose-800">종합 DSI</div>
                      </div>
                    </div>

                    {/* DSI Meter */}
                    <div className="space-y-1.5">
                      <div className="flex justify-between text-xs text-slate-700">
                        <span>DSI 심각도 지수</span>
                        <span className="font-bold text-slate-900">{getDsiSeverityLevel(safeDsiB).label}</span>
                      </div>
                      <div
                        role="progressbar"
                        aria-valuenow={Math.min(100, Math.max(0, Math.round(safeDsiB)))}
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-label={`${brandBObj.name_ko} 종합 DSI 지수`}
                        aria-valuetext={`${safeDsiB}점`}
                        className="w-full bg-slate-200 border border-slate-500 rounded-full h-3 overflow-hidden"
                      >
                        <div
                          className={`h-full rounded-full transition-all duration-300 motion-reduce:transition-none ${getHighContrastDsiBarBgClass(safeDsiB)}`}
                          style={{ width: `${Math.min(100, Math.max(10, safeDsiB))}%` }}
                        />
                      </div>
                    </div>

                    {/* Critical Issue Rate Meter */}
                    <div className="space-y-1.5">
                      <div className="flex justify-between text-xs text-slate-700">
                        <span>치명 결함율 (동력상실·화재)</span>
                        <span className="font-bold text-rose-800">{safeCritB}%</span>
                      </div>
                      <div
                        role="progressbar"
                        aria-valuenow={Math.min(100, Math.max(0, Math.round(safeCritB)))}
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-label={`${brandBObj.name_ko} 치명 결함율`}
                        aria-valuetext={`${safeCritB}%`}
                        className="w-full bg-slate-200 border border-slate-500 rounded-full h-2.5 overflow-hidden"
                      >
                        <div
                          className="h-full rounded-full bg-rose-600 transition-all duration-300 motion-reduce:transition-none"
                          style={{ width: `${Math.min(100, Math.max(5, safeCritB))}%` }}
                        />
                      </div>
                    </div>

                    <div className="pt-2 border-t border-slate-200 text-xs text-slate-700 flex flex-wrap items-center justify-between gap-2">
                      <span>총 실차주 제보: <strong className="text-slate-900">{safeReportsB.toLocaleString('ko-KR')}건</strong></span>
                      <button
                        type="button"
                        onClick={() => setSelectedBrand(brandBObj.id)}
                        className="font-bold text-rose-800 hover:text-rose-950 transition min-h-[44px] inline-flex items-center px-2.5 py-1.5 rounded-lg hover:bg-rose-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-600"
                      >
                        모델 목록 필터링 &rarr;
                      </button>
                    </div>
                  </div>
                  );
                })()}
              </div>

              {/* Head-to-Head Durability Summary */}
              {brandAObj && brandBObj && (() => {
                const safeDsiA = Number.isFinite(brandAObj.overall_dsi)
                  ? Math.min(100, Math.max(0, brandAObj.overall_dsi)) + 0
                  : 0;
                const safeDsiB = Number.isFinite(brandBObj.overall_dsi)
                  ? Math.min(100, Math.max(0, brandBObj.overall_dsi)) + 0
                  : 0;
                const dsiDiff = Math.abs(safeDsiB - safeDsiA).toFixed(1);

                return (
                  <div className="p-4 sm:p-5 rounded-2xl bg-slate-100 border border-slate-200 text-xs sm:text-sm text-slate-800 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                    <div>
                      <span className="font-bold text-slate-900 mr-2">⚖️ 종합 내구성 판정:</span>
                      {safeDsiA < safeDsiB ? (
                        <span>
                          <strong className="text-blue-800 font-extrabold">{brandAObj.name_ko}</strong>가 {brandBObj.name_ko} 대비 DSI 지수가 <strong className="text-slate-900">{dsiDiff}점 낮아</strong> 종합 결함 심각도 측면에서 더 우수한 내구성을 보입니다.
                        </span>
                      ) : safeDsiA > safeDsiB ? (
                        <span>
                          <strong className="text-rose-800 font-extrabold">{brandBObj.name_ko}</strong>가 {brandAObj.name_ko} 대비 DSI 지수가 <strong className="text-slate-900">{dsiDiff}점 낮아</strong> 종합 결함 심각도 측면에서 더 우수한 내구성을 보입니다.
                        </span>
                      ) : (
                        <span>두 브랜드의 종합 결함 심각도(DSI) 지수가 동일합니다.</span>
                      )}
                    </div>
                  </div>
                );
              })()}
                </>
              )}
            </div>
          )}

          {/* TAB 3: CATEGORY DISTRIBUTION CHART */}
          {activeChartTab === 'category_share' && (
            <div className="space-y-6">
              <div className="text-xs text-slate-700 leading-relaxed">
                전기차 차주들이 가장 많이 겪는 결함 유형의 산업 전체 점유율과 예상 수리비 분석치입니다.
              </div>

              {categories.length === 0 ? (
                <div className="p-8 text-center text-slate-700 bg-slate-50 rounded-2xl border border-slate-200 text-sm">
                  부문별 결함 비중 데이터가 없습니다.
                </div>
              ) : (
                <>
                  {/* Category Color Legend */}
                  <ul
                    aria-label="결함 부문별 산업 점유율 범례"
                    className="flex flex-wrap items-center gap-x-4 gap-y-2 p-3.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-800 list-none m-0"
                  >
                    {categories.map((cat) => {
                      const sharePct = Number.isFinite(cat.industry_share_pct) ? Math.min(100, Math.max(0, cat.industry_share_pct)) + 0 : 0;
                      const catBg =
                        cat.code && Object.prototype.hasOwnProperty.call(CATEGORY_BG_COLORS, cat.code)
                          ? CATEGORY_BG_COLORS[cat.code]
                          : 'bg-slate-600';
                      return (
                        <li key={cat.code} className="flex items-center gap-1.5">
                          <span className={`w-3 h-3 rounded-full ${catBg} inline-block shadow-sm`} aria-hidden="true" />
                          <span>{cat.label_ko} ({sharePct}%)</span>
                        </li>
                      );
                    })}
                  </ul>

                  {/* Stacked Proportional Bar */}
                  <div className="space-y-2">
                    <p id="category-share-summary" className="sr-only">
                      전기차 6대 주요 결함 부문(배터리·충전, 구동계·모터, 소프트웨어·전자장비, 조립품질, 수리비·정비, 혹한기 특성)의 산업 전체 결함 발생 비중을 나타내는 누적 점유율 바입니다.
                    </p>
                    <div
                      role="region"
                      aria-label="전기차 결함 부문별 산업 점유율 분포 바"
                      aria-describedby="category-share-summary"
                      className="w-full h-6 rounded-xl overflow-hidden flex shadow-inner border border-slate-200"
                    >
                      {categories.map((cat) => {
                        const safeShare = Number.isFinite(cat.industry_share_pct) ? Math.min(100, Math.max(0, cat.industry_share_pct)) + 0 : 0;
                        if (safeShare === 0) return null;
                        const baseTotal = totalCategoryShare > 0 ? totalCategoryShare : 100;
                        const normalizedWidth = (safeShare / baseTotal) * 100;
                        const catBg =
                          cat.code && Object.prototype.hasOwnProperty.call(CATEGORY_BG_COLORS, cat.code)
                            ? CATEGORY_BG_COLORS[cat.code]
                            : 'bg-slate-600';
                        return (
                          <div
                            key={cat.code}
                            style={{ width: `${normalizedWidth}%` }}
                            className={`${catBg} transition-all motion-reduce:transition-none hover:opacity-80 shrink-0`}
                            role="img"
                            aria-label={`${cat.label_ko} 점유율 ${safeShare}%`}
                            title={`${cat.label_ko}: ${safeShare}%`}
                          />
                        );
                      })}
                    </div>

                    {/* Screen-reader accessible data table alternative */}
                    <div className="sr-only">
                      <table aria-label="전기차 결함 부문별 산업 점유율 데이터 표">
                        <caption>전기차 주요 결함 유형별 산업 점유율 분포</caption>
                        <thead>
                          <tr>
                            <th scope="col">결함 부문</th>
                            <th scope="col">산업 점유율</th>
                            <th scope="col">평균 예상 수리비 범위</th>
                            <th scope="col">주요 결함 증상 요약</th>
                          </tr>
                        </thead>
                        <tbody>
                          {categories.map((cat) => (
                            <tr key={cat.code}>
                              <th scope="row">{cat.label_ko}</th>
                              <td>{Number.isFinite(cat.industry_share_pct) ? Math.min(100, Math.max(0, cat.industry_share_pct)) + 0 : 0}%</td>
                              <td>{cat.avg_repair_cost_range}</td>
                              <td>{cat.description}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* Detailed Category Cards Grid */}
                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                    {categories.map((cat) => (
                      <CategoryShareCard
                        key={cat.code}
                        cat={cat}
                        isSelected={selectedCategory === cat.code}
                        onToggle={handleCategoryToggle}
                      />
                    ))}
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      </section>

      {/* 3. MULTI-FILTER TOOLBAR */}
      <section aria-label="결함 통계 검색 및 다중 필터 제어판" className="bg-white rounded-3xl p-6 shadow-sm border border-slate-200 space-y-6">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div role="search" className="relative flex-1">
            <label htmlFor="reliability-search-input" className="sr-only">차종, 브랜드, 결함 증상 검색</label>
            <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-600">
              <svg className="w-5 h-5" width="20" height="20" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
              </svg>
            </div>
            <input
              id="reliability-search-input"
              type="text"
              ref={searchInputRef}
              maxLength={200}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value.slice(0, 200))}
              onKeyDown={(e) => {
                if (e.key === 'Escape' && searchQuery) {
                  e.preventDefault();
                  setSearchQuery('');
                }
              }}
              aria-describedby="reliability-search-hint"
              aria-label="차종, 브랜드, 결함 증상 검색"
              placeholder="차종명, 브랜드, 결함 증상(ICCU, 배터리, 옥토밸브, 백색가루 등) 검색..."
              className="w-full pl-10 pr-11 py-2.5 min-h-[44px] bg-slate-50 border border-slate-500 rounded-xl text-sm text-slate-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus:bg-white transition placeholder-slate-500"
            />
            <span id="reliability-search-hint" className="sr-only">
              검색어를 입력하면 실시간으로 차종 목록이 필터링됩니다. ESC 키를 누르면 검색어가 초기화됩니다.
            </span>
            {searchQuery && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('');
                  searchInputRef.current?.focus();
                }}
                className="absolute inset-y-0 right-0 pr-3 min-w-[44px] min-h-[44px] flex items-center justify-center text-slate-700 hover:text-slate-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 rounded"
                title="검색어 지우기"
                aria-label="검색어 지우기"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 sm:gap-3">
            <div className="hidden" aria-hidden="true">
              <label htmlFor="reliability-sort-select">차종 정렬 기준</label>
              <select
                id="reliability-sort-select"
                tabIndex={-1}
                className="min-h-[44px]"
                value={sortBy}
                onChange={(e) => {
                  const val = e.target.value;
                  if (isReliabilitySortOption(val)) {
                    setSortBy(val);
                  }
                }}
                aria-label="차종 정렬 기준 선택"
              >
                {RELIABILITY_SORT_OPTIONS.map((opt) => (
                  <option key={opt.id} value={opt.id}>{opt.label}</option>
                ))}
              </select>
            </div>
            <div
              role="group"
              aria-label="차종 목록 정렬 기준"
              className="inline-flex flex-wrap gap-1 bg-slate-100 p-1 rounded-xl"
            >
              {RELIABILITY_SORT_OPTIONS.map((opt) => {
                const isSortActive = sortBy === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    aria-pressed={isSortActive}
                    onClick={() => setSortBy(opt.id)}
                    className={`px-3 py-1.5 min-h-[44px] inline-flex items-center text-xs font-bold rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 ${
                      isSortActive
                        ? 'bg-white text-slate-900 shadow-sm'
                        : 'text-slate-700 hover:text-slate-900'
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>

            {hasActiveFilter && (
              <button
                type="button"
                onClick={() => {
                  resetFilters();
                  searchInputRef.current?.focus();
                }}
                className="px-3 py-2 min-h-[44px] inline-flex items-center gap-1 bg-rose-50 hover:bg-rose-100 text-rose-800 text-xs sm:text-sm font-semibold rounded-xl border border-rose-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
              >
                <span>필터 초기화</span>
                <span aria-hidden="true">↺</span>
              </button>
            )}
          </div>
        </div>

        {/* Mobile Brand Selector Dropdown */}
        <div className="sm:hidden space-y-1">
          <label htmlFor="mobile-brand-filter-select" className="block text-xs font-semibold text-slate-700">
            제조사 브랜드 빠른 선택
          </label>
          <select
            id="mobile-brand-filter-select"
            value={selectedBrand}
            onChange={(e) => setSelectedBrand(e.target.value)}
            style={{ colorScheme: 'light' }}
            className="w-full bg-slate-50 border border-slate-500 text-slate-900 rounded-xl px-3 py-2.5 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 min-h-[44px]"
          >
            <option value="ALL">전체 브랜드 ({allModels.length}개 차종)</option>
            {brands.map((b) => (
              <option key={`mobile-opt-${b.id}`} value={b.id}>
                {b.name_ko} ({Array.isArray(b.models) ? b.models.length : 0}개 모델) · DSI {Number.isFinite(b.overall_dsi) ? Math.min(100, Math.max(0, b.overall_dsi)) + 0 : 0}점
              </option>
            ))}
          </select>
        </div>

        {/* Brand Selector Buttons */}
        <div role="group" aria-labelledby="brand-filter-heading" className="space-y-2">
          <div id="brand-filter-heading" className="text-xs font-semibold text-slate-700 uppercase tracking-wider">제조사 브랜드</div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setSelectedBrand('ALL')}
              aria-pressed={selectedBrand === 'ALL'}
              className={`px-3 py-1.5 min-h-[44px] inline-flex items-center text-xs font-bold rounded-xl transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                selectedBrand === 'ALL'
                  ? 'bg-slate-900 text-white shadow-sm'
                  : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
              }`}
            >
              전체 ({allModels.length})
            </button>
            {brands.map((brand) => (
              <button
                key={brand.id}
                type="button"
                onClick={() => setSelectedBrand(selectedBrand === brand.id ? 'ALL' : brand.id)}
                aria-pressed={selectedBrand === brand.id}
                className={`px-3 py-1.5 min-h-[44px] text-xs font-bold rounded-xl transition inline-flex items-center gap-1.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                  selectedBrand === brand.id
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                <span>{brand.name_ko}</span>
                <span className={`text-[10px] font-semibold ${selectedBrand === brand.id ? 'text-white' : 'text-slate-700'}`}>
                  ({Array.isArray(brand.models) ? brand.models.length : 0})
                </span>
              </button>
            ))}
          </div>
        </div>

        {/* Quick Filter Row: Verdict & Year */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2 border-t border-slate-100">
          {/* Verdict Filter */}
          <div role="group" aria-labelledby="verdict-filter-heading" className="space-y-1.5">
            <div id="verdict-filter-heading" className="text-xs font-semibold text-slate-700">판정 가이드 (Verdict)</div>
            <div className="flex flex-wrap gap-1.5">
              <button
                type="button"
                onClick={() => setSelectedVerdict('ALL')}
                aria-pressed={selectedVerdict === 'ALL'}
                className={`px-2.5 py-1 min-h-[44px] inline-flex items-center text-xs font-medium rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                  selectedVerdict === 'ALL'
                    ? 'bg-slate-800 text-white'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                전체
              </button>
              <button
                type="button"
                onClick={() => setSelectedVerdict('AVOID')}
                aria-pressed={selectedVerdict === 'AVOID'}
                className={`px-2.5 py-1 min-h-[44px] inline-flex items-center text-xs font-medium rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                  selectedVerdict === 'AVOID'
                    ? 'bg-rose-700 text-white shadow-sm'
                    : 'bg-rose-50 text-rose-800 border border-rose-500 hover:bg-rose-100'
                }`}
              >
                <span aria-hidden="true" className="mr-1">🚫</span> 구매 회피 (AVOID)
              </button>
              <button
                type="button"
                onClick={() => setSelectedVerdict('CAUTION')}
                aria-pressed={selectedVerdict === 'CAUTION'}
                className={`px-2.5 py-1 min-h-[44px] inline-flex items-center text-xs font-medium rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                  selectedVerdict === 'CAUTION'
                    ? 'bg-amber-500 text-slate-950 font-extrabold shadow-sm'
                    : 'bg-amber-50 text-amber-900 border border-amber-600 hover:bg-amber-100'
                }`}
              >
                <span aria-hidden="true" className="mr-1">⚠️</span> 주의 요망 (CAUTION)
              </button>
              <button
                type="button"
                onClick={() => setSelectedVerdict('BUY_SAFE')}
                aria-pressed={selectedVerdict === 'BUY_SAFE'}
                className={`px-2.5 py-1 min-h-[44px] inline-flex items-center text-xs font-medium rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                  selectedVerdict === 'BUY_SAFE'
                    ? 'bg-emerald-700 text-white shadow-sm'
                    : 'bg-emerald-50 text-emerald-800 border border-emerald-600 hover:bg-emerald-100'
                }`}
              >
                <span aria-hidden="true" className="mr-1">✅</span> 안심 추천 (BUY SAFE)
              </button>
            </div>
          </div>

          {/* Year Range Filter */}
          <div role="group" aria-labelledby="year-filter-heading" className="space-y-1.5">
            <div id="year-filter-heading" className="text-xs font-semibold text-slate-700">연식 대역</div>
            <div className="flex flex-wrap gap-1.5">
              <button
                type="button"
                onClick={() => setSelectedYearRange('ALL')}
                aria-pressed={selectedYearRange === 'ALL'}
                className={`px-2.5 py-1 min-h-[44px] inline-flex items-center text-xs font-medium rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                  selectedYearRange === 'ALL'
                    ? 'bg-slate-800 text-white'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                전체 연식
              </button>
              <button
                type="button"
                onClick={() => setSelectedYearRange('EARLY')}
                aria-pressed={selectedYearRange === 'EARLY'}
                className={`px-2.5 py-1 min-h-[44px] inline-flex items-center text-xs font-medium rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                  selectedYearRange === 'EARLY'
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                초기형 (2017~2020)
              </button>
              <button
                type="button"
                onClick={() => setSelectedYearRange('MID')}
                aria-pressed={selectedYearRange === 'MID'}
                className={`px-2.5 py-1 min-h-[44px] inline-flex items-center text-xs font-medium rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                  selectedYearRange === 'MID'
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                과도기 (2021~2023)
              </button>
              <button
                type="button"
                onClick={() => setSelectedYearRange('LATE')}
                aria-pressed={selectedYearRange === 'LATE'}
                className={`px-2.5 py-1 min-h-[44px] inline-flex items-center text-xs font-medium rounded-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                  selectedYearRange === 'LATE'
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                최신형 (2024년 이후)
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* 4. MODEL CARDS GRID */}
      <section aria-labelledby="model-reliability-heading" className="space-y-4">
        <h2 id="model-reliability-heading" className="text-2xl font-bold text-slate-900 mb-6">차종별 신뢰성 상세 분석</h2>
        <div className="flex items-center justify-between">
          <div className="text-sm font-semibold text-slate-700" role="status" aria-live="polite" aria-atomic="true">
            총 <strong className="text-slate-900">{sortedModels.length}</strong>개 차종 표시 중
          </div>
          {hasActiveFilter && (
            <div className="text-xs text-blue-800 font-semibold">
              필터 적용됨
            </div>
          )}
        </div>

        {sortedModels.length === 0 ? (
          <div className="text-center py-16 bg-white rounded-3xl border border-slate-200 space-y-3">
            <div className="text-4xl" aria-hidden="true">🔍</div>
            <h3 className="text-lg font-bold text-slate-800">
              {allModels.length === 0 ? '등록된 차종 신뢰성 데이터가 없습니다' : '일치하는 차종 데이터가 없습니다'}
            </h3>
            <p className="text-sm text-slate-700 max-w-md mx-auto">
              {allModels.length === 0
                ? '현재 분석 가능한 전기차 결함 데이터가 없습니다.'
                : '검색어나 필터 조건을 변경해 보세요. 다양한 연식과 브랜드를 종합적으로 제공합니다.'}
            </p>
            {hasActiveFilter && (
              <button
                type="button"
                onClick={() => {
                  resetFilters();
                  searchInputRef.current?.focus();
                }}
                className="mt-2 px-4 py-2 min-h-[44px] inline-flex items-center bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold rounded-xl transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
              >
                전체 모델 보기
              </button>
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
            {renderedModelCards}
          </div>
        )}
      </section>

      {/* 5. OUT-OF-WARRANTY REPAIR COST MATRIX TABLE */}
      <section aria-labelledby="repair-cost-heading" className="bg-white rounded-3xl p-6 sm:p-8 shadow-sm border border-slate-200 space-y-6">
        <div className="max-w-3xl space-y-2">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-rose-50 text-rose-800 text-xs font-bold border border-rose-200">
            <span aria-hidden="true">💣</span>
            <span>중고 전기차 구매자 필수 참고</span>
          </div>
          <h2 id="repair-cost-heading" className="text-2xl font-bold text-slate-900 tracking-tight">
            보증 만료 후 폭탄 수리비 및 핵심 부품별 교체 비용 매트릭스
          </h2>
          <p className="text-sm text-slate-700 leading-relaxed">
            전기차는 일반 내연기관 차량과 달리 핵심 전동화 부품(배터리, ICCU, 모터/인버터)의 무상 보증(8년/16만 km 등)이 종료되거나 하부 긁힘으로 보증이 거부될 경우 천문학적인 수리비가 청구됩니다. 실제 서비스센터 견적 기준 데이터입니다.
          </p>
        </div>

        <div
          tabIndex={0}
          role="region"
          aria-label="보증 만료 후 부품별 수리비 매트릭스 표 스크롤 영역"
          className="overflow-x-auto table-scroll-container border border-slate-200 rounded-2xl focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
        >
          <div className="sm:hidden sticky left-0 flex items-center justify-between px-3 py-1.5 text-[11px] font-medium text-slate-600 bg-slate-50 border-b border-slate-200 select-none" aria-hidden="true"><span>← 좌우로 밀어서 부품별 수리비 확인</span><span className="text-[10px] text-blue-700 font-semibold">가로 스크롤 ↔</span></div>
          <table className="w-full min-w-[700px] text-left text-xs sm:text-sm border-collapse" aria-label="보증 만료 후 폭탄 수리비 및 핵심 부품별 교체 비용 매트릭스">
            <caption className="p-4 text-left font-bold text-slate-900 text-sm sm:text-base border-b border-slate-100 bg-slate-50/50">
              보증 만료 후 폭탄 수리비 및 핵심 부품별 교체 비용 매트릭스
              <span className="block text-xs font-normal text-slate-700 mt-1">
                주요 전동화 부품별 표준 보증 기간, 고위험 취약 모델 및 센터 공식 견적 비교
              </span>
            </caption>
            <thead>
              <tr className="bg-slate-900 text-white">
                <th scope="col" className="p-4 font-semibold min-w-[130px] sm:min-w-[180px] sm:sticky sm:left-0 bg-slate-900 z-10">핵심 부품명</th>
                <th scope="col" className="p-4 font-semibold min-w-[160px]">예상 교체 비용</th>
                <th scope="col" className="p-4 font-semibold min-w-[140px]">표준 보증 기준</th>
                <th scope="col" className="p-4 font-semibold min-w-[180px]">고위험 취약 차종</th>
                <th scope="col" className="p-4 font-semibold min-w-[260px]">치명적 경고 및 주의사항</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {repairCostMatrix.length === 0 ? (
                <tr>
                  <td colSpan={5} className="p-8 text-center text-slate-700 text-sm">
                    등록된 보증 외 수리비 매트릭스 데이터가 없습니다.
                  </td>
                </tr>
              ) : (
                renderedRepairCostRows
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* 6. CONSUMER SURVIVAL GUIDE BANNER */}
      <section aria-labelledby="recall-banner-heading" className="bg-gradient-to-r from-blue-900 to-indigo-900 text-white rounded-3xl p-6 sm:p-8 shadow-lg flex flex-col md:flex-row items-center justify-between gap-6">
        <div className="space-y-2 max-w-2xl">
          <h2 id="recall-banner-heading" className="text-xl sm:text-2xl font-black">
            <span aria-hidden="true" className="mr-1.5">🚨</span>내 차의 공식 화재 리콜 및 배터리 제조사가 궁금하신가요?
          </h2>
          <p className="text-sm text-blue-200 leading-relaxed">
            국토교통부 및 자동차리콜센터의 실시간 리콜 캠페인 데이터와 17자리 차대번호(VIN) 조회기를 통해 배터리 제조사(LGES, SK On, CATL, 파라시스)와 긴급 무상 수리 대상 여부를 즉시 확인하세요.
          </p>
        </div>
        <Link
          href="/recall-portal"
          prefetch={false}
          className="px-6 py-3.5 min-h-[44px] inline-flex items-center justify-center gap-1.5 bg-white text-blue-900 hover:bg-blue-50 font-extrabold rounded-2xl shadow-md transition shrink-0 text-sm sm:text-base text-center focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:ring-offset-2 focus-visible:ring-offset-blue-900"
        >
          <span>공식 리콜 &amp; 배터리 조회 포털 가기</span>
          <span aria-hidden="true">&rarr;</span>
        </Link>
      </section>
    </div>
  );
}

interface ModelCardItemProps {
  model: EnrichedModelItem;
}

const ModelCardItem = React.memo(function ModelCardItem({ model }: ModelCardItemProps) {
  const gradeStyle = getGradeBadgeStyle(model.overall_grade);
  const safeDsi = Number.isFinite(model?.avg_dsi)
    ? Math.min(100, Math.max(0, model.avg_dsi)) + 0
    : 0;
  const dsiInfo = getDsiSeverityLevel(safeDsi);

  return (
    <article
      aria-labelledby={`model-title-${model.id}`}
      className="bg-white rounded-3xl p-6 border border-slate-200 shadow-sm hover:shadow-xl transition-all duration-300 motion-reduce:transition-none flex flex-col justify-between"
    >
      <div className="space-y-4">
        {/* Card Header */}
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="text-xs font-semibold text-blue-800 tracking-wide uppercase">
              {[model.brand_name_ko, model.segment].filter(Boolean).join(' · ')}
            </div>
            <h3 id={`model-title-${model.id}`} className="text-xl font-extrabold text-slate-900 mt-0.5 tracking-tight break-words">
              {model.name}
            </h3>
          </div>
          <div
            className={`px-3 py-1 rounded-2xl border font-black text-sm sm:text-base shrink-0 ${gradeStyle.bg} ${gradeStyle.text} ${gradeStyle.border}`}
            title={`내구성 등급: ${model.overall_grade || '-'}`}
          >
            {model.overall_grade || '-'} 등급
          </div>
        </div>

        {/* DSI Gauge */}
        <div
          role="region"
          aria-labelledby={`model-dsi-title-${model.id}`}
          aria-describedby={`model-dsi-desc-${model.id}`}
          className="bg-slate-50 rounded-2xl p-3.5 border border-slate-100 space-y-2"
        >
          <div className="flex items-center justify-between text-xs">
            <span id={`model-dsi-title-${model.id}`} className="font-semibold text-slate-700">
              평균 결함 심각도 (DSI)
            </span>
            <span className={`font-black text-sm ${dsiInfo.textColor}`}>
              {safeDsi.toFixed(1)}점
            </span>
          </div>
          <div
            role="progressbar"
            aria-valuenow={Math.min(100, Math.max(0, Math.round(safeDsi)))}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label={`${model.brand_name_ko} ${model.name} 평균 결함 심각도 지수 DSI`}
            aria-valuetext={`${safeDsi.toFixed(1)}점 (${dsiInfo.label})`}
            aria-describedby={`model-dsi-desc-${model.id}`}
            className="w-full bg-slate-200 border border-slate-500 rounded-full h-2.5 overflow-hidden"
          >
            <div
              className={`h-full rounded-full transition-all duration-300 motion-reduce:transition-none ${getHighContrastDsiBarBgClass(safeDsi)}`}
              style={{ width: `${Math.min(100, Math.max(10, safeDsi))}%` }}
            />
          </div>
          <div id={`model-dsi-desc-${model.id}`} className="flex justify-between text-xs text-slate-700 font-semibold">
            <span>안전 (0점)</span>
            <span className={dsiInfo.textColor}>{dsiInfo.label}</span>
            <span>치명 (100점)</span>
          </div>
        </div>

        {/* Year Evaluations Accordion List */}
        <div className="space-y-2">
          <div className="text-xs font-bold text-slate-700">연식별 내구성 평가</div>
          <ul
            role="list"
            tabIndex={0}
            aria-label={`${model.brand_name_ko} ${model.name} 연식별 평가 목록`}
            className="space-y-2 max-h-56 overflow-y-auto focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 rounded-lg outline-none list-none m-0 p-0 pr-1"
          >
            {(!model.year_evaluations || model.year_evaluations.length === 0) ? (
              <li className="p-3 text-center text-xs text-slate-700 bg-slate-50 rounded-xl">
                연식별 세부 평가 데이터가 없습니다.
              </li>
            ) : (
              model.year_evaluations.map((yEval, idx) => {
                if (!yEval || typeof yEval !== 'object') return null;
                const vInfo = getVerdictBadgeInfo(yEval.verdict);
                const safeRate = Number.isFinite(yEval.incident_rate)
                  ? Math.min(100, Math.max(0, yEval.incident_rate)) + 0
                  : 0;

                return (
                  <li
                    key={`${yEval.year ?? 'yr'}-${idx}`}
                    className={`p-2.5 rounded-xl border text-xs space-y-1 ${
                      yEval.verdict === 'AVOID'
                        ? 'bg-rose-50/70 border-rose-200 text-rose-950'
                        : yEval.verdict === 'CAUTION'
                        ? 'bg-amber-50/70 border-amber-200 text-amber-950'
                        : yEval.verdict === 'BUY_SAFE'
                        ? 'bg-emerald-50/70 border-emerald-200 text-emerald-950'
                        : 'bg-slate-50 border-slate-200 text-slate-900'
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-bold">{yEval.year ?? '-'}년식</span>
                      <span className={`px-2 py-0.5 rounded-full font-extrabold text-[10px] ${vInfo.badgeClass}`}>
                        {yEval.verdict === 'AVOID'
                          ? '구매 회피'
                          : yEval.verdict === 'CAUTION'
                          ? '주의 요망'
                          : yEval.verdict === 'BUY_SAFE'
                          ? '안심 추천'
                          : '정보 부족'}
                      </span>
                    </div>
                    <div className="text-[11px] font-medium leading-snug">
                      {sanitizeAndMaskText(yEval.primary_defect) || '특이 결함 없음'}
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-[10px] text-slate-700 pt-1 border-t border-slate-200/40">
                      <span>발생률: <strong>{safeRate}%</strong></span>
                      <span>예상 수리비: <strong>{yEval.estimated_repair_cost || '-'}</strong></span>
                    </div>
                  </li>
                );
              })
            )}
          </ul>
        </div>

        {/* Authentic Owner Quote */}
        {(() => {
          const rawFirstQuote = model.year_evaluations?.find(
            (y) => y && typeof y.raw_quote === 'string' && y.raw_quote.trim().length > 0
          )?.raw_quote;
          const firstQuote = sanitizeAndMaskText(rawFirstQuote);
          if (!firstQuote) return null;
          return (
            <div className="p-3 bg-slate-50 rounded-xl border border-slate-200/80 text-xs text-slate-700 italic">
              <span className="text-slate-700 font-serif mr-1">&ldquo;</span>
              {firstQuote}
              <span className="text-slate-700 font-serif ml-1">&rdquo;</span>
            </div>
          );
        })()}
      </div>

      {/* Card Action Link */}
      <div className="pt-4 mt-4 border-t border-slate-100 flex items-center justify-between">
        <Link
          href={`/recall-portal?model=${encodeURIComponent(model.name || '')}&brand=${encodeURIComponent(model.brand_name_ko || '')}`}
          prefetch={false}
          className="text-xs font-bold text-blue-800 hover:text-blue-950 min-h-[44px] flex items-center gap-1.5 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 rounded"
        >
          <span aria-hidden="true">🚨</span>
          <span>이 차종 공식 리콜·화재 조회</span>
          <span aria-hidden="true">&rarr;</span>
        </Link>
      </div>
    </article>
  );
});
