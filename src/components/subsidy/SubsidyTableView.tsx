'use client';

import React, { memo, useCallback, useMemo, useState } from 'react';
import { RegionEntry, CategoryMetrics, AlertSeverity, MunicipalityMetrics } from '@/types/subsidy';
import { resolveAlertSeverity } from '@/lib/subsidyCalculations';
import type { RegionSortOption } from '@/lib/subsidyCalculations';
import SubsidyBadge, { getStatusLabel } from './SubsidyBadge';

export type CategoryType = 'passenger' | 'commercial' | 'bus';
export type SortOption = RegionSortOption;

export interface SubsidyTableViewProps {
  regions?: RegionEntry[];
  selectedCategory: CategoryType;
  sortOption: SortOption;
  onSortChange: (newSort: SortOption) => void;
  expandedRegions?: Record<string, boolean>;
  onToggleExpand: (regionId: string) => void;
  onSelectForCalc: (regionId: string) => void;
}

// Pure Helper: Normalize numeric metrics to finite non-negative numbers without -0
const toSafeNonNeg = (value: unknown): number =>
  typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : 0;

const isValidNonNeg = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0;

const LEADING_EMOJI_SPACE_RE = /^[^a-zA-Z0-9가-힣]+\s*/;

// Module-level frozen fallbacks (Zero-GC pressure)
const EMPTY_REGIONS: readonly RegionEntry[] = Object.freeze([]);
const EMPTY_MUNIS: readonly MunicipalityMetrics[] = Object.freeze([]);
const EMPTY_EXPANDED: Readonly<Record<string, boolean>> = Object.freeze({});

const FALLBACK_CATEGORY_METRICS: Readonly<CategoryMetrics> = Object.freeze({
  status: 'HEALTHY' as AlertSeverity,
  announced_units: 0,
  applied_units: 0,
  delivered_units: 0,
  remaining_units: 0,
  depletion_rate: 0,
  delivery_rate: 0,
  max_local_subsidy_krw: 0,
  max_total_subsidy_krw: 0,
});

function normalizeTableStatus(status: unknown, fallbackRate: number): AlertSeverity {
  const normalized = typeof status === 'string' ? status.trim().toUpperCase() : '';
  switch (normalized) {
    case 'HEALTHY':
    case 'AVAILABLE':
      return 'HEALTHY';
    case 'CAUTION':
      return 'CAUTION';
    case 'WARNING':
      return 'WARNING';
    case 'CRITICAL':
    case 'DANGER':
    case 'EMERGENCY':
      return 'CRITICAL';
    case 'DEPLETED':
    case 'EXHAUSTED':
    case 'CLOSED':
    case 'END':
      return 'DEPLETED';
    default:
      return resolveAlertSeverity(undefined, fallbackRate);
  }
}

function getSortAria(
  col: 'NAME' | 'REMAINING' | 'DEPLETION' | 'LOCAL_SUBSIDY',
  sortOption: SortOption
): 'ascending' | 'descending' | 'none' {
  const normSort = String(sortOption || 'DEPLETION_DESC').trim().toUpperCase();
  switch (col) {
    case 'NAME':
      return normSort === 'NAME_ASC'
        ? 'ascending'
        : normSort === 'NAME_DESC'
        ? 'descending'
        : 'none';
    case 'REMAINING':
      return normSort === 'REMAINING_ASC'
        ? 'ascending'
        : normSort === 'REMAINING_DESC'
        ? 'descending'
        : 'none';
    case 'DEPLETION':
      return normSort === 'DEPLETION_DESC'
        ? 'descending'
        : normSort === 'DEPLETION_ASC'
        ? 'ascending'
        : 'none';
    case 'LOCAL_SUBSIDY':
      return normSort === 'LOCAL_SUBSIDY_DESC'
        ? 'descending'
        : normSort === 'LOCAL_SUBSIDY_ASC'
        ? 'ascending'
        : 'none';
    default:
      return 'none';
  }
}

interface SubsidyTableRowProps {
  region: RegionEntry;
  regionKey: string;
  selectedCategory: CategoryType;
  isExpanded: boolean;
  onToggleExpand: (regionId: string) => void;
  onSelectForCalc: (regionId: string) => void;
}

const SubsidyTableRow = memo(function SubsidyTableRow({
  region,
  regionKey,
  selectedCategory,
  isExpanded,
  onToggleExpand,
  onSelectForCalc,
}: SubsidyTableRowProps) {
  const cat: CategoryMetrics = region?.categories?.[selectedCategory] ?? FALLBACK_CATEGORY_METRICS;
  const announced = toSafeNonNeg(cat?.announced_units);
  const applied = toSafeNonNeg(cat?.applied_units);
  const remaining = isValidNonNeg(cat?.remaining_units)
    ? toSafeNonNeg(cat.remaining_units)
    : Math.max(0, announced - applied) || 0;
  const depletionRate = isValidNonNeg(cat?.depletion_rate)
    ? toSafeNonNeg(cat.depletion_rate)
    : announced > 0
    ? ((applied / announced) * 100) || 0
    : 0;

  const maxLocalSubsidy = toSafeNonNeg(cat?.max_local_subsidy_krw);
  const maxTotalSubsidy = toSafeNonNeg(cat?.max_total_subsidy_krw);

  const munis = Array.isArray(region?.municipalities) ? region.municipalities : EMPTY_MUNIS;
  const hasMunis = munis.length > 0;
  const regionName = (typeof region?.name_ko === 'string' && region.name_ko.trim()) || '해당 지역';
  const regionId =
    (typeof region?.region_id === 'string' && region.region_id.trim()) ||
    (typeof region?.iso_code === 'string' && region.iso_code.trim()) ||
    regionName;
  const toggleKey = regionKey || regionId;
  const safeDomId = String(toggleKey).trim().replace(/\s+/g, '-') || 'unknown';
  const categoryLabel = selectedCategory === 'passenger' ? '전기승용' : selectedCategory === 'commercial' ? '전기화물' : '전기승합';
  const effectiveStatus = normalizeTableStatus(cat?.status, depletionRate);
  const isDepleted = effectiveStatus === 'DEPLETED' || depletionRate >= 100;
  const isCriticalStatus = effectiveStatus === 'CRITICAL';
  const isWarningStatus = effectiveStatus === 'WARNING';
  const isCautionStatus = effectiveStatus === 'CAUTION';

  // Memoized stable row handlers to prevent recreating closures on every render
  const handleToggle = useCallback(() => {
    onToggleExpand(toggleKey);
  }, [onToggleExpand, toggleKey]);

  const handleSelectCalc = useCallback(() => {
    onSelectForCalc(regionId);
  }, [onSelectForCalc, regionId]);

  // Performance optimization: Lazy render sub-municipalities once opened.
  // Maintains persistent DOM element with hidden={!isExpanded} to fulfill W3C ARIA aria-controls contract.
  const [hasBeenExpanded, setHasBeenExpanded] = useState(isExpanded);
  if (isExpanded && !hasBeenExpanded) {
    setHasBeenExpanded(true);
  }

  // Memoized sub-municipalities list to prevent re-mapping
  const shouldRenderMunis = isExpanded || hasBeenExpanded;
  const renderedMunis = useMemo(() => {
    if (!shouldRenderMunis) return null;
    const seenMuniKeys = new Set<string>();
    return munis.map((muni, idx) => {
      if (!muni || typeof muni !== 'object') return null;
      const muniAnnounced = toSafeNonNeg(muni.announced_units);
      const muniApplied = toSafeNonNeg(muni.applied_units);
      const muniRemaining = isValidNonNeg(muni.remaining_units)
        ? toSafeNonNeg(muni.remaining_units)
        : Math.max(0, muniAnnounced - muniApplied) || 0;
      const muniDepletion = isValidNonNeg(muni.depletion_rate)
        ? toSafeNonNeg(muni.depletion_rate)
        : muniAnnounced > 0
        ? ((muniApplied / muniAnnounced) * 100) || 0
        : 0;
      const muniLocalSubsidy = toSafeNonNeg(muni.local_subsidy_krw);
      const muniStatus = normalizeTableStatus(muni.status, muniDepletion);
      const rawMuniId = typeof muni.muni_id === 'string' && muni.muni_id.trim();
      const muniNameSafe = (typeof muni.name_ko === 'string' && muni.name_ko.trim()) || 'muni';
      const baseMuniKey = rawMuniId || `${regionId}-${muniNameSafe}-${idx}`;
      const muniKey = seenMuniKeys.has(baseMuniKey) ? `${baseMuniKey}-${idx}` : baseMuniKey;
      seenMuniKeys.add(muniKey);

      return (
        <tr key={muniKey} className="group hover:bg-slate-900/50">
          <th scope="row" className="p-2 font-medium text-slate-200 whitespace-nowrap sticky left-0 bg-slate-950 group-hover:bg-slate-900 z-10 border-r border-slate-800 shadow-[2px_0_8px_rgba(0,0,0,0.4)]">
            {(typeof muni.name_ko === 'string' && muni.name_ko.trim()) || '세부 지자체'}
          </th>
          <td className="p-2 text-right font-mono text-slate-300">
            {((muniLocalSubsidy) / 10000).toLocaleString('ko-KR')}만 원
          </td>
          <td className="p-2 text-right font-mono font-bold text-emerald-400">
            {muniRemaining.toLocaleString('ko-KR')}대
          </td>
          <td className="p-2 text-center font-mono text-amber-300 font-semibold">
            {muniDepletion.toFixed(1)}%
          </td>
          <td className="p-2 text-center">
            <SubsidyBadge status={muniStatus} />
          </td>
        </tr>
      );
    });
  }, [shouldRenderMunis, munis, regionId]);

  const cleanStatus = getStatusLabel(effectiveStatus).replace(LEADING_EMOJI_SPACE_RE, '');

  return (
    <React.Fragment>
      <tr className="hover:bg-slate-900/60 transition group">
        {/* Row Header with scope="row" */}
        <th
          scope="row"
          className="p-3.5 font-semibold text-white whitespace-nowrap sticky left-0 bg-slate-950 group-hover:bg-slate-900 z-10 border-r border-slate-800 shadow-[2px_0_8px_rgba(0,0,0,0.4)]"
        >
          <div className="flex items-center gap-2">
            <span>{regionName}</span>
            {region?.iso_code && (
              <span className="text-[10px] text-slate-300 font-mono font-normal">
                {region.iso_code}
              </span>
            )}
            {region?.supplementary_budget_added && (
              <span className="text-[9px] px-1.5 py-0.5 bg-emerald-950 text-emerald-300 border border-emerald-500/40 rounded font-normal">
                추경
              </span>
            )}
          </div>
        </th>

        {/* Quota Numbers */}
        <td className="p-3.5 text-right font-mono text-slate-200">
          {announced.toLocaleString('ko-KR')}대
        </td>
        <td className="p-3.5 text-right font-mono text-blue-400">
          {applied.toLocaleString('ko-KR')}대
        </td>
        <td className="p-3.5 text-right font-mono font-bold text-emerald-400">
          {remaining.toLocaleString('ko-KR')}대
        </td>

        {/* Depletion Rate & Mini Progress Bar */}
        <td className="p-3.5 text-center min-w-[130px]">
          <div className="flex flex-col items-center gap-1">
            <span
              className={`font-extrabold font-mono ${
                isDepleted
                  ? 'text-slate-300'
                  : isCriticalStatus || depletionRate >= 95
                  ? 'text-rose-400'
                  : isWarningStatus || depletionRate >= 80
                  ? 'text-orange-400'
                  : isCautionStatus || depletionRate >= 60
                  ? 'text-amber-400'
                  : 'text-emerald-400'
              }`}
            >
              {depletionRate.toFixed(1)}%
            </span>
            <div
              role="progressbar"
              aria-valuenow={Math.min(100, Math.max(0, Math.round(depletionRate)))}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label={`${regionName} ${categoryLabel} 소진율`}
              aria-valuetext={`소진율 ${depletionRate.toFixed(1)}% (${cleanStatus}), 잔여 ${remaining.toLocaleString('ko-KR')}대`}
              className="w-24 bg-slate-900 rounded-full h-2 overflow-hidden flex border border-slate-500"
            >
              <div
                style={{ width: `${Math.min(100, Math.max(0, depletionRate))}%` }}
                aria-hidden="true"
                className={`h-full ${
                  isDepleted
                    ? 'bg-slate-500'
                    : isCriticalStatus || depletionRate >= 95
                    ? 'bg-rose-500'
                    : isWarningStatus || depletionRate >= 80
                    ? 'bg-orange-500'
                    : isCautionStatus || depletionRate >= 60
                    ? 'bg-amber-400'
                    : 'bg-emerald-400'
                }`}
              />
            </div>
          </div>
        </td>

        {/* Subsidies */}
        <td className="p-3.5 text-right font-mono font-medium text-slate-200">
          {((maxLocalSubsidy) / 10000).toLocaleString('ko-KR')}만 원
        </td>
        <td className="p-3.5 text-right font-mono font-bold text-amber-400">
          {((maxTotalSubsidy) / 10000).toLocaleString('ko-KR')}만 원
        </td>

        {/* Alert Status */}
        <td className="p-3.5 text-center whitespace-nowrap">
          <SubsidyBadge status={effectiveStatus} />
        </td>

        {/* Sub-Municipalities Collapsible Toggle */}
        <td className="p-3.5 text-center whitespace-nowrap">
          {hasMunis ? (
            <button
              type="button"
              onClick={handleToggle}
              aria-expanded={isExpanded}
              aria-controls={'muni-details-table-' + safeDomId}
              aria-label={
                isExpanded
                  ? `${regionName} 세부 시·군·구 ${munis.length}개 현황 접기`
                  : `${regionName} ${munis.length}개 시·군 세부 현황 보기`
              }
              className="px-2.5 py-1.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center gap-1 text-xs rounded-lg bg-slate-900 hover:bg-slate-800 text-slate-300 font-medium border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
            >
              <span>{isExpanded ? '접기' : `${munis.length}개 시·군`}</span>
              <span aria-hidden="true">{isExpanded ? '▲' : '▼'}</span>
            </button>
          ) : (
            <span className="text-slate-300 text-xs">-</span>
          )}
        </td>

        {/* Action */}
        <td className="p-3.5 text-center whitespace-nowrap">
          <button
            type="button"
            onClick={handleSelectCalc}
            aria-label={`${regionName} 보조금으로 계산기 설정`}
            className="px-3 py-1.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center gap-1 text-xs font-semibold rounded-lg bg-blue-600 hover:bg-blue-700 text-white shadow transition focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
          >
            계산 <span aria-hidden="true">⚡</span>
          </button>
        </td>
      </tr>

      {/* Sub-Municipalities Expandable Detail Row (Kept in DOM with hidden={!isExpanded} to fulfill W3C ARIA aria-controls contract) */}
      {hasMunis && (
        <tr hidden={!isExpanded} className={!isExpanded ? 'hidden' : ''}>
          <td colSpan={10} className="p-0 bg-slate-900/90 border-b border-slate-800">
            <div
              id={'muni-details-table-' + safeDomId}
              className="p-4 space-y-2 sticky left-0 max-w-[calc(100vw-4.25rem)] sm:max-w-[calc(100vw-6.25rem)] lg:max-w-full"
            >
              <div className="flex items-center justify-between text-xs text-slate-300 font-bold mb-2">
                <span><span aria-hidden="true">📍</span> {regionName} 관할 세부 시·군·구별 보조금 및 소진율 내역</span>
                <span className="text-[11px] text-slate-300 font-normal">
                  총 {munis.length}개 행정구역
                </span>
              </div>

              <div
                tabIndex={0}
                role="region"
                aria-label={`${regionName} 세부 시·군·구 보조금 현황 스크롤 영역`}
                className="overflow-x-auto table-scroll-container rounded-xl border border-slate-800 bg-slate-950 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400"
              >
                <div className="sm:hidden sticky left-0 flex items-center justify-between px-3 py-1.5 text-[11px] font-medium text-slate-300 bg-slate-900 border-b border-slate-800 select-none" aria-hidden="true">
                  <span>← 좌우로 밀어서 세부 내역 확인</span>
                  <span className="text-[10px] text-amber-300 font-semibold">가로 스크롤 ↔</span>
                </div>
                <table
                  className="w-full min-w-[500px] text-xs text-left border-collapse"
                  aria-label={`${regionName} 세부 시·군·구 보조금 현황표`}
                >
                  <caption className="sr-only">
                    {regionName} 관할 세부 시·군·구별 지방비 보조금 및 잔여 대수 표
                  </caption>
                  <thead>
                    <tr className="bg-slate-900 border-b border-slate-800 text-slate-300 text-[11px]">
                      <th scope="col" className="p-2 font-semibold whitespace-nowrap sticky left-0 bg-slate-900 z-10 border-r border-slate-800 shadow-[2px_0_8px_rgba(0,0,0,0.4)]">
                        시·군·구명
                      </th>
                      <th scope="col" className="p-2 font-semibold text-right">
                        지자체 지원금
                      </th>
                      <th scope="col" className="p-2 font-semibold text-right">
                        잔여 대수
                      </th>
                      <th scope="col" className="p-2 font-semibold text-center">
                        소진율
                      </th>
                      <th scope="col" className="p-2 font-semibold text-center">
                        상태
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {renderedMunis}
                  </tbody>
                </table>
              </div>
            </div>
          </td>
        </tr>
      )}
    </React.Fragment>
  );
});

export const SubsidyTableView = memo(function SubsidyTableView({
  regions = EMPTY_REGIONS as RegionEntry[],
  selectedCategory,
  sortOption,
  onSortChange,
  expandedRegions = EMPTY_EXPANDED,
  onToggleExpand,
  onSelectForCalc,
}: SubsidyTableViewProps) {
  const normSort = String(sortOption || 'DEPLETION_DESC').trim().toUpperCase();

  const handleSortName = useCallback(() => {
    onSortChange(normSort === 'NAME_ASC' ? 'NAME_DESC' : 'NAME_ASC');
  }, [normSort, onSortChange]);

  const handleSortRemaining = useCallback(() => {
    onSortChange(normSort === 'REMAINING_ASC' ? 'REMAINING_DESC' : 'REMAINING_ASC');
  }, [normSort, onSortChange]);

  const handleToggleDepletionSort = useCallback(() => {
    onSortChange(normSort === 'DEPLETION_DESC' ? 'DEPLETION_ASC' : 'DEPLETION_DESC');
  }, [normSort, onSortChange]);

  const handleSortLocalSubsidy = useCallback(() => {
    onSortChange(normSort === 'LOCAL_SUBSIDY_DESC' ? 'LOCAL_SUBSIDY_ASC' : 'LOCAL_SUBSIDY_DESC');
  }, [normSort, onSortChange]);

  // Performance & Stability: Memoization of filtered/sorted rows to prevent unnecessary DOM mutations
  const validRegions = useMemo(
    () => (Array.isArray(regions) ? regions.filter((r) => Boolean(r && typeof r === 'object' && !Array.isArray(r))) : EMPTY_REGIONS),
    [regions]
  );

  const renderedRows = useMemo(() => {
    const safeExpanded = expandedRegions && typeof expandedRegions === 'object' ? expandedRegions : EMPTY_EXPANDED;
    const seenKeys = new Set<string>();
    return validRegions.map((region, idx) => {
      const baseKey =
        (typeof region.region_id === 'string' && region.region_id.trim()) ||
        (typeof region.iso_code === 'string' && region.iso_code.trim()) ||
        (typeof region.name_ko === 'string' && region.name_ko.trim()) ||
        `region-${idx}`;
      const regionKey = seenKeys.has(baseKey) ? `${baseKey}-${idx}` : baseKey;
      seenKeys.add(regionKey);
      const isExpanded = Object.prototype.hasOwnProperty.call(safeExpanded, regionKey)
        ? Boolean(safeExpanded[regionKey])
        : false;
      return (
        <SubsidyTableRow
          key={regionKey}
          region={region}
          regionKey={regionKey}
          selectedCategory={selectedCategory}
          isExpanded={isExpanded}
          onToggleExpand={onToggleExpand}
          onSelectForCalc={onSelectForCalc}
        />
      );
    });
  }, [validRegions, selectedCategory, expandedRegions, onToggleExpand, onSelectForCalc]);

  return (
    <div
      tabIndex={0}
      role="region"
      aria-label="지자체별 보조금 소진율 비교 표 스크롤 영역"
      className="overflow-x-auto table-scroll-container rounded-2xl border border-slate-800 bg-slate-950 shadow-2xl focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400"
    >
      <div className="md:hidden sticky left-0 flex items-center justify-between px-3.5 py-2 text-[11px] font-medium text-slate-300 bg-slate-900 border-b border-slate-800 select-none" aria-hidden="true">
        <span>← 좌우로 밀어서 17개 지자체 비교</span>
        <span className="flex items-center gap-1 font-mono text-[10px] text-amber-400 bg-amber-950 px-2 py-0.5 rounded border border-amber-500/40">
          가로 스크롤 ↔
        </span>
      </div>
      <table
        className="w-full min-w-[840px] text-left text-xs sm:text-sm border-collapse"
        aria-label="전국 지자체별 전기차 보조금 실시간 소진율 및 잔여 쿼터 비교 표"
      >
        <caption className="sr-only">
          전국 17개 지자체별 전기차 보조금 실시간 소진율 및 잔여 쿼터 비교 표
        </caption>
        <thead>
          <tr className="bg-slate-900 border-b border-slate-800 text-slate-300">
            <th
              scope="col"
              aria-sort={getSortAria('NAME', sortOption)}
              className="p-3.5 font-bold whitespace-nowrap sticky left-0 bg-slate-900 z-10 border-r border-slate-800 shadow-[2px_0_8px_rgba(0,0,0,0.4)]"
            >
              <button
                type="button"
                onClick={handleSortName}
                aria-label={`지역명 ${normSort === 'NAME_ASC' ? '내림차순(ㅎ~ㄱ)으로 정렬' : '오름차순(ㄱ~ㅎ)으로 정렬'}`}
                className="min-h-[44px] min-w-[44px] inline-flex items-center gap-1.5 hover:text-white transition focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 rounded px-1.5"
              >
                <span>지역명</span>
                <span aria-hidden="true" className="text-slate-300 text-xs">
                  {normSort === 'NAME_ASC' ? '▲' : normSort === 'NAME_DESC' ? '▼' : '↕'}
                </span>
              </button>
            </th>
            <th scope="col" className="p-3.5 font-bold whitespace-nowrap text-right">
              공고 대수
            </th>
            <th scope="col" className="p-3.5 font-bold whitespace-nowrap text-right">
              접수 대수
            </th>
            <th
              scope="col"
              aria-sort={getSortAria('REMAINING', sortOption)}
              className="p-3.5 font-bold whitespace-nowrap text-right"
            >
              <button
                type="button"
                onClick={handleSortRemaining}
                aria-label={`잔여 대수 ${normSort === 'REMAINING_ASC' ? '많은 순(내림차순)으로 정렬' : '적은 순(오름차순)으로 정렬'}`}
                className="min-h-[44px] min-w-[44px] inline-flex items-center gap-1.5 hover:text-white transition focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 rounded px-1.5 ml-auto"
              >
                <span>잔여 대수</span>
                <span aria-hidden="true" className="text-slate-300 text-xs">
                  {normSort === 'REMAINING_ASC' ? '▲' : normSort === 'REMAINING_DESC' ? '▼' : '↕'}
                </span>
              </button>
            </th>
            <th
              scope="col"
              aria-sort={getSortAria('DEPLETION', sortOption)}
              className="p-3.5 font-bold whitespace-nowrap text-center min-w-[130px]"
            >
              <button
                type="button"
                onClick={handleToggleDepletionSort}
                aria-label={`소진율 ${normSort === 'DEPLETION_DESC' ? '낮은 순(오름차순)으로 정렬' : '높은 순(내림차순)으로 정렬'}`}
                className="min-h-[44px] min-w-[44px] inline-flex items-center gap-1.5 hover:text-white transition focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 rounded px-1.5"
              >
                <span>소진율</span>
                <span aria-hidden="true" className="text-slate-300 text-xs">
                  {normSort === 'DEPLETION_DESC' ? '▼' : normSort === 'DEPLETION_ASC' ? '▲' : '↕'}
                </span>
              </button>
            </th>
            <th
              scope="col"
              aria-sort={getSortAria('LOCAL_SUBSIDY', sortOption)}
              className="p-3.5 font-bold whitespace-nowrap text-right"
            >
              <button
                type="button"
                onClick={handleSortLocalSubsidy}
                aria-label={`지방비 최대 지원금 ${normSort === 'LOCAL_SUBSIDY_DESC' ? '낮은 순(오름차순)으로 정렬' : '높은 순(내림차순)으로 정렬'}`}
                className="min-h-[44px] min-w-[44px] inline-flex items-center gap-1.5 hover:text-white transition focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 rounded px-1.5 ml-auto"
              >
                <span>지방비 최대</span>
                <span aria-hidden="true" className="text-slate-300 text-xs">
                  {normSort === 'LOCAL_SUBSIDY_DESC' ? '▼' : normSort === 'LOCAL_SUBSIDY_ASC' ? '▲' : '↕'}
                </span>
              </button>
            </th>
            <th scope="col" className="p-3.5 font-bold whitespace-nowrap text-right">
              국비+지방비 합산
            </th>
            <th scope="col" className="p-3.5 font-bold whitespace-nowrap text-center">
              경보 상태
            </th>
            <th scope="col" className="p-3.5 font-bold whitespace-nowrap text-center">
              세부 시·군·구
            </th>
            <th scope="col" className="p-3.5 font-bold whitespace-nowrap text-center">
              체감가 계산
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800">
          {renderedRows.length > 0 ? (
            renderedRows
          ) : (
            <tr>
              <td colSpan={10} className="p-8 text-center text-slate-300">
                표시할 지자체 데이터가 없습니다.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
});

export default SubsidyTableView;
