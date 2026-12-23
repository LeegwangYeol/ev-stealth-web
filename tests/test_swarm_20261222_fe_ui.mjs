/**
 * tests/test_swarm_20261222_fe_ui.mjs
 * Targeted regression suite verifying frontend UI, accessibility (WCAG AA),
 * math/fallback accuracy, performance, and security fixes (2026-12-22).
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const ts = require('typescript');

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');

function readRel(relPath) {
  return fs.readFileSync(path.join(PROJECT_ROOT, relPath), 'utf-8');
}

function extractDeclFromTsx(sourceText, fileName, declName) {
  const sf = ts.createSourceFile(fileName, sourceText, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
  for (const stmt of sf.statements) {
    if (ts.isFunctionDeclaration(stmt) && stmt.name?.text === declName) {
      return sourceText.slice(stmt.getStart(sf), stmt.getEnd());
    }
    if (ts.isVariableStatement(stmt)) {
      for (const decl of stmt.declarationList.declarations) {
        if (ts.isIdentifier(decl.name) && decl.name.text === declName) {
          return sourceText.slice(stmt.getStart(sf), stmt.getEnd());
        }
      }
    }
  }
  throw new Error(`Declaration ${declName} not found in ${fileName}`);
}

function compileAndRunModule(tsCode, context = {}) {
  const jsCode = ts.transpileModule(tsCode, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;
  const mod = { exports: {} };
  const sandbox = {
    module: mod,
    exports: mod.exports,
    ...context,
  };
  vm.runInNewContext(jsCode, sandbox);
  return mod.exports;
}

const subsidyProgressSrc = readRel('src/components/subsidy/SubsidyProgressBar.tsx');
const subsidyTableSrc = readRel('src/components/subsidy/SubsidyTableView.tsx');
const subsidyClientSrc = readRel('src/app/subsidy-tracker/SubsidyTrackerClient.tsx');
const recallClientSrc = readRel('src/app/recall-portal/RecallPortalClient.tsx');
const pdiClientSrc = readRel('src/app/pdi-checklist/PdiChecklistClient.tsx');
const globalNavSrc = readRel('src/components/GlobalNavListener.tsx');
const depClientSrc = readRel('src/app/depreciation-calculator/DepreciationCalculatorClient.tsx');
const relClientSrc = readRel('src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
const relPageSrc = readRel('src/app/reliability-analytics/page.tsx');
const globalsCss = readRel('src/app/globals.css');
const adminClientSrc = readRel('src/app/secret-admin-reports/AdminDashboardClient.tsx');
const errorTsxSrc = readRel('src/app/error.tsx');

test('SubsidyProgressBar: high-contrast outer border and unfilled bg-slate-950 remaining track', () => {
  const progressBarMatch = subsidyProgressSrc.match(/role="progressbar"[\s\S]*?className="([^"]+)"/);
  assert.ok(progressBarMatch, 'Must find role="progressbar" container');
  assert.ok(progressBarMatch[1].includes('border-slate-500'), 'Outer progressbar border must be border-slate-500');
  assert.ok(!progressBarMatch[1].includes('border-slate-600'), 'Outer progressbar must not use low-contrast border-slate-600');

  const layer3Match = subsidyProgressSrc.match(/\{\/\*\s*Layer 3[\s\S]*?remainingPct > 0[\s\S]*?className="([^"]+)"/);
  assert.ok(layer3Match, 'Must find Layer 3 remaining div');
  assert.ok(!layer3Match[1].includes('bg-slate-500'), 'Layer 3 remaining div must not fill with bg-slate-500');

  assert.ok(
    subsidyProgressSrc.includes('bg-slate-950 inline-block border border-slate-400'),
    'Remaining legend dot must match unfilled bg-slate-950 track with border-slate-400'
  );
});

test('SubsidyTrackerClient & SubsidyTableView: AlertLegendSection focus/wrap, heading emoji, render-sync expand, caret & category consistency', () => {
  const alertSectionMatch = subsidyClientSrc.match(/const AlertLegendSection = [\s\S]*?\n\}\);/);
  assert.ok(alertSectionMatch, 'AlertLegendSection must exist');
  assert.ok(
    alertSectionMatch[0].includes('focus-visible:ring-sky-400'),
    'AlertLegendSection buttons must use distinct focus-visible:ring-sky-400'
  );
  assert.ok(
    !alertSectionMatch[0].includes('line-clamp-2'),
    'AlertLegendSection recommended_action must not clip text with line-clamp-2'
  );

  assert.ok(
    subsidyClientSrc.includes('<h2 id="calculator-heading" className="text-2xl sm:text-3xl font-extrabold text-white">\n          <span aria-hidden="true">⚡</span>'),
    'calculator-heading emoji must be wrapped in aria-hidden="true"'
  );

  // Render-phase hasBeenExpanded synchronization (no redundant useEffect)
  assert.ok(
    subsidyClientSrc.includes('if (isExpanded && !hasBeenExpanded) {\n    setHasBeenExpanded(true);\n  }') &&
      !subsidyClientSrc.includes('useEffect(() => {\n    if (isExpanded && !hasBeenExpanded)'),
    'RegionCard must sync hasBeenExpanded during render without useEffect'
  );
  assert.ok(
    subsidyTableSrc.includes('if (isExpanded && !hasBeenExpanded) {\n    setHasBeenExpanded(true);\n  }') &&
      !subsidyTableSrc.includes('useEffect('),
    'SubsidyTableRow must sync hasBeenExpanded during render without useEffect'
  );

  // Caret restoration on custom-msrp-input
  assert.ok(
    subsidyClientSrc.includes('useLayoutEffect') &&
      subsidyClientSrc.includes('pendingMsrpCaretDigitsRef') &&
      subsidyClientSrc.includes('setSelectionRange'),
    'SubsidyCalculator must restore caret position in #custom-msrp-input via useLayoutEffect'
  );

  // Strict category lookup without passenger fallback in criticalRegions & TrackerHeader
  assert.ok(
    !subsidyClientSrc.includes('crit.categories?.[selectedCategory] || crit.categories?.passenger') &&
      !subsidyClientSrc.includes('r.categories?.[selectedCategory] || r.categories?.passenger'),
    'TrackerHeader and criticalRegions must not fall back to passenger when another category is selected'
  );
});

test('RecallPortalClient: no animate-pulse on text badges, un-clamped expanded defectDetail, and empty query reset', () => {
  assert.ok(
    !recallClientSrc.includes('animate-pulse'),
    'RecallPortalClient must not apply animate-pulse to text-bearing badges'
  );

  assert.ok(
    recallClientSrc.includes("isExpanded ? '' : 'line-clamp-2'"),
    'RecallCard defectDetail must un-clamp when expanded'
  );

  const watcherFn = extractDeclFromTsx(recallClientSrc, 'RecallPortalClient.tsx', 'SearchParamsWatcher');
  assert.ok(
    watcherFn.includes("if (!currentParamString) {\n      lastAppliedRef.current = '';\n      return;\n    }"),
    'SearchParamsWatcher must reset lastAppliedRef.current when currentParamString becomes empty'
  );
});

test('PdiChecklistClient & GlobalNavListener: dynamic --header-height sync, no completion animate-pulse, and SSR toolbar', () => {
  assert.ok(
    globalNavSrc.includes('ResizeObserver') && globalNavSrc.includes("'--header-height'"),
    'GlobalNavListener must maintain --header-height via ResizeObserver'
  );

  assert.ok(
    pdiClientSrc.includes("style={{ top: 'var(--header-height, 68px)' }}") &&
      pdiClientSrc.includes("style={{ scrollMarginTop: 'calc(var(--header-height, 68px) + 12rem)' }}"),
    'PdiChecklistClient sticky bar and panels must track --header-height dynamically'
  );

  assert.ok(
    !pdiClientSrc.includes('animate-pulse'),
    'PdiChecklistClient completion banner must not use animate-pulse'
  );

  assert.ok(
    !pdiClientSrc.includes('{mounted && (\n            <div className="flex flex-wrap items-center gap-2'),
    'PdiChecklistClient action toolbar must render during SSR to prevent CLS'
  );
});

test('DepreciationCalculatorClient: decimal FALLBACK_MODEL factor_weights, statutory 8-stage clawback, tier fallback, chart Y-axis, and responsive inputs', async () => {
  const { calculateDepreciation } = await import('../src/lib/depreciationCalculations.ts');
  const fallbackModelDecl = extractDeclFromTsx(depClientSrc, 'DepreciationCalculatorClient.tsx', 'FALLBACK_MODEL');
  const { FALLBACK_MODEL } = compileAndRunModule(`export ${fallbackModelDecl}`);

  assert.ok(FALLBACK_MODEL.factor_weights.chemistry_aging < 0.1, 'chemistry_aging must be decimal ratio');
  assert.ok(FALLBACK_MODEL.factor_weights.architecture_800v < 0.1, 'architecture_800v must be decimal ratio');
  assert.ok(FALLBACK_MODEL.factor_weights.ota_maturity < 0.1, 'ota_maturity must be decimal ratio');

  const depRes = calculateDepreciation({
    model: FALLBACK_MODEL,
    years: 3,
    totalKm: 45_000,
    priceBasis: 'msrp',
    winterSeason: false,
  });
  assert.ok(
    depRes.adjustedResidualPct < 90,
    `FALLBACK_MODEL 3-year residual must not clamp to 99% (got ${depRes.adjustedResidualPct}%)`
  );

  const clawbackDecl = extractDeclFromTsx(depClientSrc, 'DepreciationCalculatorClient.tsx', 'STATUTORY_CLAWBACK_TIERS');
  const { STATUTORY_CLAWBACK_TIERS } = compileAndRunModule(`export ${clawbackDecl}`);
  assert.equal(STATUTORY_CLAWBACK_TIERS.length, 9);
  assert.deepEqual(
    Array.from(STATUTORY_CLAWBACK_TIERS, (t) => t.clawback_rate),
    [0.7, 0.65, 0.6, 0.55, 0.5, 0.4, 0.3, 0.2, 0.0]
  );

  assert.ok(
    depClientSrc.includes('DEFAULT_REPLACEMENT_TIERS') &&
      depClientSrc.includes('Boolean(t && typeof t === \'object\')'),
    'replacementCostTier must import DEFAULT_REPLACEMENT_TIERS and guard array entries'
  );

  assert.ok(!depClientSrc.includes('animate-bounce'), 'Critical badge must not use animate-bounce');

  const formatTickSrc = extractDeclFromTsx(depClientSrc, 'DepreciationCalculatorClient.tsx', 'formatChartYAxisTick');
  const { formatChartYAxisTick } = compileAndRunModule(formatTickSrc);
  assert.equal(formatChartYAxisTick(100, 1_240_000_000, 'price'), '12.4억');
  assert.deepEqual(
    [100, 80, 60, 40, 20, 0].map((p) => formatChartYAxisTick(p, 2_000_000_000, 'price')),
    ['20억', '16억', '12억', '80,000만', '40,000만', '0만']
  );

  assert.ok(
    depClientSrc.includes('[appearance:textfield]') &&
      depClientSrc.includes('grid-cols-1 sm:grid-cols-2'),
    'DepreciationCalculatorClient must hide spin buttons overlapping suffix and stack subsidy inputs on narrow mobile'
  );
});

test('ReliabilityDashboardClient & page.tsx: mobile repair table scrollability, dynamic year hint/label, and SITE_URL validation', () => {
  assert.ok(
    relClientSrc.includes('min-w-[130px] sm:min-w-[180px] sm:sticky sm:left-0') &&
      relClientSrc.includes('text-left sm:sticky sm:left-0 bg-white'),
    'Repair cost matrix must scope sticky first column to sm:sticky sm:left-0'
  );
  assert.ok(!relClientSrc.includes('2017~2026'), 'Heatmap scroll hint must not hardcode 2017~2026');
  assert.ok(
    relClientSrc.includes('최신형 (2024년 이후)') && !relClientSrc.includes('최신형 (2024~2025)'),
    'LATE filter button label must match >= 2024 predicate'
  );

  const resolveFn = extractDeclFromTsx(relPageSrc, 'page.tsx', 'resolveSiteUrl');
  const { resolveSiteUrl } = compileAndRunModule(`export ${resolveFn}`, { URL });
  assert.equal(resolveSiteUrl('https://example.com/path/'), 'https://example.com');
  assert.equal(resolveSiteUrl('javascript:alert(1)'), 'https://ev-stealth-web.vercel.app');
  assert.equal(resolveSiteUrl('https://user:pass@example.com'), 'https://ev-stealth-web.vercel.app');
});

test('globals.css: nested surface contrast variables and non-blocking mobile active indicator', () => {
  assert.ok(
    globalsCss.includes('--ev-slate-400') && globalsCss.includes('--ev-slate-500'),
    'globals.css must use surface-inherited --ev-slate-400 / --ev-slate-500 tokens'
  );
  const mobileActiveBlock = globalsCss.match(/header #mobile-nav-panel a\[aria-current="page"\]\s*\{[\s\S]*?\}/);
  assert.ok(mobileActiveBlock, 'Must find mobile active link rule');
  assert.ok(
    !mobileActiveBlock[0].includes('outline:') && !mobileActiveBlock[0].includes('!important;\n  outline-offset'),
    'Mobile active link indicator must not force outline !important over :focus-visible / forced-colors'
  );
  assert.ok(
    mobileActiveBlock[0].includes('box-shadow: inset 0 0 0 2px #60a5fa'),
    'Mobile active link indicator must use inner box-shadow'
  );
});

test('AdminDashboardClient & error.tsx: colorScheme light, dedup/URL memoization, empty/dedup stats, canonical source, handler page reset, and router.refresh()', () => {
  assert.equal(
    (adminClientSrc.match(/colorScheme:\s*'light'/g) || []).length,
    3,
    'All 3 light-themed <select> controls must set colorScheme: light'
  );

  assert.ok(
    adminClientSrc.includes("safeData?.statistics?.is_deduplicated === true") &&
      adminClientSrc.includes('_isExternal') &&
      adminClientSrc.includes('normalizeSourcePlatform'),
    'AdminDashboardClient must skip redundant deduplication, precompute _isExternal, and normalize source platforms'
  );

  const normDecl = extractDeclFromTsx(adminClientSrc, 'AdminDashboardClient.tsx', 'normalizeSourcePlatform');
  const { normalizeSourcePlatform } = compileAndRunModule(`export ${normDecl}`);
  assert.equal(normalizeSourcePlatform('bobaedream_ev'), 'bobaedream');
  assert.equal(normalizeSourcePlatform('dcinside_car'), 'dcinside');
  assert.equal(normalizeSourcePlatform('clien'), 'clien');

  assert.ok(
    adminClientSrc.includes('reports.length === 0\n        ? 0.0') &&
      adminClientSrc.includes('hasClientDedup'),
    'AdminDashboardClient statistics must clamp avgScore to 0.0 on empty reports and recompute after client dedup'
  );

  assert.ok(
    !adminClientSrc.includes('[selectedCategory, selectedSource, selectedBrand, selectedDateRange, deferredSearchQuery, sortBy, pageSize]'),
    'AdminDashboardClient must reset currentPage in event handlers rather than a post-commit useEffect'
  );

  assert.ok(
    errorTsxSrc.includes('useRouter') &&
      errorTsxSrc.includes('router.refresh()') &&
      errorTsxSrc.includes('focus-visible:ring-2 focus-visible:ring-blue-500'),
    'error.tsx must call router.refresh() alongside reset() and expose focus-visible ring on alert container'
  );
});

test('Cross-file Phase 3 hardening: brand error boundaries, resolveSiteUrl, Suspense loading parity, and URL/SSR guards', async () => {
  const brandErrorRoutes = ['2026-latest', 'hyundai-kia', 'tesla', 'byd', 'global-brands'];
  for (const route of brandErrorRoutes) {
    const src = fs.readFileSync(path.join(PROJECT_ROOT, 'src/app', route, 'error.tsx'), 'utf-8');
    assert.ok(
      src.includes('useRouter') && src.includes('router.refresh()'),
      `${route}/error.tsx must call router.refresh() alongside reset()`
    );
    assert.equal(
      (src.match(/border-slate-500/g) || []).length >= 2,
      true,
      `${route}/error.tsx secondary controls must use WCAG 1.4.11 border-slate-500`
    );
  }

  const { resolveSiteUrl } = await import('../src/lib/sanitizeUrl.ts');
  assert.equal(resolveSiteUrl('https://example.com/subpath/'), 'https://example.com');
  assert.equal(resolveSiteUrl('javascript:alert(1)'), 'https://ev-stealth-web.vercel.app');
  assert.equal(resolveSiteUrl('https://user:pass@example.com'), 'https://ev-stealth-web.vercel.app');

  for (const [route, loadingName] of [
    ['subsidy-tracker', 'SubsidyTrackerLoading'],
    ['recall-portal', 'RecallPortalLoading'],
    ['reliability-analytics', 'ReliabilityAnalyticsLoading'],
  ]) {
    const pageSrc = fs.readFileSync(path.join(PROJECT_ROOT, 'src/app', route, 'page.tsx'), 'utf-8');
    assert.ok(
      pageSrc.includes(`<Suspense fallback={<${loadingName} />}>`),
      `${route}/page.tsx must use ${loadingName} for Suspense fallback parity`
    );
  }
  const pdiPageSrc = fs.readFileSync(path.join(PROJECT_ROOT, 'src/app/pdi-checklist/page.tsx'), 'utf-8');
  assert.ok(pdiPageSrc.includes('resolveSiteUrl('), 'pdi-checklist/page.tsx must validate NEXT_PUBLIC_SITE_URL via resolveSiteUrl');

  const getRecallSrc = fs.readFileSync(path.join(PROJECT_ROOT, 'src/lib/getRecallData.ts'), 'utf-8');
  assert.ok(
    getRecallSrc.includes("sanitizeWhitelistedUrl(r.official_link, ['government', 'manufacturer', 'internal'])"),
    'getRecallData.ts must whitelist official_link domains'
  );

  assert.ok(
    adminClientSrc.includes('const safeUrl = sanitizeReportUrl(url);') &&
      adminClientSrc.includes('Boolean(precomputedIsExternal) && isExternalUrl(safeUrl)'),
    'AdminDashboardClient.getSourceBadge must always sanitize url even when precomputedIsExternal is provided'
  );

  assert.ok(
    subsidyClientSrc.includes('useIsomorphicLayoutEffect') &&
      !subsidyClientSrc.includes('setSelectedModelId(canonical || urlModel)') &&
      !subsidyClientSrc.includes('setSelectedRegionId(canonical || urlRegion)'),
    'SubsidyTrackerClient must use useIsomorphicLayoutEffect and ignore unmatched query params'
  );
});
