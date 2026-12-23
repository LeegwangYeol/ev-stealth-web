import type { Metadata } from 'next';
import Link from 'next/link';
import JsonLd from '@/components/JsonLd';
import BrandComparisonNav, { OtherBrandsCrossNav } from '@/components/BrandComparisonNav';
import ModelSpecWarrantyCard from '@/components/ModelSpecWarrantyCard';

export const dynamic = 'force-static';
export const revalidate = false;

const rawSiteUrl =
  (process.env.NEXT_PUBLIC_SITE_URL || '').trim().replace(/\/+$/, '') ||
  'https://ev-stealth-web.vercel.app';
const normalizedSiteUrl =
  /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(rawSiteUrl) || rawSiteUrl.startsWith('//')
    ? rawSiteUrl
    : `https://${rawSiteUrl}`;

function resolveSiteUrl(url: string): string {
  try {
    const parsed = new URL(url);
    if (
      (parsed.protocol === 'http:' || parsed.protocol === 'https:') &&
      !parsed.username &&
      !parsed.password
    ) {
      return parsed.origin;
    }
  } catch {
    // fallback below
  }
  return 'https://ev-stealth-web.vercel.app';
}

const SITE_URL = resolveSiteUrl(normalizedSiteUrl);

const latest2026JsonLd = {
  '@context': 'https://schema.org',
  '@graph': [
    {
      '@type': 'Article',
      '@id': `${SITE_URL}/2026-latest#article`,
      headline: '2026년식 KDM(국내 내수용) EV 초기 품질 리포트',
      description: '올해 출고된 2026년식 최신 전기차(아이오닉5, EV3, 아이오닉9, 모델Y, 시라이언7)의 한국 차주 실제 평가와 초기 결함 분석',
      image: [`${SITE_URL}/og-image.png`],
      url: `${SITE_URL}/2026-latest`,
      inLanguage: 'ko-KR',
      datePublished: '2026-01-01T00:00:00+09:00',
      dateModified: '2026-11-01T00:00:00+09:00',
      author: {
        '@type': 'Organization',
        name: 'Global EV Hub',
        url: SITE_URL,
      },
      publisher: {
        '@type': 'Organization',
        name: 'Global EV Hub',
        logo: {
          '@type': 'ImageObject',
          url: `${SITE_URL}/og-image.png`,
          width: 1200,
          height: 630,
        },
      },
      mainEntityOfPage: {
        '@type': 'WebPage',
        '@id': `${SITE_URL}/2026-latest`,
      },
    },
    {
      '@type': 'Vehicle',
      '@id': `${SITE_URL}/2026-latest#vehicle-ev3-2026`,
      name: '기아 EV3 2026 (Kia EV3)',
      image: `${SITE_URL}/og-image.png`,
      url: `${SITE_URL}/2026-latest#heading-ev3-2026`,
      brand: {
        '@type': 'Brand',
        name: 'Kia',
      },
      manufacturer: {
        '@type': 'Organization',
        name: '기아(주)',
      },
      model: 'EV3',
      vehicleModelDate: '2025-2026',
      vehicleTransmission: '1단 감속기 (전륜 전용 싱글 모터)',
      fuelType: 'https://schema.org/Electric',
      description: 'E-GMP 기반 400V 콤팩트 SUV EV. 81.4kWh 4세대 대용량 배터리 및 i-Pedal 3.0, ccNC 인포테인먼트 탑재.',
      additionalProperty: [
        {
          '@type': 'PropertyValue',
          name: 'Battery Chemistry',
          value: 'LG에너지솔루션 NCM 81.4 kWh (롱레인지)',
        },
        {
          '@type': 'PropertyValue',
          name: 'Powertrain Warranty',
          value: '10년 / 160,000 km',
        },
      ],
    },
    {
      '@type': 'Vehicle',
      '@id': `${SITE_URL}/2026-latest#vehicle-ioniq5-2026`,
      name: '현대 더 뉴 아이오닉 5 2026 (Hyundai The New Ioniq 5)',
      image: `${SITE_URL}/og-image.png`,
      url: `${SITE_URL}/2026-latest#heading-ioniq5-2026`,
      brand: {
        '@type': 'Brand',
        name: 'Hyundai',
      },
      manufacturer: {
        '@type': 'Organization',
        name: '현대자동차(주)',
      },
      model: 'The New Ioniq 5',
      vehicleModelDate: '2025-2026',
      vehicleTransmission: '1단 감속기 (E-GMP 800V)',
      fuelType: 'https://schema.org/Electric',
      description: '페이스리프트 800V 초고속 충전 CUV. 84.0kWh 4세대 배터리 및 개선형 2세대 ICCU 탑재로 동력상실 이슈 완전 해결.',
      additionalProperty: [
        {
          '@type': 'PropertyValue',
          name: 'Battery Chemistry',
          value: 'SK온 NCM 84.0 kWh',
        },
        {
          '@type': 'PropertyValue',
          name: 'Powertrain Warranty',
          value: '10년 / 160,000 km',
        },
      ],
    },
    {
      '@type': 'Vehicle',
      '@id': `${SITE_URL}/2026-latest#vehicle-ioniq9-2026`,
      name: '현대 아이오닉 9 (Hyundai Ioniq 9)',
      image: `${SITE_URL}/og-image.png`,
      url: `${SITE_URL}/2026-latest#heading-ioniq9-2026`,
      brand: {
        '@type': 'Brand',
        name: 'Hyundai',
      },
      manufacturer: {
        '@type': 'Organization',
        name: '현대자동차(주)',
      },
      model: 'Ioniq 9',
      vehicleModelDate: '2025-2026',
      vehicleTransmission: '1단 감속기 (싱글/듀얼 모터)',
      fuelType: 'https://schema.org/Electric',
      description: 'E-GMP 기반 플래그십 3열 대형 전기 SUV. 110.3kWh 대용량 배터리팩 및 800V 초고속 충전 지원.',
      additionalProperty: [
        {
          '@type': 'PropertyValue',
          name: 'Battery Chemistry',
          value: 'SK온 NCM 110.3 kWh',
        },
        {
          '@type': 'PropertyValue',
          name: 'Powertrain Warranty',
          value: '10년 / 160,000 km',
        },
      ],
    },
    {
      '@type': 'Vehicle',
      '@id': `${SITE_URL}/2026-latest#vehicle-modely-2026`,
      name: '테슬라 모델 Y 주니퍼 2026 (Tesla Model Y Juniper)',
      image: `${SITE_URL}/og-image.png`,
      url: `${SITE_URL}/2026-latest#heading-modely-2026`,
      brand: {
        '@type': 'Brand',
        name: 'Tesla',
      },
      manufacturer: {
        '@type': 'Organization',
        name: 'Tesla, Inc.',
      },
      model: 'Model Y Juniper',
      vehicleModelDate: '2025-2026',
      vehicleTransmission: '1단 고정 기어 (전기 모터)',
      fuelType: 'https://schema.org/Electric',
      description: '페이스리프트 중형 크로스오버 EV. 일체형 기가 프레스 다이캐스팅 섀시, HW4.0 및 전좌석 이중접합 차음 유리 적용.',
      additionalProperty: [
        {
          '@type': 'PropertyValue',
          name: 'Battery Chemistry',
          value: 'CATL LFP 60 kWh / LG에너지솔루션 NCMA 81.6 kWh',
        },
        {
          '@type': 'PropertyValue',
          name: 'Powertrain Warranty',
          value: '8년 / 160,000 km (RWD) 또는 8년 / 192,000 km (Long Range)',
        },
      ],
    },
    {
      '@type': 'Vehicle',
      '@id': `${SITE_URL}/2026-latest#vehicle-sealion7-2026`,
      name: 'BYD 시라이언 7 2026 (BYD Sealion 7)',
      image: `${SITE_URL}/og-image.png`,
      url: `${SITE_URL}/2026-latest#heading-sealion7-2026`,
      brand: {
        '@type': 'Brand',
        name: 'BYD',
      },
      manufacturer: {
        '@type': 'Organization',
        name: 'BYD Auto',
      },
      model: 'Sealion 7',
      vehicleModelDate: '2025-2026',
      vehicleTransmission: '1단 고정 기어 (12-in-1 모터)',
      fuelType: 'https://schema.org/Electric',
      description: 'e-Platform 3.0 Evo 기반 중형 전기 SUV. 80.64kWh 블레이드 LFP 및 CTB 일체형 구조 적용.',
      additionalProperty: [
        {
          '@type': 'PropertyValue',
          name: 'Battery Chemistry',
          value: 'FinDreams 블레이드 LFP 80.64 kWh',
        },
        {
          '@type': 'PropertyValue',
          name: 'Powertrain Warranty',
          value: '배터리 8년 / 160,000 km, 12-in-1 구동모터 8년 / 150,000 km',
        },
      ],
    },
    {
      '@type': 'ItemList',
      '@id': `${SITE_URL}/2026-latest#itemlist`,
      name: '2026년식 최신 KDM 전기차 초기 품질 평가 모델 리스트',
      itemListElement: [
        {
          '@type': 'ListItem',
          position: 1,
          name: '기아 EV3 (초기 클러스터 오류, i-Pedal 3.0 회생제동 이질감 및 도어핸들 결빙)',
          url: `${SITE_URL}/2026-latest#heading-ev3-2026`,
        },
        {
          '@type': 'ListItem',
          position: 2,
          name: '현대 아이오닉 5 2026 (ccNC 내비게이션 무선 업데이트 및 2세대 개선형 ICCU)',
          url: `${SITE_URL}/2026-latest#heading-ioniq5-2026`,
        },
        {
          '@type': 'ListItem',
          position: 3,
          name: '테슬라 모델 Y 2026 주니퍼 (일체형 기가 프레스 다이캐스팅 및 실내 정숙성)',
          url: `${SITE_URL}/2026-latest#heading-modely-2026`,
        },
        {
          '@type': 'ListItem',
          position: 4,
          name: 'BYD 시라이언 7 (KDM 국내 인증 배터리 사양 및 공식 서비스망 인프라)',
          url: `${SITE_URL}/2026-latest#heading-sealion7-2026`,
        },
        {
          '@type': 'ListItem',
          position: 5,
          name: '현대 아이오닉 9 (110.3kWh 대용량 배터리팩 열관리 및 3열 전장 점검)',
          url: `${SITE_URL}/2026-latest#heading-ioniq9-2026`,
        },
      ],
    },
    {
      '@type': 'FAQPage',
      '@id': `${SITE_URL}/2026-latest#faq`,
      mainEntity: [
        {
          '@type': 'Question',
          name: '2026년식 국내 신차 EV에서 차주들이 가장 많이 제보한 초기 결함은?',
          acceptedAnswer: {
            '@type': 'Answer',
            text: '차세대 인포테인먼트(ccNC) 화면 일시 먹통 및 무선 연결 끊김, 겨울철 플러시 도어 핸들 모터 결빙, 원페달 드라이빙 정차 시 미세한 울컥거림이 가장 많은 비중을 차지합니다.',
          },
        },
        {
          '@type': 'Question',
          name: '2026년식 아이오닉 5는 과거 악명 높던 ICCU 고장이 재발하지 않나요?',
          acceptedAnswer: {
            '@type': 'Answer',
            text: '2026년식은 설계가 전면 개선된 2세대 ICCU 하드웨어와 전력 제어 소프트웨어가 기본 적용되어 2021~2022년식 초기형과 같은 전원 상실 고장률이 대폭 낮아졌습니다.',
          },
        },
        {
          '@type': 'Question',
          name: '2026년 신차 출고 직후 초기 결함 발견 시 제조사 대응 절차는?',
          acceptedAnswer: {
            '@type': 'Answer',
            text: '인수증 서명 전 PDI 단계에서 발견 시 무상 조치 또는 인수 거부가 가능하며, 출고 후 1년 이내 레몬법(중대 하자 2회, 일반 하자 3회 이상 수리 불가 시 교환·환불) 대상이 될 수 있습니다.',
          },
        },
      ],
    },
    {
      '@type': 'BreadcrumbList',
      '@id': `${SITE_URL}/2026-latest#breadcrumb`,
      itemListElement: [
        {
          '@type': 'ListItem',
          position: 1,
          name: '홈',
          item: SITE_URL,
        },
        {
          '@type': 'ListItem',
          position: 2,
          name: '2026 최신 결함',
          item: `${SITE_URL}/2026-latest`,
        },
      ],
    },
  ],
};

export const metadata: Metadata = {
  title: '2026년식 KDM EV 초기 품질 리포트',
  description: '올해 출고된 2026년식 최신 전기차(아이오닉5, EV3, 아이오닉9, 모델Y, 시라이언7)의 한국 차주 실제 평가와 초기 결함을 100% 원문 출처와 함께 분석했습니다.',
  keywords: [
    '2026 전기차 결함',
    'EV3 초기결함',
    '2026 아이오닉5',
    '2026 모델Y 주니퍼',
    '시라이언7 부식',
    '아이오닉9 결함',
    'KDM 전기차 품질',
    '2026 전기차 리포트',
  ],
  alternates: {
    canonical: '/2026-latest',
    languages: {
      'ko-KR': '/2026-latest',
      'x-default': '/2026-latest',
    },
  },
  openGraph: {
    title: '2026년식 KDM EV 초기 품질 리포트 | Global EV Hub',
    description: '올해 출고된 2026년식 최신 전기차(아이오닉5, EV3, 아이오닉9, 모델Y, 시라이언7)의 한국 차주 실제 평가와 초기 결함을 100% 원문 출처와 함께 분석했습니다.',
    url: '/2026-latest',
    siteName: 'Global EV Hub',
    locale: 'ko_KR',
    type: 'article',
    authors: ['Global EV Hub'],
    section: '전기차 결함 및 구매 가이드',
    publishedTime: '2026-01-01T00:00:00+09:00',
    modifiedTime: '2026-11-01T00:00:00+09:00',
    images: [
      {
        url: '/og-image.png',
        width: 1200,
        height: 630,
        alt: '2026년식 KDM EV 초기 품질 리포트',
        type: 'image/png',
      },
    ],
  },
  twitter: {
    card: 'summary_large_image',
    title: '2026년식 KDM EV 초기 품질 리포트 | Global EV Hub',
    description: '올해 출고된 2026년식 최신 전기차(아이오닉5, EV3, 아이오닉9, 모델Y, 시라이언7)의 한국 차주 실제 평가와 초기 결함을 100% 원문 출처와 함께 분석했습니다.',
    site: '@GlobalEVHub',
    creator: '@lolollol2379',
    images: ['/og-image.png'],
  },
};

export default function Latest2026Page() {
  return (
    <article className="space-y-8 py-6 sm:py-10 max-w-4xl mx-auto">
      <JsonLd data={latest2026JsonLd} />
      <BrandComparisonNav currentBrand="2026-latest" pageTitle="2026 최신 결함 리포트" />
      
      <header className="border-b border-slate-200 pb-6">
        <h1 className="text-2xl sm:text-3xl md:text-4xl font-extrabold text-slate-900 mb-3 tracking-tight">
          2026년식 KDM(국내 내수용) EV 초기 품질 리포트
        </h1>
        <p className="text-sm sm:text-base text-slate-600 leading-relaxed">
          올해 막 출고된 2026년식 최신 전기차(아이오닉 5 페이스리프트, EV3, 아이오닉 9, 테슬라 모델Y, BYD 시라이언 7)의 한국 차주 실제 평가와 초기 결함을 100% 원문 출처(보배드림, 레딧 등)와 함께 분석했습니다.
        </p>
      </header>

      {/* 2026 최신 결함 긴급 주의보 콜아웃 (WCAG AAA > 8.5:1 대비: text-amber-900 & text-slate-700 on bg-yellow-50) */}
      <div className="bg-yellow-50 border-l-4 border-yellow-500 p-4 rounded-r-xl" role="region" aria-labelledby="heading-alert-2026">
        <h2 id="heading-alert-2026" className="text-lg sm:text-xl font-bold text-amber-900 flex items-center gap-2 scroll-mt-24 md:scroll-mt-36">
          <span aria-hidden="true">⚠️</span> 2026년식 신차 초기 결함 긴급 주의보 (CAUTION)
        </h2>
        <p className="text-sm font-medium text-slate-700 mt-2 leading-relaxed">
          올해 출시된 주요 국내 출시(KDM) 전기차에서 전자제어(MCU/ICCU) 통신 장애 및 조기 부식, 동력 상실 사례가 보고되고 있습니다. 이상 경고등 점등 시 즉시 안전지대로 대피하고 제조사 무상수리 및 리콜 조치를 받으시기 바랍니다.
        </p>
      </div>

      {/* 2026년식 신차 초기 결함 요약 표 (WCAG AA Compliance: table headers, caption, overflow container) */}
      <section aria-labelledby="heading-latest-summary" className="space-y-3">
        <h2 id="heading-latest-summary" className="text-xl sm:text-2xl font-bold text-slate-900 scroll-mt-24 md:scroll-mt-36">
          2026년식 신차 초기 결함 및 리콜 판정 요약 표
        </h2>
        <div
          tabIndex={0}
          role="region"
          aria-label="가로 스크롤 가능한 2026년식 KDM 주요 신차 초기 결함 및 리콜 판정 요약 표"
          className="overflow-x-auto table-scroll-container rounded-2xl border border-slate-500 bg-white shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
        >
          <div className="sm:hidden sticky left-0 flex items-center justify-between px-3 py-1.5 text-[11px] font-medium text-slate-600 bg-slate-50 border-b border-slate-200 select-none" aria-hidden="true">
            <span>← 좌우로 밀어서 2026 신차 비교</span>
            <span className="text-[10px] text-blue-700 font-semibold">가로 스크롤 ↔</span>
          </div>
          <table className="w-full min-w-[640px] text-left border-collapse text-xs sm:text-sm">
            <caption className="sr-only">2026년식 기아 EV3, 아이오닉 5 PE, 테슬라 모델 Y 주니퍼, BYD 시라이언 7, 현대 아이오닉 9 초기 결함 및 심각도 비교 표</caption>
            <thead className="bg-slate-900 text-slate-100 uppercase text-[11px] sm:text-xs tracking-wider">
              <tr>
                <th scope="col" className="py-3 px-4 font-semibold text-slate-100">차종/모델</th>
                <th scope="col" className="py-3 px-4 font-semibold text-slate-100">초기 판정</th>
                <th scope="col" className="py-3 px-4 font-semibold text-slate-100">보고된 결함 증상</th>
                <th scope="col" className="py-3 px-4 font-semibold text-slate-100">조치 및 권고 사항</th>
                <th scope="col" className="py-3 px-4 font-semibold text-slate-100 text-center">검증 출처</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              <tr className="hover:bg-slate-50/80 transition-colors">
                <th scope="row" className="py-3 px-4 font-bold text-slate-900 whitespace-nowrap">
                  1. 기아 EV3
                </th>
                <td className="py-3 px-4">
                  <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold bg-red-100 text-red-900">
                    AVOID (위험)
                  </span>
                </td>
                <td className="py-3 px-4 text-slate-700">
                  주행 중 MCU 통신 오류로 동력 차단 및 시동 꺼짐
                </td>
                <td className="py-3 px-4 text-slate-700">
                  한국교통안전공단 공식 무상수리 및 리콜 조치 필수
                </td>
                <td className="py-3 px-4 text-center whitespace-nowrap">
                  <a
                    href="https://m.bobaedream.co.kr/board/bbs_view/national/2328953/2/1"
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label="기아 EV3 결함 요약 표 출처 보배드림 (새 창에서 열림)"
                    className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                  >
                    <span>보배드림</span>
                    <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                    </svg>
                    <span className="sr-only"> (새 창에서 열림)</span>
                  </a>
                </td>
              </tr>
              <tr className="hover:bg-slate-50/80 transition-colors">
                <th scope="row" className="py-3 px-4 font-bold text-slate-900 whitespace-nowrap">
                  2. 더 뉴 아이오닉 5 PE
                </th>
                <td className="py-3 px-4">
                  <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold bg-amber-100 text-amber-900">
                    CAUTION (주의)
                  </span>
                </td>
                <td className="py-3 px-4 text-slate-700">
                  페이스리프트 후에도 여전한 ICCU 고장 및 출력 제한(거북이 모드)
                </td>
                <td className="py-3 px-4 text-slate-700">
                  ccNC 인포테인먼트 최신 펌웨어 업데이트 및 ICCU 검사
                </td>
                <td className="py-3 px-4 text-center whitespace-nowrap">
                  <a
                    href="https://www.reddit.com/r/Ioniq5/comments/1ibf63c/800_miles_in_my_2025_ioniq_5_officially_has_a/"
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label="더 뉴 아이오닉 5 페이스리프트 ICCU 고장 레딧 인증 (새 창에서 열림)"
                    className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                  >
                    <span>레딧 인증</span>
                    <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                    </svg>
                    <span className="sr-only"> (새 창에서 열림)</span>
                  </a>
                </td>
              </tr>
              <tr className="hover:bg-slate-50/80 transition-colors">
                <th scope="row" className="py-3 px-4 font-bold text-slate-900 whitespace-nowrap">
                  3. 테슬라 모델 Y 주니퍼
                </th>
                <td className="py-3 px-4">
                  <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold bg-amber-100 text-amber-900">
                    CAUTION (주의)
                  </span>
                </td>
                <td className="py-3 px-4 text-slate-700">
                  혹한기 플러시 도어 핸들 동결 및 컨트롤 암 부싱 찌걱거림
                </td>
                <td className="py-3 px-4 text-slate-700">
                  동절기 12V 배터리 보충 및 컨트롤 암 볼조인트 방청 점검
                </td>
                <td className="py-3 px-4 text-center whitespace-nowrap">
                  <a
                    href="https://www.bobaedream.co.kr/view?code=cnews&No=872"
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label="테슬라 모델 Y 주니퍼 요약 표 출처 보배드림 (새 창에서 열림)"
                    className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                  >
                    <span>보배드림</span>
                    <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                    </svg>
                    <span className="sr-only"> (새 창에서 열림)</span>
                  </a>
                </td>
              </tr>
              <tr className="hover:bg-slate-50/80 transition-colors">
                <th scope="row" className="py-3 px-4 font-bold text-slate-900 whitespace-nowrap">
                  4. BYD 시라이언 7
                </th>
                <td className="py-3 px-4">
                  <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold bg-amber-100 text-amber-900">
                    CAUTION (주의)
                  </span>
                </td>
                <td className="py-3 px-4 text-slate-700">
                  하체 서브프레임 조기 부식 및 공공 급속 충전기 타임아웃
                </td>
                <td className="py-3 px-4 text-slate-700">
                  출고 직후 하부 언더코팅 시공 및 DiLink 내비 펌웨어 확인
                </td>
                <td className="py-3 px-4 text-center whitespace-nowrap">
                  <a
                    href="https://www.bobaedream.co.kr/view?code=best&No=888548"
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label="BYD 시라이언 7 요약 표 출처 보배드림 (새 창에서 열림)"
                    className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                  >
                    <span>보배드림</span>
                    <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                    </svg>
                    <span className="sr-only"> (새 창에서 열림)</span>
                  </a>
                </td>
              </tr>
              <tr className="hover:bg-slate-50/80 transition-colors">
                <th scope="row" className="py-3 px-4 font-bold text-slate-900 whitespace-nowrap">
                  5. 현대 아이오닉 9
                </th>
                <td className="py-3 px-4">
                  <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold bg-red-100 text-red-900">
                    AVOID (치명적)
                  </span>
                </td>
                <td className="py-3 px-4 text-slate-700">
                  출고 즉시 고전압 배터리팩 내부 PCB 소손 및 단차 유격 불량
                </td>
                <td className="py-3 px-4 text-slate-700">
                  신차 탁송 검수(PDI) 시 고전압 배터리 진단기 점검 필수
                </td>
                <td className="py-3 px-4 text-center whitespace-nowrap">
                  <a
                    href="https://m.bobaedream.co.kr/board/bbs_view/best/1008916/2/8?cmt=1"
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label="현대 아이오닉 9 요약 표 출처 보배드림 (새 창에서 열림)"
                    className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                  >
                    <span>보배드림</span>
                    <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                    </svg>
                    <span className="sr-only"> (새 창에서 열림)</span>
                  </a>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      {/* 1. Kia EV3 */}
      <section aria-labelledby="heading-ev3-2026" className="space-y-4">
        <h2 id="heading-ev3-2026" className="text-2xl sm:text-3xl font-bold text-slate-800 scroll-mt-24 md:scroll-mt-36">
          1. 기아 EV3 (Kia EV3 2026)
        </h2>

        <ModelSpecWarrantyCard
          modelName="기아 EV3 (Kia EV3 2026)"
          badge="2026 가성비 소형 CUV"
          msrpRange="3,995만 ~ 4,415만 원"
          effectivePriceRange="약 3,200만 ~ 3,600만 원 (보조금 100%)"
          usedPriceRange="3,100만 ~ 3,700만 원"
          batterySpecs={{
            capacity: "58.3 kWh (스탠다드) / 81.4 kWh (롱레인지)",
            chemistry: "LG에너지솔루션 NCM 삼원계",
            voltage: "400V 고전압 시스템 (i-Pedal 3.0)",
            range: "501km (롱레인지 17인치 복합)",
          }}
          warranty={{
            batteryYearsKm: "10년 / 160,000 km",
            batteryGuaranteeSoh: "EV 핵심부품 10년 통합 보증",
            generalYearsKm: "3년 / 60,000 km",
            outOfWarrantyRisk: "초기 MCU 통신 오류 및 동절기 플러시 도어핸들 결빙 점검",
          }}
        />

        <div className="bg-red-50 border-l-4 border-red-500 p-4 rounded-r-xl" role="region" aria-label="기아 EV3 초기 결함 경고">
          <h3 className="text-base sm:text-lg font-bold text-red-900">
            <span aria-hidden="true">🚫 </span>신차 초기 결함: 주행 중 동력 상실 및 시동 꺼짐 리콜 (AVOID)
          </h3>
          <ul className="list-disc pl-6 mt-2 space-y-2 text-slate-700 text-sm sm:text-base leading-relaxed">
            <li>
              <strong>초기 결함:</strong> 주행 중 계기판에 &quot;전기차 시스템을 점검하십시오&quot; 문구가 뜨며 시동이 꺼지고 동력이 차단되는 결함(MCU 통신 오류). 한국교통안전공단 무상수리 및 리콜 실시.
            </li>
            <li>
              <strong>차주 리얼 후기:</strong> &quot;도심 주행 중 갑작스러운 동력 상실로 뒤차와 추돌할 뻔해 생명의 위협을 느꼈다.&quot;
            </li>
            <li>
              <strong>출처:</strong>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <a
                  href="https://m.bobaedream.co.kr/board/bbs_view/national/2328953/2/1"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="기아 EV3 결함 보배드림 커뮤니티 원문 (새 창에서 열림)"
                  className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                >
                  <span>보배드림 커뮤니티 원문</span>
                  <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                  </svg>
                  <span className="sr-only"> (새 창에서 열림)</span>
                </a>
                <a
                  href="https://www.autodaily.co.kr/news/articleView.html?idxno=535684"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="기아 EV3 리콜 보도 오토데일리 기사 (새 창에서 열림)"
                  className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                >
                  <span>오토데일리 기사</span>
                  <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                  </svg>
                  <span className="sr-only"> (새 창에서 열림)</span>
                </a>
              </div>
            </li>
          </ul>
        </div>
      </section>

      {/* 2. Ioniq 5 PE */}
      <section aria-labelledby="heading-ioniq5-2026" className="space-y-4">
        <h2 id="heading-ioniq5-2026" className="text-2xl sm:text-3xl font-bold text-slate-800 scroll-mt-24 md:scroll-mt-36">
          2. 더 뉴 아이오닉 5 페이스리프트 (Ioniq 5 PE 2026)
        </h2>

        <ModelSpecWarrantyCard
          modelName="현대 더 뉴 아이오닉 5 (2026 PE)"
          badge="84kWh 4세대 배터리"
          msrpRange="5,240만 ~ 6,120만 원"
          effectivePriceRange="약 4,500만 ~ 5,300만 원"
          usedPriceRange="4,400만 ~ 5,300만 원"
          batterySpecs={{
            capacity: "84.0 kWh (가용 80.0 kWh)",
            chemistry: "SK온 NCM 고에너지밀도",
            voltage: "800V 초고속 (10%→80% 18분)",
            range: "485km (2WD 19인치 복합)",
          }}
          warranty={{
            batteryYearsKm: "10년 / 160,000 km",
            batteryGuaranteeSoh: "2세대 개선형 ICCU 하드웨어 적용",
            generalYearsKm: "3년 / 60,000 km",
            outOfWarrantyRisk: "ccNC 최신 펌웨어 업데이트 확인 및 완속 충전 전류 점검",
          }}
        />

        <div className="bg-yellow-50 border-l-4 border-yellow-500 p-4 rounded-r-xl" role="region" aria-label="아이오닉 5 페이스리프트 주의 요망">
          <h3 className="text-base sm:text-lg font-bold text-amber-900">
            <span aria-hidden="true">⚠️ </span>초기 결함 주의: 페이스리프트 후에도 여전한 ICCU 고장 및 출력 제한 (CAUTION)
          </h3>
          <ul className="list-disc pl-6 mt-2 space-y-2 text-slate-700 text-sm sm:text-base leading-relaxed">
            <li>
              <strong>초기 결함:</strong> 이전 연식의 고질병인 ICCU(통합충전제어장치) 고장으로 주행 중 거북이 모드(출력 제한) 발생 및 완속/급속 충전 불능 상태 돌입. 신규 ccNC 인포테인먼트 무선 카플레이 멈춤 버그.
            </li>
            <li>
              <strong>차주 리얼 후기:</strong> &quot;페이스리프트 신차임에도 이전 모델의 ICCU 문제가 터졌다. 고속 주행 중 출력 저하로 불안감이 큼.&quot;
            </li>
            <li>
              <strong>출처:</strong>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <a
                  href="https://www.reddit.com/r/Ioniq5/comments/1ibf63c/800_miles_in_my_2025_ioniq_5_officially_has_a/"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="더 뉴 아이오닉 5 페이스리프트 ICCU 고장 레딧 차주 인증 (새 창에서 열림)"
                  className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                >
                  <span>레딧 차주 인증</span>
                  <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                  </svg>
                  <span className="sr-only"> (새 창에서 열림)</span>
                </a>
                <a
                  href="https://m.bobaedream.co.kr/board/bbs_view/national/2317279"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="더 뉴 아이오닉 5 보배드림 출력저하 후기 (새 창에서 열림)"
                  className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                >
                  <span>보배드림 출력저하 후기</span>
                  <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                  </svg>
                  <span className="sr-only"> (새 창에서 열림)</span>
                </a>
              </div>
            </li>
          </ul>
        </div>
      </section>

      {/* 3. Tesla Model Y Juniper */}
      <section aria-labelledby="heading-modely-2026" className="space-y-4">
        <h2 id="heading-modely-2026" className="text-2xl sm:text-3xl font-bold text-slate-800 scroll-mt-24 md:scroll-mt-36">
          3. 테슬라 모델 Y (Tesla Model Y 2026 주니퍼)
        </h2>

        <ModelSpecWarrantyCard
          modelName="테슬라 모델 Y 주니퍼 (2026)"
          badge="페이스리프트 주니퍼"
          msrpRange="5,399만 ~ 6,299만 원 (예상)"
          effectivePriceRange="약 4,900만 ~ 5,800만 원"
          usedPriceRange="신차 출고 초기 단계"
          batterySpecs={{
            capacity: "60.0 kWh (RWD) / 81.6 kWh (LR)",
            chemistry: "CATL LFP / LG NCMA",
            voltage: "400V (HW4.0 전용 컴퓨터)",
            range: "370km (RWD) ~ 490km (LR 예상)",
          }}
          warranty={{
            batteryYearsKm: "8년 / 160,000 km (RWD) / 192,000 km (LR)",
            batteryGuaranteeSoh: "잔존용량(SoH) 70% 보증",
            generalYearsKm: "4년 / 80,000 km",
            outOfWarrantyRisk: "혹한기 12V 저전압 배터리 전력 부족 및 플러시 도어 핸들 결빙",
          }}
        />

        <div className="bg-yellow-50 border-l-4 border-yellow-500 p-4 rounded-r-xl" role="region" aria-label="테슬라 모델 Y 주니퍼 주의 요망">
          <h3 className="text-base sm:text-lg font-bold text-amber-900">
            <span aria-hidden="true">⚠️ </span>초기 결함 주의: 동절기 플러시 도어 동결 및 컨트롤 암 소음 (CAUTION)
          </h3>
          <ul className="list-disc pl-6 mt-2 space-y-2 text-slate-700 text-sm sm:text-base leading-relaxed">
            <li>
              <strong>초기 결함:</strong> 동절기 12V 저전압 배터리 전력 부족 시 플러시 도어 핸들이 얼거나 래치가 열리지 않아 탑승 불가. 컨트롤 암 부싱 조기 마모로 방지턱 통과 시 덜컹거림 찌걱 소음 발생.
            </li>
            <li>
              <strong>차주 리얼 후기:</strong> &quot;기가 상하이 생산이라 단차는 나아졌지만, 혹한기 아침에 문이 안 열려서 출근에 큰 차질을 빚었다.&quot;
            </li>
            <li>
              <strong>출처:</strong>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <a
                  href="https://www.bobaedream.co.kr/view?code=cnews&No=872"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="테슬라 모델 Y 주니퍼 보배드림 문 열림 결함 보도 (새 창에서 열림)"
                  className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                >
                  <span>보배드림 문 열림 결함 보도</span>
                  <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                  </svg>
                  <span className="sr-only"> (새 창에서 열림)</span>
                </a>
                <a
                  href="https://m.bobaedream.co.kr/board/bbs_view/best/927611/2/2?cmt=1"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="테슬라 모델 Y 주니퍼 보배드림 하부 소음 후기 (새 창에서 열림)"
                  className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                >
                  <span>하부 소음 후기</span>
                  <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                  </svg>
                  <span className="sr-only"> (새 창에서 열림)</span>
                </a>
              </div>
            </li>
          </ul>
        </div>
      </section>

      {/* 4. BYD Sealion 7 */}
      <section aria-labelledby="heading-sealion7-2026" className="space-y-4">
        <h2 id="heading-sealion7-2026" className="text-2xl sm:text-3xl font-bold text-slate-800 scroll-mt-24 md:scroll-mt-36">
          4. BYD 시라이언 7 (BYD Sealion 7 2026)
        </h2>

        <ModelSpecWarrantyCard
          modelName="BYD 시라이언 7 (Sealion 7 2026)"
          badge="국내 공식 진출 모델"
          msrpRange="4,500만 ~ 5,200만 원 (출시 예상)"
          effectivePriceRange="약 3,800만 ~ 4,500만 원"
          usedPriceRange="신차 출고 초기 단계"
          batterySpecs={{
            capacity: "80.64 kWh 블레이드 LFP",
            chemistry: "FinDreams 블레이드 셀 (CTB 구조)",
            voltage: "e-Platform 3.0 Evo 12-in-1 모터",
            range: "450km (국내 환경부 인증 예상)",
          }}
          warranty={{
            batteryYearsKm: "8년 / 160,000 km",
            batteryGuaranteeSoh: "구동모듈(12-in-1) 8년/150,000km",
            generalYearsKm: "6년 / 150,000 km",
            outOfWarrantyRisk: "하체 서브프레임 조기 부식 방청 점검 및 급속 충전 프로토콜 확인",
          }}
        />

        <div className="bg-yellow-50 border-l-4 border-yellow-500 p-4 rounded-r-xl" role="region" aria-label="BYD 시라이언 7 주의 요망">
          <h3 className="text-base sm:text-lg font-bold text-amber-900">
            <span aria-hidden="true">⚠️ </span>초기 결함 주의: 하체 서브프레임 조기 부식 및 충전기 통신 에러 (CAUTION)
          </h3>
          <ul className="list-disc pl-6 mt-2 space-y-2 text-slate-700 text-sm sm:text-base leading-relaxed">
            <li>
              <strong>초기 결함:</strong> 섀시 하부 서브프레임 접합부 및 휠 하우스 안쪽 용접 부위 조기 부식(녹) 현상 발견. DiLink 인포테인먼트의 어색한 한글 번역 및 공공 급속 충전기(E-pit 등) 충전 타임아웃 오류.
            </li>
            <li>
              <strong>차주 리얼 후기:</strong> &quot;가격은 매력적이나 하체 방청 수준이 엉망이라 겨울 염화칼슘 도로를 타면 금방 썩을 것 같다. 내비 번역체도 거슬린다.&quot;
            </li>
            <li>
              <strong>출처:</strong>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <a
                  href="https://www.bobaedream.co.kr/view?code=best&No=888548"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="BYD 시라이언 7 보배드림 조기 녹(부식) 현상 제보 (새 창에서 열림)"
                  className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                >
                  <span>보배드림 조기 녹(부식) 현상</span>
                  <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                  </svg>
                  <span className="sr-only"> (새 창에서 열림)</span>
                </a>
                <a
                  href="https://m.bobaedream.co.kr/board/bbs_view/cnews/595"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="BYD 시라이언 7 보배드림 충전기 호환성 문제 제보 (새 창에서 열림)"
                  className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                >
                  <span>충전기 호환성 문제</span>
                  <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                  </svg>
                  <span className="sr-only"> (새 창에서 열림)</span>
                </a>
              </div>
            </li>
          </ul>
        </div>
      </section>
      
      {/* 5. Hyundai Ioniq 9 */}
      <section aria-labelledby="heading-ioniq9-2026" className="space-y-4">
        <h2 id="heading-ioniq9-2026" className="text-2xl sm:text-3xl font-bold text-slate-800 scroll-mt-24 md:scroll-mt-36">
          5. 현대 아이오닉 9 (Hyundai Ioniq 9 2026)
        </h2>

        <ModelSpecWarrantyCard
          modelName="현대 아이오닉 9 (Ioniq 9 2026)"
          badge="110.3kWh 플래그십 3열 SUV"
          msrpRange="7,800만 ~ 9,500만 원"
          effectivePriceRange="약 7,300만 ~ 9,000만 원 (50% 보조금)"
          usedPriceRange="신차 출고 초기 단계"
          batterySpecs={{
            capacity: "110.3 kWh 초대용량 배터리팩",
            chemistry: "SK온 NCM 하이니켈 삼원계",
            voltage: "800V E-GMP 아키텍처",
            range: "532km (2WD 19인치 복합)",
          }}
          warranty={{
            batteryYearsKm: "10년 / 160,000 km",
            batteryGuaranteeSoh: "EV 전용부품 10년 통합 보증",
            generalYearsKm: "3년 / 60,000 km",
            outOfWarrantyRisk: "초대용량 110.3kWh 배터리 교체비 3,500만 원 이상, PDI 배터리 점검 필수",
          }}
        />

        <div className="bg-red-50 border-l-4 border-red-500 p-4 rounded-r-xl" role="region" aria-label="아이오닉 9 신차 치명적 결함 경고">
          <h3 className="text-base sm:text-lg font-bold text-red-900">
            <span aria-hidden="true">🚫 </span>신차 치명적 결함: 출고 즉시 고전압 배터리팩 소손 판정 (AVOID)
          </h3>
          <ul className="list-disc pl-6 mt-2 space-y-2 text-slate-700 text-sm sm:text-base leading-relaxed">
            <li>
              <strong>초기 결함:</strong> 주행거리 389km 만에 배터리 제어 시스템 경고등 점등 및 고전압 배터리팩 내부 PCB 기판 소손 판정으로 배터리 분해 수리. 2열 도어와 쿼터 글라스 몰딩 간격 유격 불량.
            </li>
            <li>
              <strong>차주 리얼 후기:</strong> &quot;8,000만 원짜리 차를 뽑자마자 고전압 배터리를 통째로 뜯어내야 한다고 해서 환불을 요구 중이다.&quot;
            </li>
            <li>
              <strong>출처:</strong>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <a
                  href="https://m.bobaedream.co.kr/board/bbs_view/best/1008916/2/8?cmt=1"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="현대 아이오닉 9 보배드림 아이오닉9 배터리 결함 제보 (새 창에서 열림)"
                  className="text-blue-700 hover:text-blue-800 hover:underline font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 rounded-lg inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[44px] min-w-[44px] max-w-full text-center bg-blue-50/60 hover:bg-blue-100/70 border border-blue-600 transition"
                >
                  <span>보배드림 아이오닉9 배터리 결함</span>
                  <svg className="w-3.5 h-3.5 shrink-0" width="14" height="14" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                  </svg>
                  <span className="sr-only"> (새 창에서 열림)</span>
                </a>
              </div>
            </li>
          </ul>
        </div>
      </section>

      {/* 연계 서비스 바로가기 (Cross-Tool CTAs) */}
      <section aria-labelledby="heading-cross-tools" className="pt-8 border-t border-slate-200 space-y-6">
        <div className="space-y-1">
          <h2 id="heading-cross-tools" className="text-2xl font-bold text-slate-900 scroll-mt-24 md:scroll-mt-36">
            2026 최신 전기차 데이터 인텔리전스 및 진단 도구
          </h2>
          <p className="text-sm text-slate-600">
            신차 출고 전 결함 심층 분석, 국토교통부 공식 리콜, 5년 감가 시뮬레이션 및 실시간 지자체 보조금을 비교하세요.
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <Link
            href="/reliability-analytics"
            prefetch={false}
            aria-labelledby="cta-2026-reliability-title"
            aria-describedby="cta-2026-reliability-desc"
            className="group block min-w-0 p-5 rounded-2xl border border-slate-500 bg-white hover:border-blue-600 hover:shadow-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
          >
            <h3 id="cta-2026-reliability-title" className="flex items-center gap-2 text-blue-700 font-bold text-base mb-1">
              <span className="text-xl" aria-hidden="true">📊</span>
              <span>스텔스 품질 점수 &amp; 실차주 결함 통계 (DSI)</span>
            </h3>
            <p id="cta-2026-reliability-desc" className="text-xs text-slate-600 leading-relaxed">
              현대·기아·테슬라 등 브랜드별 결함 심각도 지수(DSI), 다발 결함 부품 랭킹 및 예상 수리비를 확인합니다.
            </p>
            <span className="inline-flex items-center gap-1 text-xs text-blue-700 font-semibold mt-3 group-hover:underline">
              결함 통계 조회하기 <span aria-hidden="true">&rarr;</span>
            </span>
          </Link>

          <Link
            href="/recall-portal"
            prefetch={false}
            aria-labelledby="cta-2026-recall-title"
            aria-describedby="cta-2026-recall-desc"
            className="group block min-w-0 p-5 rounded-2xl border border-slate-500 bg-white hover:border-rose-600 hover:shadow-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2"
          >
            <h3 id="cta-2026-recall-title" className="flex items-center gap-2 text-rose-700 font-bold text-base mb-1">
              <span className="text-xl" aria-hidden="true">🚨</span>
              <span>통합 리콜 현황 &amp; 배터리 제조사 조회</span>
            </h3>
            <p id="cta-2026-recall-desc" className="text-xs text-slate-600 leading-relaxed">
              차대번호(VIN) 17자리 또는 모델명으로 국토교통부 공식 리콜 조치 여부 및 탑재 배터리 제조사를 즉시 조회합니다.
            </p>
            <span className="inline-flex items-center gap-1 text-xs text-rose-700 font-semibold mt-3 group-hover:underline">
              리콜 및 배터리 확인하기 <span aria-hidden="true">&rarr;</span>
            </span>
          </Link>

          <Link
            href="/depreciation-calculator"
            prefetch={true}
            aria-labelledby="cta-2026-depreciation-title"
            aria-describedby="cta-2026-depreciation-desc"
            className="group block min-w-0 p-5 rounded-2xl border border-slate-500 bg-white hover:border-emerald-700 hover:shadow-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-700 focus-visible:ring-offset-2"
          >
            <h3 id="cta-2026-depreciation-title" className="flex items-center gap-2 text-emerald-700 font-bold text-base mb-1">
              <span className="text-xl" aria-hidden="true">📉</span>
              <span>전기차 감가상각 시뮬레이터 &amp; 배터리 수명</span>
            </h3>
            <p id="cta-2026-depreciation-desc" className="text-xs text-slate-600 leading-relaxed">
              보조금 수령 후 5년간의 잔존가치, 배터리 잔존성능(SoH), 연차별 총소유비용(TCO)을 정밀 시뮬레이션합니다.
            </p>
            <span className="inline-flex items-center gap-1 text-xs text-emerald-700 font-semibold mt-3 group-hover:underline">
              감가율 계산하기 <span aria-hidden="true">&rarr;</span>
            </span>
          </Link>

          <Link
            href="/subsidy-tracker"
            prefetch={true}
            aria-labelledby="cta-2026-subsidy-title"
            aria-describedby="cta-2026-subsidy-desc"
            className="group block min-w-0 p-5 rounded-2xl border border-slate-500 bg-white hover:border-amber-700 hover:shadow-lg transition focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-700 focus-visible:ring-offset-2"
          >
            <h3 id="cta-2026-subsidy-title" className="flex items-center gap-2 text-amber-800 font-bold text-base mb-1">
              <span className="text-xl" aria-hidden="true">⚡</span>
              <span>지자체 보조금 실시간 소진율 추적기</span>
            </h3>
            <p id="cta-2026-subsidy-desc" className="text-xs text-slate-600 leading-relaxed">
              환경부 및 17개 광역시도별 보조금 소진율, 마감 임박 경보, 5,500만 원 상한제 차등 지급액을 실시간 확인합니다.
            </p>
            <span className="inline-flex items-center gap-1 text-xs text-amber-800 font-semibold mt-3 group-hover:underline">
              보조금 소진율 확인하기 <span aria-hidden="true">&rarr;</span>
            </span>
          </Link>
        </div>
      </section>

      {/* Brand Comparison Cross Navigation */}
      <OtherBrandsCrossNav currentBrand="2026-latest" />
    </article>
  );
}
