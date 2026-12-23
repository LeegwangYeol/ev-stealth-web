'use client';

import { useEffect, useRef, startTransition } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';

interface ErrorProps {
  error: Error & { digest?: string };
  reset: () => void;
}

export default function GlobalBrandsGuideError({ error, reset }: ErrorProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const router = useRouter();

  useEffect(() => {
    console.error('Unhandled Global Brands Guide route error:', error);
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
      aria-labelledby="global-brands-error-heading"
      aria-describedby="global-brands-error-description"
      className="min-h-[60vh] flex items-center justify-center px-2 sm:px-4 py-12 outline-none focus:outline-none"
    >
      <div className="max-w-xl w-full bg-white border border-slate-200 rounded-3xl p-5 sm:p-10 shadow-xl text-center space-y-6">
        <div
          className="w-16 h-16 mx-auto rounded-2xl bg-indigo-50 border border-indigo-200 text-indigo-600 flex items-center justify-center text-3xl shadow-inner"
          aria-hidden="true"
        >
          🌍
        </div>

        <div className="space-y-3">
          <h1
            id="global-brands-error-heading"
            className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight"
          >
            글로벌 브랜드 가이드를 불러올 수 없습니다
          </h1>
          <p
            id="global-brands-error-description"
            className="text-sm sm:text-base text-slate-700 leading-relaxed max-w-md mx-auto"
          >
            벤츠, 폭스바겐, 폴스타 등 글로벌 전기차 결함 분석 정보를 불러오는 중 오류가 발생했습니다.
            아래 &apos;다시 시도&apos; 버튼을 눌러 다시 로드해 주세요.
          </p>
          {typeof error?.digest === 'string' && error.digest.trim().length > 0 && (
            <p className="text-xs text-slate-700 font-mono pt-1">
              오류 참조 코드: <span className="bg-slate-100 text-slate-700 px-2 py-0.5 rounded border border-slate-200 break-all">{error.digest}</span>
            </p>
          )}
        </div>

        <div className="flex flex-col sm:flex-row items-center justify-center gap-3 pt-2">
          <button
            type="button"
            onClick={handleRetry}
            aria-label="글로벌 브랜드 가이드 다시 시도"
            className="w-full sm:w-auto min-h-[44px] inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-bold shadow-md transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
          >
            <span aria-hidden="true">🔄</span> 다시 시도
          </button>
          <button
            type="button"
            onClick={handleReload}
            aria-label="페이지 새로고침"
            className="w-full sm:w-auto min-h-[44px] inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 font-semibold border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
          >
            <span aria-hidden="true">🔃</span> 새로고침
          </button>
          <Link
            href="/"
            prefetch={false}
            aria-label="메인 홈으로 이동"
            className="w-full sm:w-auto min-h-[44px] inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 font-medium border border-slate-500 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
          >
            <span aria-hidden="true">🏠</span> 홈으로 이동
          </Link>
        </div>

        <nav aria-label="주요 서비스 바로가기" className="pt-4 border-t border-slate-100 text-xs text-slate-700 flex flex-wrap justify-center gap-3">
          <Link
            href="/reliability-analytics"
            prefetch={false}
            className="hover:text-blue-700 transition inline-flex items-center gap-1 px-3 py-1 min-h-[44px] min-w-[44px] rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
          >
            <span aria-hidden="true">📊</span> 결함 통계
          </Link>
          <Link
            href="/subsidy-tracker"
            prefetch={true}
            className="hover:text-amber-800 transition inline-flex items-center gap-1 px-3 py-1 min-h-[44px] min-w-[44px] rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-700 focus-visible:ring-offset-2"
          >
            <span aria-hidden="true">⚡</span> 보조금 추적기
          </Link>
          <Link
            href="/recall-portal"
            prefetch={false}
            className="hover:text-rose-700 transition inline-flex items-center gap-1 px-3 py-1 min-h-[44px] min-w-[44px] rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2"
          >
            <span aria-hidden="true">🚨</span> 리콜 포털
          </Link>
        </nav>
      </div>
    </div>
  );
}
