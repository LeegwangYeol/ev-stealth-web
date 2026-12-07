import type { Metadata } from 'next';
import Link from 'next/link';

export const metadata: Metadata = {
  title: '페이지를 찾을 수 없습니다 (404)',
  description: '요청하신 페이지가 존재하지 않거나 주소가 변경되었습니다.',
  alternates: null,
  robots: {
    index: false,
    follow: false,
  },
  openGraph: {
    title: '페이지를 찾을 수 없습니다 (404) | Global EV Hub',
    description: '요청하신 페이지가 존재하지 않거나 주소가 변경되었습니다.',
    siteName: 'Global EV Hub',
    locale: 'ko_KR',
    type: 'website',
    images: [
      {
        url: '/og-image.png',
        width: 1200,
        height: 630,
        alt: 'Global EV Hub 404 Not Found',
        type: 'image/png',
      },
    ],
  },
  twitter: {
    card: 'summary_large_image',
    title: '페이지를 찾을 수 없습니다 (404) | Global EV Hub',
    description: '요청하신 페이지가 존재하지 않거나 주소가 변경되었습니다.',
    site: '@GlobalEVHub',
    creator: '@lolollol2379',
    images: ['/og-image.png'],
  },
};

/**
 * Next.js App Router Branded 404 Not Found Page
 * Provides graceful, accessible navigation back to high-intent core utilities.
 */
export default function NotFound() {
  return (
    <div
      role="region"
      aria-labelledby="not-found-heading"
      aria-live="polite"
      className="min-h-[70vh] flex items-center justify-center px-4 py-16 outline-none focus:outline-none"
    >
      <div className="max-w-2xl w-full bg-white rounded-3xl p-8 sm:p-12 shadow-xl border border-slate-200 text-center space-y-8">
        <div className="space-y-3">
          <div
            className="inline-flex items-center justify-center w-20 h-20 rounded-2xl bg-amber-50 border border-amber-200 text-amber-800 text-4xl mx-auto shadow-inner"
            aria-hidden="true"
          >
            ⚡
          </div>
          <div className="text-6xl sm:text-7xl font-black text-slate-900 tracking-tight font-mono">
            404
          </div>
          <h1 id="not-found-heading" className="text-2xl sm:text-3xl font-extrabold text-slate-900">
            요청하신 페이지를 찾을 수 없습니다
          </h1>
          <p className="text-slate-700 text-sm sm:text-base max-w-md mx-auto leading-relaxed">
            방문하시려는 페이지의 주소가 잘못되었거나 삭제되어 표시할 수 없습니다. 메인 페이지로 돌아가시거나 아래 바로가기 메뉴를 통해 핵심 전기차 분석 도구를 이용해 보세요.
          </p>
        </div>

        {/* Primary Recovery Button */}
        <div className="flex flex-col sm:flex-row items-center justify-center gap-3">
          <Link
            href="/"
            prefetch={false}
            aria-label="메인 홈으로 이동 (대시보드)"
            className="w-full sm:w-auto min-h-[44px] inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-bold shadow-md transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
          >
            <span aria-hidden="true">🏠</span> 메인 홈으로 이동
          </Link>
        </div>

        {/* Quick Navigation Cards */}
        <nav aria-label="핵심 서비스 바로가기" className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4 text-left">
          <Link
            href="/subsidy-tracker"
            prefetch={true}
            aria-label="보조금 실시간 소진율 추적기: 전국 17개 지자체 실시간 쿼터 및 소진 마감 긴급 경보"
            className="group min-h-[44px] p-5 rounded-2xl border border-slate-500 bg-slate-50 hover:bg-amber-50/60 hover:border-amber-300 transition shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-700 focus-visible:ring-offset-2"
          >
            <div className="flex items-center gap-2 font-bold text-slate-900 group-hover:text-amber-800 text-base">
              <span className="text-xl" aria-hidden="true">⚡</span>
              <span>보조금 실시간 소진율</span>
            </div>
            <p className="text-xs text-slate-700 mt-1 leading-relaxed">
              전국 17개 지자체 실시간 쿼터 및 소진 마감 긴급 경보
            </p>
          </Link>

          <Link
            href="/reliability-analytics"
            prefetch={false}
            aria-label="스텔스 품질 점수 (DSI): 9대 제조사 22개 차종 연식별 결함 심각도 및 피해야 할 연식"
            className="group min-h-[44px] p-5 rounded-2xl border border-slate-500 bg-slate-50 hover:bg-blue-50/60 hover:border-blue-300 transition shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
          >
            <div className="flex items-center gap-2 font-bold text-slate-900 group-hover:text-blue-800 text-base">
              <span className="text-xl" aria-hidden="true">📊</span>
              <span>스텔스 품질 점수 (DSI)</span>
            </div>
            <p className="text-xs text-slate-700 mt-1 leading-relaxed">
              9대 제조사 22개 차종 연식별 결함 심각도 및 피해야 할 연식
            </p>
          </Link>

          <Link
            href="/depreciation-calculator"
            prefetch={true}
            aria-label="감가상각 시뮬레이터: 실구매가·배터리 건강도(SoH) 기반 5년 TCO 및 잔존가치 시뮬레이션"
            className="group min-h-[44px] p-5 rounded-2xl border border-slate-500 bg-slate-50 hover:bg-emerald-50/60 hover:border-emerald-300 transition shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-700 focus-visible:ring-offset-2"
          >
            <div className="flex items-center gap-2 font-bold text-slate-900 group-hover:text-emerald-800 text-base">
              <span className="text-xl" aria-hidden="true">📉</span>
              <span>감가상각 시뮬레이터</span>
            </div>
            <p className="text-xs text-slate-700 mt-1 leading-relaxed">
              실구매가·배터리 건강도(SoH) 기반 5년 TCO 및 잔존가치 시뮬레이션
            </p>
          </Link>

          <Link
            href="/recall-portal"
            prefetch={false}
            aria-label="통합 리콜 현황: 차대번호(VIN) 조회 및 국토부·제조사 공식 리콜 & 화재 포털"
            className="group min-h-[44px] p-5 rounded-2xl border border-slate-500 bg-slate-50 hover:bg-rose-50/60 hover:border-rose-300 transition shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2"
          >
            <div className="flex items-center gap-2 font-bold text-slate-900 group-hover:text-rose-800 text-base">
              <span className="text-xl" aria-hidden="true">🚨</span>
              <span>통합 리콜 현황</span>
            </div>
            <p className="text-xs text-slate-700 mt-1 leading-relaxed">
              차대번호(VIN) 조회 및 국토부·제조사 배터리 화재·ICCU 리콜 현황
            </p>
          </Link>

          <Link
            href="/pdi-checklist"
            prefetch={false}
            aria-label="신차 검수 PDI 체크리스트: 인수증 서명 전 하부 배터리·단차·도장·ICCU 필수 점검 항목"
            className="group min-h-[44px] p-5 rounded-2xl border border-slate-500 bg-slate-50 hover:bg-cyan-50/60 hover:border-cyan-300 transition shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-700 focus-visible:ring-offset-2"
          >
            <div className="flex items-center gap-2 font-bold text-slate-900 group-hover:text-cyan-800 text-base">
              <span className="text-xl" aria-hidden="true">✅</span>
              <span>신차 검수 PDI 체크리스트</span>
            </div>
            <p className="text-xs text-slate-700 mt-1 leading-relaxed">
              인수증 서명 전 하부 배터리·단차·도장·ICCU 필수 점검 항목
            </p>
          </Link>

          <Link
            href="/"
            prefetch={false}
            aria-label="홈으로 이동: Global EV Hub 메인 대시보드 및 실시간 커뮤니티 결함 리포트"
            className="group min-h-[44px] p-5 rounded-2xl border border-slate-500 bg-slate-50 hover:bg-indigo-50/60 hover:border-indigo-300 transition shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 focus-visible:ring-offset-2"
          >
            <div className="flex items-center gap-2 font-bold text-slate-900 group-hover:text-indigo-800 text-base">
              <span className="text-xl" aria-hidden="true">🏠</span>
              <span>홈으로 이동</span>
            </div>
            <p className="text-xs text-slate-700 mt-1 leading-relaxed">
              Global EV Hub 메인 대시보드 및 실시간 커뮤니티 결함 리포트
            </p>
          </Link>
        </nav>
      </div>
    </div>
  );
}
