'use client';

import React, { memo } from 'react';
import { resolveAlertSeverity } from '@/lib/subsidyCalculations';
import { getStatusLabel } from './SubsidyBadge';

export interface SubsidyProgressBarProps {
  depletionRate: number;
  deliveredUnits: number;
  appliedUnits: number;
  remainingUnits: number;
  announcedUnits: number;
  regionName: string;
  categoryLabel: string;
  status?: string;
  showDetails?: boolean;
}

/**
 * Pure Helper: WCAG AA compliant color-coding thresholds for depletion rates:
 * - Depleted (>= 100% or 'DEPLETED'): slate-300 text, bg-slate-500 bar
 * - Critical (>= 95% or 'CRITICAL'): rose-400 text, bg-rose-500 bar
 * - Warning (80% ~ 94.9% or 'WARNING'): orange-400 text, bg-orange-500 bar
 * - Caution (60% ~ 79.9% or 'CAUTION'): amber-400 text, bg-amber-400 bar
 * - Healthy (< 60% or 'HEALTHY' / 'AVAILABLE'): emerald-400 text, bg-emerald-500 bar
 */
export const getDepletionColor = (rate: number, status?: string) => {
  const safeRate = typeof rate === 'number' && Number.isFinite(rate) ? rate : 0;
  const norm = (status || '').trim().toUpperCase();
  if (norm === 'DEPLETED' || norm === 'EXHAUSTED' || norm === 'CLOSED' || norm === 'END' || safeRate >= 100) {
    return {
      text: 'text-slate-300',
      bar: 'bg-slate-500',
      dot: 'bg-slate-500',
    };
  }
  if (norm === 'CRITICAL' || norm === 'DANGER' || norm === 'EMERGENCY' || safeRate >= 95) {
    return {
      text: 'text-rose-400',
      bar: 'bg-rose-500',
      dot: 'bg-rose-500',
    };
  }
  if (norm === 'WARNING' || safeRate >= 80) {
    return {
      text: 'text-orange-400',
      bar: 'bg-orange-500',
      dot: 'bg-orange-500',
    };
  }
  if (norm === 'CAUTION' || safeRate >= 60) {
    return {
      text: 'text-amber-400',
      bar: 'bg-amber-400',
      dot: 'bg-amber-400',
    };
  }
  return {
    text: 'text-emerald-400',
    bar: 'bg-emerald-500',
    dot: 'bg-emerald-500',
  };
};

const LEADING_EMOJI_SPACE_RE = /^[^a-zA-Z0-9가-힣]+\s*/;

const toSafeNonNeg = (value: unknown): number =>
  typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : 0;

const isValidNonNeg = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0;

export const SubsidyProgressBar = memo(function SubsidyProgressBar({
  depletionRate,
  deliveredUnits,
  appliedUnits,
  remainingUnits,
  announcedUnits,
  regionName,
  categoryLabel,
  status,
  showDetails = true,
}: SubsidyProgressBarProps) {
  const safeRegionName = (typeof regionName === 'string' && regionName.trim()) || '해당 지역';
  const safeCategoryLabel = (typeof categoryLabel === 'string' && categoryLabel.trim()) || '전기차';
  const displayAnnounced = toSafeNonNeg(announcedUnits);
  const safeAnnounced = displayAnnounced > 0 ? displayAnnounced : 1;
  const safeDelivered = toSafeNonNeg(deliveredUnits);
  const safeApplied = toSafeNonNeg(appliedUnits);
  const safeDepletion = isValidNonNeg(depletionRate)
    ? toSafeNonNeg(depletionRate)
    : displayAnnounced > 0
    ? ((safeApplied / safeAnnounced) * 100) || 0
    : 0;
  const safeRemaining = isValidNonNeg(remainingUnits)
    ? toSafeNonNeg(remainingUnits)
    : Math.max(0, displayAnnounced - safeApplied) || 0;

  const rawDeliveredPct = displayAnnounced > 0 ? Math.round((safeDelivered / safeAnnounced) * 100) : 0;
  const deliveredPct = Number.isFinite(rawDeliveredPct) ? Math.min(100, Math.max(0, rawDeliveredPct)) || 0 : 0;
  const rawPendingPct = safeDepletion - deliveredPct;
  const pendingPct = Number.isFinite(rawPendingPct) ? Math.max(0, Math.min(100 - deliveredPct, rawPendingPct)) || 0 : 0;
  const remainingPct = Math.max(0, 100 - (deliveredPct + pendingPct)) || 0;
  const pendingCount = Math.max(0, safeApplied - safeDelivered) || 0;
  const effectiveStatus =
    typeof status === 'string' && status.trim()
      ? status
      : resolveAlertSeverity(undefined, safeDepletion);
  const colorScheme = getDepletionColor(safeDepletion, effectiveStatus);
  const cleanStatusLabel = getStatusLabel(effectiveStatus).replace(LEADING_EMOJI_SPACE_RE, '');

  return (
    <div className="space-y-1.5 pt-1">
      {showDetails && (
        <div className="flex justify-between items-center text-xs">
          <span className="font-semibold text-slate-300">
            소진율 <strong className={`${colorScheme.text} text-sm`}>{safeDepletion.toFixed(1)}%</strong>
          </span>
          <span className="text-slate-300 text-[11px] font-medium">
            잔여 <strong className="text-emerald-400 font-bold">{safeRemaining.toLocaleString('ko-KR')}</strong> / {displayAnnounced.toLocaleString('ko-KR')}대
          </span>
        </div>
      )}

      {/* WCAG AA Multi-Layer Progress Bar with Non-Text Contrast >= 3:1 (upgraded from border-slate-600 to border-slate-500 for 3.75:1 on bg-slate-900) */}
      <div
        role="progressbar"
        aria-valuenow={Math.min(100, Math.max(0, Math.round(safeDepletion)))}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`${safeRegionName} ${safeCategoryLabel} 보조금 소진율`}
        aria-valuetext={`소진율 ${safeDepletion.toFixed(1)}% (${cleanStatusLabel}), 잔여 ${safeRemaining.toLocaleString('ko-KR')}대`}
        className="w-full bg-slate-950 rounded-full h-3.5 overflow-hidden flex relative border border-slate-500"
      >
        {/* Layer 1: Confirmed Delivered */}
        {deliveredPct > 0 && (
          <div
            style={{ width: `${deliveredPct}%` }}
            className="bg-blue-500 h-full border-r border-slate-950 transition-all duration-500"
            title={`출고 완료: ${safeDelivered.toLocaleString('ko-KR')}대 (${deliveredPct}%)`}
            aria-hidden="true"
          />
        )}
        {/* Layer 2: Pending Applications with Alert Threshold Color Coding */}
        {pendingPct > 0 && (
          <div
            style={{ width: `${pendingPct}%` }}
            className={`${colorScheme.bar} h-full border-r border-slate-950 transition-all duration-500`}
            title={`접수 대기: ${pendingCount.toLocaleString('ko-KR')}대 (${pendingPct.toFixed(1)}%)`}
            aria-hidden="true"
          />
        )}
        {/* Layer 3: Remaining (unfilled bg-slate-950 track ensures >= 4.24:1 contrast against all bar segments) */}
        {remainingPct > 0 && (
          <div
            style={{ width: `${remainingPct}%` }}
            className="h-full"
            title={`잔여: ${safeRemaining.toLocaleString('ko-KR')}대 (${remainingPct.toFixed(1)}%)`}
            aria-hidden="true"
          />
        )}
      </div>

      {showDetails && (
        <div className="flex flex-wrap gap-x-2 gap-y-0.5 justify-between text-[10px] sm:text-[11px] text-slate-300 font-medium pt-0.5">
          <span className="flex items-center gap-1">
            <span className="w-2 h-2 rounded-full bg-blue-500 inline-block" aria-hidden="true" />
            출고 {safeDelivered.toLocaleString('ko-KR')}대
          </span>
          <span className="flex items-center gap-1">
            <span className={`w-2 h-2 rounded-full ${colorScheme.dot} inline-block`} aria-hidden="true" />
            심사중 {pendingCount.toLocaleString('ko-KR')}대
          </span>
          <span className="flex items-center gap-1">
            <span className="w-2 h-2 rounded-full bg-slate-950 inline-block border border-slate-400" aria-hidden="true" />
            잔여 {safeRemaining.toLocaleString('ko-KR')}대
          </span>
        </div>
      )}
    </div>
  );
});

export default SubsidyProgressBar;
