/**
 * tests/test_swarm_20261223_fe_ui_a.mjs
 * Targeted regression suite for Frontend Pages A remediations:
 * - src/app/subsidy-tracker/SubsidyTrackerClient.tsx
 * - src/app/recall-portal/RecallPortalClient.tsx & error.tsx
 * - src/app/pdi-checklist/PdiChecklistClient.tsx & error.tsx
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const WEB_ROOT = path.resolve(__dirname, '..');

function readRel(relPath) {
  return fs.readFileSync(path.join(WEB_ROOT, relPath), 'utf-8');
}

test('SubsidyTrackerClient: #subsidy-calculator clears sticky global header with scroll-mt and --header-height', () => {
  const src = readRel('src/app/subsidy-tracker/SubsidyTrackerClient.tsx');
  const match = src.match(/<section[\s\S]*?id="subsidy-calculator"[\s\S]*?>/);
  assert.ok(match, 'Must locate <section id="subsidy-calculator">');
  const tag = match[0];

  assert.ok(
    tag.includes('scroll-mt-24') && tag.includes('md:scroll-mt-36'),
    '#subsidy-calculator must include responsive scroll-mt-24 md:scroll-mt-36'
  );
  assert.ok(
    tag.includes("calc(var(--header-height, 68px) + 1rem)"),
    '#subsidy-calculator must set scrollMarginTop dynamically from --header-height'
  );
});

test('RecallPortalClient: sticky header scroll-margin, SC 1.4.11 boundary contrast, and empty vin_prefixes guard', () => {
  const src = readRel('src/app/recall-portal/RecallPortalClient.tsx');

  // 1. #search-result-section keeps permanent sr-only className and adds dynamic scrollMarginTop
  const searchSecMatch = src.match(/<section[\s\S]*?id="search-result-section"[\s\S]*?>/);
  assert.ok(searchSecMatch, 'Must locate <section id="search-result-section">');
  assert.ok(
    searchSecMatch[0].includes("calc(var(--header-height, 68px) + 1rem)"),
    '#search-result-section must dynamically clear --header-height'
  );
  assert.ok(
    src.includes("className={checkResult ? 'space-y-6 scroll-mt-24 focus:outline-none' : 'sr-only'}"),
    '#search-result-section must retain permanent sr-only mount signature'
  );

  // 2. #battery-directory upgrades scroll-mt-20 -> scroll-mt-24 md:scroll-mt-36 + dynamic --header-height
  const batterySecMatch = src.match(/<section[\s\S]*?id="battery-directory"[\s\S]*?>/);
  assert.ok(batterySecMatch, 'Must locate <section id="battery-directory">');
  assert.ok(
    batterySecMatch[0].includes('scroll-mt-24') &&
      batterySecMatch[0].includes('md:scroll-mt-36') &&
      !batterySecMatch[0].includes('scroll-mt-20'),
    '#battery-directory must replace scroll-mt-20 with scroll-mt-24 md:scroll-mt-36'
  );
  assert.ok(
    batterySecMatch[0].includes("calc(var(--header-height, 68px) + 1rem)"),
    '#battery-directory must set dynamic scrollMarginTop from --header-height'
  );

  // 3. SC 1.4.11 boundary contrast on #battery-directory quick link and VIN 초기화 button
  const quickLinkMatch = src.match(/<a[\s\S]*?href="#battery-directory"[\s\S]*?>/);
  assert.ok(quickLinkMatch, 'Must locate #battery-directory quick link');
  assert.ok(
    quickLinkMatch[0].includes('border-blue-400') && !quickLinkMatch[0].includes('border-blue-500/40'),
    '#battery-directory quick link must use border-blue-400 (>= 3:1 boundary contrast)'
  );

  const resetBtnMatch = src.match(/aria-label="차대번호 입력 초기화"[\s\S]{0,450}?className="[^"]*"/);
  assert.ok(resetBtnMatch, 'Must locate VIN 초기화 button');
  assert.ok(
    resetBtnMatch[0].includes('border border-slate-500'),
    'VIN 초기화 button must declare border border-slate-500 (>= 3:1 boundary contrast)'
  );

  // 4. Empty sampleVinPrefixes guard
  assert.ok(
    src.includes('{sampleVinPrefixes.length > 0 && ('),
    'Sample VIN selector block must guard against empty sampleVinPrefixes'
  );
});

test('PdiChecklistClient: ResizeObserver --pdi-sticky-height sync and scrollMarginTop on fieldsets, accordions, and checklist rows', () => {
  const src = readRel('src/app/pdi-checklist/PdiChecklistClient.tsx');

  assert.ok(
    src.includes('ResizeObserver') && src.includes("'--pdi-sticky-height'"),
    'PdiChecklistClient must track sticky bar height via ResizeObserver into --pdi-sticky-height'
  );
  assert.ok(
    src.includes('stickyBarRef') && src.includes('tabpanelRef'),
    'PdiChecklistClient must attach refs for sticky bar measurement and tabpanel scrollMarginTop sync'
  );
  assert.ok(
    src.includes("const PDI_SCROLL_MARGIN_STYLE: React.CSSProperties = {\n  scrollMarginTop: 'calc(var(--header-height, 68px) + var(--pdi-sticky-height, 15rem) + 1rem)',\n};"),
    'PdiChecklistClient must define shared PDI_SCROLL_MARGIN_STYLE referencing --pdi-sticky-height'
  );

  // Ensure fieldset, category toggle button, and PdiItemRow label/input all apply PDI_SCROLL_MARGIN_STYLE
  const styleRefs = src.match(/style=\{PDI_SCROLL_MARGIN_STYLE\}/g) ?? [];
  assert.equal(
    styleRefs.length,
    4,
    'PDI_SCROLL_MARGIN_STYLE must be applied to PdiItemRow <label>, <input>, <fieldset>, and #pdi-cat-btn-*'
  );

  // Keep existing regression compatibility
  assert.ok(
    src.includes("style={{ scrollMarginTop: 'calc(var(--header-height, 68px) + 12rem)' }}"),
    '#pdi-checklist-tabpanel must keep initial SSR fallback style compatible with prior regression check'
  );
});

test('recall-portal/error.tsx and pdi-checklist/error.tsx: SC 1.4.11 border-slate-500, focus-visible ring, router.refresh(), and digest validation', () => {
  const targets = [
    { file: 'src/app/recall-portal/error.tsx', ring: 'focus-visible:ring-rose-500' },
    { file: 'src/app/pdi-checklist/error.tsx', ring: 'focus-visible:ring-cyan-700' },
  ];

  for (const { file, ring } of targets) {
    const src = readRel(file);

    assert.ok(src.includes("import { useRouter } from 'next/navigation';"), `${file} must import useRouter`);
    assert.ok(src.includes('const router = useRouter();'), `${file} must instantiate router`);
    assert.ok(
      src.includes("typeof reset === 'function'") && src.includes('router.refresh();'),
      `${file} handleRetry must guard reset and call router.refresh()`
    );

    const alertContainerMatch = src.match(/role="alert"[\s\S]{0,250}?className="[^"]*"/);
    assert.ok(alertContainerMatch, `${file} must have role="alert" container`);
    assert.ok(
      alertContainerMatch[0].includes(ring),
      `${file} alert container must include ${ring}`
    );

    assert.ok(
      src.includes("typeof error?.digest === 'string' && error.digest.trim().length > 0") &&
        src.includes('break-all'),
      `${file} must validate non-empty string error.digest and apply break-all`
    );

    // Secondary controls ('새로고침' and '홈으로 이동') must use border-slate-500, not border-slate-200
    const reloadBtn = src.match(/aria-label="페이지 새로고침"[\s\S]{0,300}?className="[^"]*"/);
    const homeLink = src.match(/aria-label="메인 홈으로 이동"[\s\S]{0,300}?className="[^"]*"/);
    assert.ok(reloadBtn && reloadBtn[0].includes('border-slate-500'), `${file} reload button must use border-slate-500`);
    assert.ok(!reloadBtn[0].includes('border-slate-200'), `${file} reload button must not use border-slate-200`);
    assert.ok(homeLink && homeLink[0].includes('border-slate-500'), `${file} home link must use border-slate-500`);
    assert.ok(!homeLink[0].includes('border-slate-200'), `${file} home link must not use border-slate-200`);
  }
});
