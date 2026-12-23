import React, { memo } from 'react';
import Link from 'next/link';

export type BrandPageKey = 'hyundai-kia' | 'tesla' | 'byd' | 'global-brands' | '2026-latest';

interface BrandItem {
  key: BrandPageKey;
  label: string;
  shortLabel: string;
  href: string;
  icon: string;
  badge?: string;
}

export const BRAND_PAGES: BrandItem[] = [
  { key: 'hyundai-kia', label: '현대/기아', shortLabel: '현대·기아', href: '/hyundai-kia', icon: '🚘' },
  { key: 'tesla', label: '테슬라', shortLabel: '테슬라', href: '/tesla', icon: '🚗' },
  { key: 'byd', label: 'BYD', shortLabel: 'BYD', href: '/byd', icon: '⚡' },
  { key: 'global-brands', label: '기타 글로벌', shortLabel: '글로벌', href: '/global-brands', icon: '🌍' },
  { key: '2026-latest', label: '2026 최신 결함', shortLabel: '2026 최신', href: '/2026-latest', icon: '🔥', badge: '신차' },
];

interface BrandComparisonNavProps {
  currentBrand: BrandPageKey;
  pageTitle: string;
}

export const BrandComparisonNav = memo(function BrandComparisonNav({
  currentBrand,
  pageTitle,
}: BrandComparisonNavProps) {
  const safePageTitle =
    typeof pageTitle === 'string' && pageTitle.trim() ? pageTitle.trim() : '브랜드별 가이드';
  return (
    <div className="space-y-4 mb-6">
      {/* Top Breadcrumb & Back Nav */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs sm:text-sm">
        <nav aria-label="브레드크럼 위치 경로" className="text-xs sm:text-sm">
          <ol className="flex flex-wrap items-center gap-1.5 text-slate-600">
            <li className="inline-flex items-center gap-1.5">
              <Link
                href="/"
                prefetch={false}
                aria-label="홈 (메인 가이드 목록으로 이동)"
                className="hover:text-blue-700 transition inline-flex items-center justify-center gap-1 font-medium text-slate-700 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-white rounded py-1 px-2 min-h-[44px] min-w-[44px]"
              >
                <span aria-hidden="true">🏠</span> 홈
              </Link>
              <span aria-hidden="true" className="text-slate-500">/</span>
            </li>
            <li className="hidden sm:inline-flex items-center gap-1.5">
              <span className="text-slate-600">브랜드별 가이드</span>
              <span aria-hidden="true" className="text-slate-500">/</span>
            </li>
            <li className="inline-flex items-center">
              <span className="text-slate-900 font-semibold break-keep" aria-current="page">
                {safePageTitle}
              </span>
            </li>
          </ol>
        </nav>

        <Link
          href="/"
          prefetch={false}
          className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 hover:text-slate-900 text-xs font-semibold transition border border-slate-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-white min-h-[44px] min-w-[44px]"
          aria-label="전체 가이드 홈으로 돌아가기"
        >
          <svg
            className="w-3.5 h-3.5 shrink-0 text-slate-600"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
            aria-hidden="true"
            focusable="false"
          >
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 19l-7-7m0 0l7-7m-7 7h18" />
          </svg>
          전체 가이드 홈
        </Link>
      </div>

      {/* Brand Switcher Nav Tabs */}
      <nav
        aria-label="제조사별 결함 가이드 빠른 전환"
        className="p-0.5 bg-slate-100/90 rounded-2xl border border-slate-500 shadow-inner max-w-full"
      >
        <ul className="flex table-scroll-container gap-1.5 list-none p-1.5 m-0 w-full max-w-full overflow-x-auto" role="list">
          {BRAND_PAGES.map((brand) => {
            const isActive = brand.key === currentBrand;
            const visibleLabel = brand.badge ? `${brand.shortLabel} ${brand.badge}` : brand.shortLabel;
            const accessibleLabel =
              brand.shortLabel === brand.label
                ? `${visibleLabel} 연식별 가이드`
                : `${visibleLabel} 연식별 가이드 (${brand.label})`;
            return (
              <li key={brand.key} className="shrink-0 md:flex-1 min-w-[96px]">
                <Link
                  href={brand.href}
                  prefetch={false}
                  aria-current={isActive ? 'page' : undefined}
                  aria-label={accessibleLabel}
                  className={`w-full min-h-[44px] px-3 py-2 rounded-xl text-xs sm:text-sm font-semibold transition flex items-center justify-center gap-1.5 text-center focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-100 ${
                    isActive
                      ? 'bg-blue-600 text-white shadow-sm border border-blue-700 focus-visible:ring-slate-900'
                      : 'bg-white text-slate-700 hover:bg-slate-50 hover:text-blue-700 border border-slate-500 focus-visible:ring-blue-600'
                  }`}
                >
                  <span aria-hidden="true" className="text-base">{brand.icon}</span>
                  <span className="whitespace-nowrap">{brand.shortLabel}</span>
                  {brand.badge && (
                    <span
                      className={`text-[10px] font-extrabold px-1.5 py-0.5 rounded-full whitespace-nowrap ${
                        isActive ? 'bg-white text-blue-700 shadow-sm' : 'bg-rose-100 text-rose-800'
                      }`}
                    >
                      <span className="sr-only">특징: </span>
                      {brand.badge}
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
    </div>
  );
});

export default BrandComparisonNav;

export const OtherBrandsCrossNav = memo(function OtherBrandsCrossNav({
  currentBrand,
}: {
  currentBrand: BrandPageKey;
}) {
  const otherBrands = BRAND_PAGES.filter((b) => b.key !== currentBrand);

  return (
    <nav
      aria-labelledby="heading-other-brands"
      className="pt-8 border-t border-slate-200 space-y-4"
    >
      <div className="space-y-1">
        <h2 id="heading-other-brands" className="text-xl font-bold text-slate-900 scroll-mt-24 md:scroll-mt-36">
          다른 제조사 연식별 가이드 비교하기
        </h2>
        <p className="text-xs sm:text-sm text-slate-600">
          관심 있는 다른 제조사의 연식별 고질병과 감가·리콜 정보를 즉시 비교하세요.
        </p>
      </div>

      <ul className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 sm:gap-3 list-none p-0 m-0" role="list">
        {otherBrands.map((brand) => (
          <li key={brand.key} className="flex min-w-0">
            <Link
              href={brand.href}
              prefetch={false}
              aria-label={`${brand.label}${brand.badge ? ` ${brand.badge}` : ''} 가이드 보기 (연식별 결함)`}
              className="w-full min-w-0 group p-3 sm:p-4 rounded-xl border border-slate-500 bg-white hover:border-blue-600 hover:shadow-md transition flex flex-col justify-between gap-2 min-h-[72px] focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-white"
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="text-2xl shrink-0" aria-hidden="true">{brand.icon}</span>
                  <span className="font-bold text-xs sm:text-sm text-slate-900 group-hover:text-blue-700 transition break-keep leading-snug">
                    {brand.label}
                  </span>
                </div>
                {brand.badge && (
                  <span className="text-[10px] font-extrabold px-1.5 py-0.5 rounded-full bg-rose-100 text-rose-800 shrink-0">
                    <span className="sr-only">특징: </span>
                    {brand.badge}
                  </span>
                )}
              </div>
              <span className="text-xs text-blue-700 font-semibold group-hover:underline inline-flex items-center gap-1">
                가이드 보기{' '}
                <svg
                  className="w-3.5 h-3.5 shrink-0 transition-transform group-hover:translate-x-0.5"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                  aria-hidden="true"
                  focusable="false"
                >
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M14 5l7 7m0 0l-7 7m7-7H3" />
                </svg>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
});
