import type { Metadata } from "next";
import Link from "next/link";
import JsonLd from "@/components/JsonLd";

export const dynamic = 'force-static';

const rawSiteUrl =
  (process.env.NEXT_PUBLIC_SITE_URL || "").trim().replace(/\/+$/, "") ||
  "https://ev-stealth-web.vercel.app";
const normalizedSiteUrl =
  /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(rawSiteUrl) || rawSiteUrl.startsWith("//")
    ? rawSiteUrl
    : `https://${rawSiteUrl}`;

function resolveSiteUrl(url: string): string {
  try {
    const parsed = new URL(url);
    if (
      (parsed.protocol === "http:" || parsed.protocol === "https:") &&
      !parsed.username &&
      !parsed.password
    ) {
      return parsed.origin;
    }
  } catch {
    // fallback below
  }
  return "https://ev-stealth-web.vercel.app";
}

const SITE_URL = resolveSiteUrl(normalizedSiteUrl);

const homeJsonLd = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "WebPage",
      "@id": `${SITE_URL}/#webpage`,
      "name": "글로벌 EV 중고차 연식별 피하기 가이드",
      "description":
        "특정 모델과 연식별(Model Year) 고질병, 배터리 결함, 실시간 전국 보조금 소진율 및 감가방어율을 완벽 분석하는 글로벌 전기차 데이터 허브.",
      "url": SITE_URL,
      "inLanguage": "ko-KR",
      "isPartOf": {
        "@type": "WebSite",
        "@id": `${SITE_URL}/#website`,
        "name": "Global EV Hub",
        "url": SITE_URL,
      },
      "publisher": {
        "@id": `${SITE_URL}/#organization`,
      },
      "about": [
        {
          "@type": "Thing",
          "name": "전국 지자체별 전기차 실시간 보조금 소진율 추적기",
          "url": `${SITE_URL}/subsidy-tracker`,
        },
        {
          "@type": "Thing",
          "name": "전기차 감가방어율 & 배터리 수명 계산기",
          "url": `${SITE_URL}/depreciation-calculator`,
        },
        {
          "@type": "Thing",
          "name": "전기차 결함 통계 및 DSI 내구성 분석 대시보드",
          "url": `${SITE_URL}/reliability-analytics`,
        },
        {
          "@type": "Thing",
          "name": "공식 전기차 리콜 & 배터리 화재 안전 포털",
          "url": `${SITE_URL}/recall-portal`,
        },
      ],
    },
    {
      "@type": "ItemList",
      "@id": `${SITE_URL}/#features-list`,
      "name": "Global EV Hub 핵심 분석 및 인터랙티브 인텔리전스 도구",
      "description": "실시간 보조금 소진율 추적기, 감가방어율 계산기, 결함 DSI 통계, 리콜 포털 및 제조사별 연식 가이드",
      "itemListElement": [
        {
          "@type": "ListItem",
          "position": 1,
          "name": "전국 지자체별 전기차 실시간 보조금 소진율 추적기",
          "url": `${SITE_URL}/subsidy-tracker`,
        },
        {
          "@type": "ListItem",
          "position": 2,
          "name": "전기차 감가방어율 & 배터리 수명 계산기",
          "url": `${SITE_URL}/depreciation-calculator`,
        },
        {
          "@type": "ListItem",
          "position": 3,
          "name": "전기차 모델·연식별 결함 통계 및 스텔스 품질 점수(DSI)",
          "url": `${SITE_URL}/reliability-analytics`,
        },
        {
          "@type": "ListItem",
          "position": 4,
          "name": "공식 전기차 리콜 & 배터리 화재 안전 포털 (통합 리콜 현황)",
          "url": `${SITE_URL}/recall-portal`,
        },
        {
          "@type": "ListItem",
          "position": 5,
          "name": "2026년식 KDM EV 초기 품질 리포트",
          "url": `${SITE_URL}/2026-latest`,
        },
        {
          "@type": "ListItem",
          "position": 6,
          "name": "전기차 신차 인수(PDI) 체크리스트",
          "url": `${SITE_URL}/pdi-checklist`,
        },
        {
          "@type": "ListItem",
          "position": 7,
          "name": "현대/기아 전기차 연식별 결함 및 구매 가이드",
          "url": `${SITE_URL}/hyundai-kia`,
        },
        {
          "@type": "ListItem",
          "position": 8,
          "name": "테슬라 연식별 결함 및 구매 가이드",
          "url": `${SITE_URL}/tesla`,
        },
        {
          "@type": "ListItem",
          "position": 9,
          "name": "BYD 전기차 연식별 결함 및 구매 가이드",
          "url": `${SITE_URL}/byd`,
        },
        {
          "@type": "ListItem",
          "position": 10,
          "name": "글로벌 EV 브랜드 연식별 결함 및 구매 가이드",
          "url": `${SITE_URL}/global-brands`,
        },
      ],
    },
    {
      "@type": "FAQPage",
      "@id": `${SITE_URL}/#faq`,
      "mainEntity": [
        {
          "@type": "Question",
          "name": "중고 전기차 구매 시 가장 주의해야 할 연식별 고질병은 무엇인가요?",
          "acceptedAnswer": {
            "@type": "Answer",
            "text": "현대/기아 초기형(2021~2022년식) E-GMP의 통합충전제어장치(ICCU) 전원 상실 결함, 테슬라 모델3/Y 2017~2020년식 PTC 히터 고장 및 옥토밸브 파손, BYD 돌핀 2021~2023년식 에어컨 알루미늄 백색가루 분출, 메르세데스-벤츠 EQE 초기형 파라시스 배터리 화재 리스크가 대표적입니다.",
          },
        },
        {
          "@type": "Question",
          "name": "전국 지자체별 전기차 보조금 소진율은 어떻게 확인하나요?",
          "acceptedAnswer": {
            "@type": "Answer",
            "text": "환경부 무공해차 통합누리집 및 17개 광역시도 73개 지자체 공고를 연계한 본 포털의 실시간 보조금 추적기에서 지역별 접수/출고 대수와 잔여 쿼터, 5단계 긴급 소진 경보(원활·주의·경고·위험·마감), 출고가 상한제 기준 실구매가를 즉시 확인할 수 있습니다.",
          },
        },
        {
          "@type": "Question",
          "name": "전기차 배터리 잔여수명(SoH)과 중고차 잔존가치는 어떤 관계가 있나요?",
          "acceptedAnswer": {
            "@type": "Answer",
            "text": "고전압 배터리 팩 교체비는 1,500만~7,500만 원에 달하므로, 배터리 수명(SoH) 85% 이상 유지 차량은 감가 방어율이 탁월합니다. 본 포털의 감가상각 시뮬레이터(감가·배터리 계산기)에서 주행거리, 급속충전 비율에 따른 5개년 잔존가치와 대기환경보전법 제58조 보조금 환수액을 정밀 시뮬레이션할 수 있습니다.",
          },
        },
      ],
    },
    {
      "@type": "BreadcrumbList",
      "@id": `${SITE_URL}/#breadcrumb`,
      "itemListElement": [
        {
          "@type": "ListItem",
          "position": 1,
          "name": "홈",
          "item": SITE_URL,
        },
      ],
    },
  ],
};

export const metadata: Metadata = {
  title: "글로벌 EV 중고차 연식별 피하기 가이드",
  description:
    "특정 모델과 연식별(Model Year) 고질병, 배터리 결함, 실시간 전국 보조금 소진율 및 감가방어율을 완벽 분석하는 글로벌 전기차 데이터 허브.",
  keywords: [
    "전기차 연식별 가이드",
    "전기차 결함 리포트",
    "전기차 보조금 소진율",
    "전기차 감가율",
    "아이오닉5 결함",
    "EV6 ICCU",
    "테슬라 모델3 고질병",
    "Global EV Hub",
  ],
  alternates: {
    canonical: "/",
    languages: {
      "ko-KR": "/",
      "x-default": "/",
    },
  },
  openGraph: {
    title: "글로벌 EV 중고차 연식별 피하기 가이드 | Global EV Hub",
    description:
      "특정 모델과 연식별(Model Year) 고질병, 배터리 결함, 실시간 전국 보조금 소진율 및 감가방어율을 완벽 분석하는 글로벌 전기차 데이터 허브.",
    url: "/",
    type: "website",
    locale: "ko_KR",
    siteName: "Global EV Hub",
    images: [
      {
        url: "/og-image.png",
        width: 1200,
        height: 630,
        alt: "글로벌 EV 중고차 연식별 피하기 가이드",
        type: "image/png",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "글로벌 EV 중고차 연식별 피하기 가이드 | Global EV Hub",
    description:
      "특정 모델과 연식별(Model Year) 고질병, 배터리 결함, 실시간 전국 보조금 소진율 및 감가방어율을 완벽 분석하는 글로벌 전기차 데이터 허브.",
    site: "@GlobalEVHub",
    creator: "@lolollol2379",
    images: ["/og-image.png"],
  },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: true,
      follow: true,
      "max-video-preview": -1,
      "max-image-preview": "large",
      "max-snippet": -1,
    },
  },
};

export default function Home() {
  return (
    <div className="flex flex-col items-center justify-center space-y-8 sm:space-y-12 py-8 sm:py-14 md:py-20">
      <JsonLd data={homeJsonLd} />
      <section aria-labelledby="home-hero-heading" className="text-center space-y-4">
        <h1 id="home-hero-heading" className="text-3xl sm:text-4xl md:text-5xl font-extrabold tracking-tight text-slate-900 break-keep">
          글로벌 EV 중고차 연식별 피하기 가이드
        </h1>
        <p className="text-xl text-slate-700 max-w-2xl mx-auto">
          &quot;테슬라 사지 마라&quot;가 아니라 <strong>&quot;테슬라 모델3 2017~2020년식은 피해라&quot;</strong>가 맞습니다. 특정 모델과 연식별(Model Year) 고질병을 정확하게 파헤칩니다.
        </p>
      </section>

      <section aria-label="서비스 주요 진입점 바로가기 그리드" className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8 w-full max-w-6xl">
        <Link href="/subsidy-tracker"
          prefetch={true}
          aria-labelledby="card-subsidy-title"
          aria-describedby="card-subsidy-badge card-subsidy-desc"
          className="group block min-w-0 p-6 bg-gradient-to-br from-amber-950 via-slate-900 to-yellow-950 text-white border border-amber-700/50 rounded-2xl shadow-lg hover:shadow-2xl hover:border-amber-400 transition-all duration-300 md:col-span-2 lg:col-span-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-50">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-3">
            <div className="flex flex-wrap items-center gap-2">
              <span id="card-subsidy-badge" className="px-3 py-1 bg-amber-500/30 text-amber-300 border border-amber-400/40 rounded-full text-xs font-bold uppercase tracking-wider flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-amber-400 animate-ping motion-reduce:animate-none inline-block" aria-hidden="true" />
                스케줄러 실시간 연동
              </span>
              <span className="text-xs text-amber-200 font-medium">전국 17개 광역시도 · 73개 지자체 보조금 실시간 소진율</span>
            </div>
            <span className="text-xs text-amber-300 font-semibold">5,500만/8,500만 원 상한제 실구매가 자동 계산</span>
          </div>
          <h2 id="card-subsidy-title" className="text-2xl sm:text-3xl font-extrabold mb-2 text-white group-hover:text-amber-300 transition">
            <span aria-hidden="true">⚡ </span>전국 지자체별 전기차 실시간 보조금 소진율 추적기 <span aria-hidden="true">&rarr;</span>
          </h2>
          <p id="card-subsidy-desc" className="text-slate-300 leading-relaxed text-sm sm:text-base">
            환경부 무공해차 통합누리집(ev.or.kr) 실시간 공고 쿼터와 연동하여, 내 거주지의 <strong>전기승용·화물 보조금 잔여량과 5단계 소진 경보</strong>(원활·주의·경고·위험·마감)를 실시간 추적합니다. 선택한 차종의 <strong>국비+지방비 매칭 지원금과 최종 실구매 체감가</strong>를 원클릭으로 계산하세요.
          </p>
          <div className="mt-4 pt-3 border-t border-amber-900/60 flex flex-wrap gap-2 text-xs text-amber-200/90">
            <span className="px-2.5 py-1 rounded-md bg-amber-900/40 border border-amber-700/30">✓ 17개 시도 실시간 쿼터 소진율</span>
            <span className="px-2.5 py-1 rounded-md bg-amber-900/40 border border-amber-700/30">✓ 5단계 긴급 소진 경보 배지</span>
            <span className="px-2.5 py-1 rounded-md bg-amber-900/40 border border-amber-700/30">✓ 5,500만/8,500만 원 상한제 실구매가 계산</span>
            <span className="px-2.5 py-1 rounded-md bg-amber-900/40 border border-amber-700/30">✓ 지자체별 거주 요건 알림</span>
          </div>
        </Link>

        <Link href="/depreciation-calculator"
          prefetch={true}
          aria-labelledby="card-depreciation-title"
          aria-describedby="card-depreciation-badge card-depreciation-desc"
          className="group block min-w-0 p-6 bg-gradient-to-br from-emerald-950 via-slate-900 to-teal-950 text-white border border-emerald-700/50 rounded-2xl shadow-lg hover:shadow-2xl hover:border-emerald-400 transition-all duration-300 md:col-span-2 lg:col-span-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-50">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-3">
            <div className="flex flex-wrap items-center gap-2">
              <span id="card-depreciation-badge" className="px-3 py-1 bg-emerald-500/30 text-emerald-300 border border-emerald-400/40 rounded-full text-xs font-bold uppercase tracking-wider">
                신규 확장
              </span>
              <span className="text-xs text-emerald-200 font-medium">15개 주요 모델 잔존가치 빅데이터 · 배터리 수명 시뮬레이션</span>
            </div>
            <span className="text-xs text-emerald-300 font-semibold">대기환경보전법 제58조 보조금 환수율 완벽 반영</span>
          </div>
          <h2 id="card-depreciation-title" className="text-2xl sm:text-3xl font-extrabold mb-2 text-white group-hover:text-emerald-300 transition">
            <span aria-hidden="true">📉 </span>전기차 감가방어율 &amp; 감가상각 시뮬레이터 (배터리 수명 계산기) <span aria-hidden="true">&rarr;</span>
          </h2>
          <p id="card-depreciation-desc" className="text-slate-300 leading-relaxed text-sm sm:text-base">
            내 차의 1~5년 차 잔존가치와 <strong>감가 방어율 비교</strong>, 주행거리·급속충전 비율에 따른 <strong>배터리 열화 시뮬레이션</strong>(SoH 잔여수명 및 배터리 교체비용), 2년 의무운행 기간 내 매도 시 <strong>보조금 환수액 계산</strong>, 5년 유지비 총소유비용(<strong>TCO 절감 분석</strong>)까지 원클릭으로 정밀 시뮬레이션하세요.
          </p>
          <div className="mt-4 pt-3 border-t border-emerald-900/60 flex flex-wrap gap-2 text-xs text-emerald-200/90">
            <span className="px-2.5 py-1 rounded-md bg-emerald-900/40 border border-emerald-700/30">✓ 감가 방어율 비교</span>
            <span className="px-2.5 py-1 rounded-md bg-emerald-900/40 border border-emerald-700/30">✓ 배터리 열화 시뮬레이션</span>
            <span className="px-2.5 py-1 rounded-md bg-emerald-900/40 border border-emerald-700/30">✓ 보조금 환수액 계산</span>
            <span className="px-2.5 py-1 rounded-md bg-emerald-900/40 border border-emerald-700/30">✓ TCO 절감 분석</span>
          </div>
        </Link>

        <Link href="/reliability-analytics"
          prefetch={false}
          aria-labelledby="card-reliability-title"
          aria-describedby="card-reliability-badge card-reliability-desc"
          className="group block min-w-0 p-6 bg-gradient-to-br from-indigo-950 via-slate-900 to-blue-950 text-white border border-indigo-700/50 rounded-2xl shadow-lg hover:shadow-2xl hover:border-indigo-400 transition-all duration-300 md:col-span-2 lg:col-span-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-50">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-3">
            <div className="flex flex-wrap items-center gap-2">
              <span id="card-reliability-badge" className="px-3 py-1 bg-indigo-500/30 text-indigo-200 border border-indigo-400/40 rounded-full text-xs font-bold uppercase tracking-wider">
                핵심 신규 포털
              </span>
              <span className="text-xs text-indigo-200 font-medium">9개 브랜드 · 22개 모델 · 89개 연식 전수 평가</span>
            </div>
            <span className="text-xs text-indigo-200 font-semibold">1,280건 커뮤니티 빅데이터 기반</span>
          </div>
          <h2 id="card-reliability-title" className="text-2xl sm:text-3xl font-extrabold mb-2 text-white group-hover:text-blue-300 transition">
            <span aria-hidden="true">📊 </span>전기차 결함 통계 &amp; 스텔스 품질 점수(DSI 내구성 대시보드) <span aria-hidden="true">&rarr;</span>
          </h2>
          <p id="card-reliability-desc" className="text-slate-300 leading-relaxed text-sm sm:text-base">
            아이오닉, EV6, 모델3/Y, BYD, 벤츠 EQE 등 89개 연식별 결함 심각도 지수(DSI), 고질병 랭킹, 연식 리스크 히트맵 및 보증 만료 후 폭탄 수리비 매트릭스를 인터랙티브 차트로 확인하세요.
          </p>
        </Link>

        <Link href="/recall-portal"
          prefetch={false}
          aria-labelledby="card-recall-title"
          aria-describedby="card-recall-badge card-recall-desc"
          className="group block min-w-0 p-6 bg-gradient-to-br from-rose-950 via-slate-900 to-amber-950 text-white border border-rose-700/50 rounded-2xl shadow-lg hover:shadow-2xl hover:border-rose-400 transition-all duration-300 md:col-span-2 lg:col-span-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-50">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-3">
            <div className="flex flex-wrap items-center gap-2">
              <span id="card-recall-badge" className="px-3 py-1 bg-rose-500/30 text-rose-300 border border-rose-400/40 rounded-full text-xs font-bold uppercase tracking-wider">
                국토부·NHTSA 공인 연동
              </span>
              <span className="text-xs text-rose-200 font-medium">배터리 제조사 전면 공개 · 17자리 VIN 1초 조회</span>
            </div>
            <span className="text-xs text-rose-300 font-semibold">지하주차장 화재 권고안 &amp; 원클릭 예시</span>
          </div>
          <h2 id="card-recall-title" className="text-2xl sm:text-3xl font-extrabold mb-2 text-white group-hover:text-rose-300 transition">
            <span aria-hidden="true">🚨 </span>공식 전기차 리콜 &amp; 배터리 화재 안전 포털 (통합 리콜 현황) <span aria-hidden="true">&rarr;</span>
          </h2>
          <p id="card-recall-desc" className="text-slate-300 leading-relaxed text-sm sm:text-base">
            내 차의 배터리 제조사(LG에너지솔루션·SK온·삼성SDI·CATL·파라시스) 실명 공개, 국토교통부·NHTSA 공식 리콜 이력 및 지하주차장 화재 안전 권고안을 17자리 차대번호(VIN) 조회 또는 원클릭 예시로 즉시 확인하세요.
          </p>
        </Link>

        <Link href="/2026-latest"
          prefetch={false}
          aria-labelledby="card-2026-title"
          aria-describedby="card-2026-desc"
          className="group block min-w-0 p-6 bg-blue-50 border border-blue-600 hover:border-blue-700 rounded-2xl shadow-sm hover:shadow-xl transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-50">
          <h2 id="card-2026-title" className="text-2xl font-bold mb-3 text-blue-700 group-hover:text-blue-800">
            <span aria-hidden="true">🔥 </span>2026년식 국내 신차 최신 결함 분석 <span aria-hidden="true">&rarr;</span>
          </h2>
          <p id="card-2026-desc" className="text-slate-700 leading-relaxed">
            방금 출고된 EV3, 26년식 모델Y, 아이오닉9, BYD 시라이언7의 한국 차주 리얼 후기와 초기 결함 총정리! (출처 포함)
          </p>
        </Link>

        <Link href="/pdi-checklist"
          prefetch={false}
          aria-labelledby="card-pdi-title"
          aria-describedby="card-pdi-desc"
          className="group block min-w-0 p-6 bg-green-50 border border-green-700 hover:border-green-800 rounded-2xl shadow-sm hover:shadow-xl transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-50">
          <h2 id="card-pdi-title" className="text-2xl font-bold mb-3 text-green-800 group-hover:text-green-900">
            <span aria-hidden="true">✅ </span>신차 인수(PDI) 체크리스트 <span aria-hidden="true">&rarr;</span>
          </h2>
          <p id="card-pdi-desc" className="text-slate-700 leading-relaxed">
            호갱 방지! 탁송된 전기차 서명 전 스마트폰으로 열어보고 하나씩 체크하세요. 하부 배터리팩 찍힘 등 필수 확인 항목.
          </p>
        </Link>

        <Link href="/hyundai-kia"
          prefetch={false}
          aria-labelledby="card-hyundai-kia-title"
          aria-describedby="card-hyundai-kia-desc"
          className="group block min-w-0 p-6 bg-white border border-slate-500 hover:border-blue-600 rounded-2xl shadow-sm hover:shadow-xl transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-50">
          <h2 id="card-hyundai-kia-title" className="text-2xl font-bold mb-3 text-slate-900 group-hover:text-blue-700">
            현대/기아 연식별 <span aria-hidden="true">&rarr;</span>
          </h2>
          <p id="card-hyundai-kia-desc" className="text-slate-700 leading-relaxed">
            아이오닉5, EV6, GV60의 초기형(21~22년식) ICCU 결함 피하는 법 및 구매 추천 연식.
          </p>
        </Link>

        <Link href="/tesla"
          prefetch={false}
          aria-labelledby="card-tesla-title"
          aria-describedby="card-tesla-desc"
          className="group block min-w-0 p-6 bg-white border border-slate-500 hover:border-blue-600 rounded-2xl shadow-sm hover:shadow-xl transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-50">
          <h2 id="card-tesla-title" className="text-2xl font-bold mb-3 text-slate-900 group-hover:text-blue-700">
            테슬라 연식별 <span aria-hidden="true">&rarr;</span>
          </h2>
          <p id="card-tesla-desc" className="text-slate-700 leading-relaxed">
            모델3/모델Y 히트펌프 사망 결함, 컨트롤 암 파손을 피하기 위한 연식 선택 가이드.
          </p>
        </Link>

        <Link href="/byd"
          prefetch={false}
          aria-labelledby="card-byd-title"
          aria-describedby="card-byd-desc"
          className="group block min-w-0 p-6 bg-white border border-slate-500 hover:border-blue-600 rounded-2xl shadow-sm hover:shadow-xl transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-50">
          <h2 id="card-byd-title" className="text-2xl font-bold mb-3 text-slate-900 group-hover:text-blue-700">
            BYD 연식별 <span aria-hidden="true">&rarr;</span>
          </h2>
          <p id="card-byd-desc" className="text-slate-700 leading-relaxed">
            돌핀 에어컨 백색 가루 결함, 시라이언 07 CTB 파손 위험 등 주력 모델 피하기 매트릭스.
          </p>
        </Link>

        <Link href="/global-brands"
          prefetch={false}
          aria-labelledby="card-global-brands-title"
          aria-describedby="card-global-brands-desc"
          className="group block min-w-0 p-6 bg-white border border-slate-500 hover:border-blue-600 rounded-2xl shadow-sm hover:shadow-xl transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-50">
          <h2 id="card-global-brands-title" className="text-2xl font-bold mb-3 text-slate-900 group-hover:text-blue-700">
            폭스바겐/벤츠/폴스타 <span aria-hidden="true">&rarr;</span>
          </h2>
          <p id="card-global-brands-desc" className="text-slate-700 leading-relaxed">
            볼트EV 화재 리콜, 폭스바겐 ID.4 주행 중 문열림, 벤츠 7,500만 원 배터리 교체비 리포트.
          </p>
        </Link>
      </section>
    </div>
  );
}
