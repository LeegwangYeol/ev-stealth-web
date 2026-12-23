'use client';

import { useEffect, useRef, startTransition } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';

interface SubsidyErrorProps {
  error: Error & { digest?: string };
  reset: () => void;
}

/**
 * Next.js Segment Error Boundary: Subsidy Tracker (/subsidy-tracker)
 * Catches unhandled exceptions during subsidy quota and region calculations.
 */
export default function SubsidyTrackerError({ error, reset }: SubsidyErrorProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const router = useRouter();

  useEffect(() => {
    console.error('Unhandled Subsidy Tracker route error:', error);
    containerRef.current?.focus();
  }, [error]);

  const handleRetry = () => {
    try {
      if (typeof reset === 'function') {
        startTransition(() => {
          router.refresh();
          reset();
        });
      } else if (typeof window !== 'undefined') {
        window.location.reload();
      }
    } catch {
      if (typeof window !== 'undefined') {
        window.location.reload();
      }
    }
  };

  const handleReload = () => {
    if (typeof window !== 'undefined') {
      window.location.reload();
    }
  };

  return (
    <div
      ref={containerRef}
      tabIndex={-1}
      role="alert"
      aria-live="assertive"
      aria-atomic="true"
      aria-labelledby="subsidy-error-heading"
      aria-describedby="subsidy-error-description"
      className="min-h-[60vh] flex items-center justify-center px-4 py-12 outline-none focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 rounded-3xl"
    >
      <div className="max-w-xl w-full bg-slate-900 border border-amber-500/30 rounded-3xl p-8 sm:p-10 shadow-2xl text-center space-y-6">
        <div
          className="w-16 h-16 mx-auto rounded-2xl bg-amber-500/10 border border-amber-500/30 text-amber-400 flex items-center justify-center text-3xl shadow-inner"
          aria-hidden="true"
        >
          ⚡
        </div>

        <div className="space-y-3">
          <h1
            id="subsidy-error-heading"
            className="text-2xl sm:text-3xl font-extrabold text-white tracking-tight"
          >
            보조금 실시간 소진율 데이터를 불러올 수 없습니다
          </h1>
          <p
            id="subsidy-error-description"
            className="text-sm sm:text-base text-slate-200 leading-relaxed max-w-md mx-auto"
          >
            17개 광역시도 지자체 보조금 접수 데이터 동기화 과정에서 일시적인 지연이나 오류가 발생했습니다.
            저장된 기준 데이터로 안전하게 다시 로드할 수 있습니다.
          </p>
          {typeof error?.digest === 'string' && error.digest.trim().length > 0 && (
            <p className="text-xs text-slate-300 font-mono pt-1">
              오류 참조 코드: <span className="bg-slate-800 text-slate-300 px-2 py-0.5 rounded border border-slate-700 break-all">{error.digest}</span>
            </p>
          )}
        </div>

        <div className="flex flex-col sm:flex-row items-center justify-center gap-3 pt-2">
          <button
            type="button"
            onClick={handleRetry}
            aria-label="보조금 실시간 소진율 다시 시도"
            className="w-full sm:w-auto min-h-[44px] inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold shadow-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
          >
            <span aria-hidden="true">🔄</span> 다시 시도
          </button>
          <button
            type="button"
            onClick={handleReload}
            aria-label="페이지 새로고침"
            className="w-full sm:w-auto min-h-[44px] inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 font-semibold border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
          >
            <span aria-hidden="true">🔃</span> 새로고침
          </button>
          <Link
            href="/"
            prefetch={false}
            aria-label="메인 홈으로 이동"
            className="w-full sm:w-auto min-h-[44px] inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 font-medium border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
          >
            <span aria-hidden="true">🏠</span> 홈으로 이동
          </Link>
        </div>

        <nav aria-label="주요 서비스 바로가기" className="pt-4 border-t border-slate-800/80 text-xs text-slate-300 flex flex-wrap justify-center gap-3">
          <Link
            href="/depreciation-calculator"
            prefetch={true}
            className="hover:text-amber-300 transition inline-flex items-center gap-1 px-2 py-1 min-h-[44px] rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
          >
            <span aria-hidden="true">📉</span> 감가상각 시뮬레이터
          </Link>
          <Link
            href="/reliability-analytics"
            prefetch={false}
            className="hover:text-blue-300 transition inline-flex items-center gap-1 px-2 py-1 min-h-[44px] rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
          >
            <span aria-hidden="true">📊</span> 스텔스 품질 점수
          </Link>
          <Link
            href="/recall-portal"
            prefetch={false}
            className="hover:text-rose-300 transition inline-flex items-center gap-1 px-2 py-1 min-h-[44px] rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
          >
            <span aria-hidden="true">🚨</span> 통합 리콜 현황
          </Link>
        </nav>
      </div>
    </div>
  );
}
