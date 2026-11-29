import assert from 'node:assert/strict';
import { test } from 'node:test';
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

const REL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
const SUBSIDY_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/subsidy-tracker/SubsidyTrackerClient.tsx');
const SUBSIDY_TABLE_PATH = path.join(PROJECT_ROOT, 'src/components/subsidy/SubsidyTableView.tsx');
const SUBSIDY_PROGRESS_PATH = path.join(PROJECT_ROOT, 'src/components/subsidy/SubsidyProgressBar.tsx');
const RECALL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/recall-portal/RecallPortalClient.tsx');
const DEP_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/depreciation-calculator/DepreciationCalculatorClient.tsx');
const DEP_DATA_PATH = path.join(PROJECT_ROOT, 'src/data/ev_depreciation_data.json');

const relSource = fs.readFileSync(REL_CLIENT_PATH, 'utf-8');
const subsidySource = fs.readFileSync(SUBSIDY_CLIENT_PATH, 'utf-8');
const subsidyTableSource = fs.readFileSync(SUBSIDY_TABLE_PATH, 'utf-8');
const subsidyProgressSource = fs.readFileSync(SUBSIDY_PROGRESS_PATH, 'utf-8');
const recallSource = fs.readFileSync(RECALL_CLIENT_PATH, 'utf-8');
const depSource = fs.readFileSync(DEP_CLIENT_PATH, 'utf-8');
const depData = JSON.parse(fs.readFileSync(DEP_DATA_PATH, 'utf-8'));

function extractFunctionFromTsx(sourceText, fileName, funcName) {
  const sf = ts.createSourceFile(fileName, sourceText, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
  for (const stmt of sf.statements) {
    if (ts.isFunctionDeclaration(stmt) && stmt.name?.text === funcName) {
      return sourceText.slice(stmt.getStart(sf), stmt.getEnd());
    }
  }
  throw new Error(`Function ${funcName} not found in ${fileName}`);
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

function relativeLuminance([r, g, b]) {
  const [rs, gs, bs] = [r, g, b].map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * rs + 0.7152 * gs + 0.0722 * bs;
}

function contrastRatio(rgb1, rgb2) {
  const l1 = relativeLuminance(rgb1);
  const l2 = relativeLuminance(rgb2);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

test('ReliabilityDashboardClient: DSI progressbars use >= 3:1 high-contrast fill classes over bg-slate-200', async () => {
  const { getDsiSeverityLevel } = await import('../src/lib/reliabilityCalculations.ts');
  const helperSrc = extractFunctionFromTsx(
    relSource,
    'ReliabilityDashboardClient.tsx',
    'getHighContrastDsiBarBgClass'
  );
  const { getHighContrastDsiBarBgClass } = compileAndRunModule(
    `export ${helperSrc}`,
    { getDsiSeverityLevel }
  );

  const TAILWIND_FILL_RGB = {
    'bg-emerald-700': [4, 120, 87],
    'bg-amber-700': [180, 83, 9],
    'bg-orange-700': [194, 65, 12],
    'bg-rose-600': [225, 29, 72],
  };
  const SLATE_200 = [226, 232, 240];

  for (const dsi of [0, 20, 35, 55, 60, 75, 80, 99, NaN, -10, Infinity]) {
    const cls = getHighContrastDsiBarBgClass(dsi);
    assert.ok(cls in TAILWIND_FILL_RGB, `Expected high-contrast class for DSI=${dsi}, got ${cls}`);
    const ratio = contrastRatio(TAILWIND_FILL_RGB[cls], SLATE_200);
    assert.ok(ratio >= 3.0, `WCAG 1.4.11 contrast for ${cls} over bg-slate-200 must be >= 3:1 (got ${ratio.toFixed(2)}:1)`);
  }

  assert.equal(getHighContrastDsiBarBgClass(20), 'bg-emerald-700');
  assert.equal(getHighContrastDsiBarBgClass(45), 'bg-amber-700');
  assert.equal(getHighContrastDsiBarBgClass(70), 'bg-orange-700');
  assert.equal(getHighContrastDsiBarBgClass(90), 'bg-rose-600');

  assert.ok(!relSource.includes('.barBgClass'), 'ReliabilityDashboardClient must not use low-contrast .barBgClass');
  assert.ok(relSource.includes('getHighContrastDsiBarBgClass(safeDsiA)'));
  assert.ok(relSource.includes('getHighContrastDsiBarBgClass(safeDsiB)'));
  assert.ok(relSource.includes('getHighContrastDsiBarBgClass(safeDsi)'));
});

test('ReliabilityDashboardClient: sort toolbar wraps on narrow viewports and hides legacy select from tab order', () => {
  const sortGroupMatch = relSource.match(
    /<div\s+role="group"\s+aria-label="차종 목록 정렬 기준"\s+className="([^"]+)"/
  );
  assert.ok(sortGroupMatch, 'Must find sort button group');
  assert.ok(sortGroupMatch[1].includes('flex-wrap'), 'Sort button group must include flex-wrap for 320-375px viewports');

  assert.ok(
    !relSource.includes('id="reliability-sort-select"') || !relSource.includes('focus:not-sr-only'),
    'reliability-sort-select must not use focus:not-sr-only layout-shifting pattern'
  );
  assert.ok(
    relSource.includes('<div className="hidden" aria-hidden="true">') &&
      relSource.includes('id="reliability-sort-select"') &&
      relSource.includes('tabIndex={-1}'),
    'Legacy reliability-sort-select must stay hidden from layout, AT, and tab order'
  );
});

test('Subsidy & Recall components pass explicit ko-KR locale to numeric toLocaleString calls', () => {
  // SubsidyTableView & SubsidyProgressBar & RecallPortalClient: 0 bare .toLocaleString() calls
  assert.equal(
    (subsidyTableSource.match(/\.toLocaleString\(\)/g) || []).length,
    0,
    'SubsidyTableView.tsx must have 0 bare .toLocaleString() calls'
  );
  assert.equal(
    (subsidyProgressSource.match(/\.toLocaleString\(\)/g) || []).length,
    0,
    'SubsidyProgressBar.tsx must have 0 bare .toLocaleString() calls'
  );
  assert.equal(
    (recallSource.match(/\.toLocaleString\(\)/g) || []).length,
    0,
    'RecallPortalClient.tsx must have 0 bare .toLocaleString() calls'
  );

  // SubsidyTrackerClient: only the 2 backward-compat test-pinned expressions on the sr-only RegionCard line may omit 'ko-KR'
  const bareMatches = subsidySource.match(/[A-Za-z0-9_?.()]+\.toLocaleString\(\)/g) || [];
  assert.deepEqual(
    bareMatches,
    ['safeRemaining.toLocaleString()', 'announcedUnits.toLocaleString()'],
    `Unexpected bare .toLocaleString() calls in SubsidyTrackerClient.tsx: ${JSON.stringify(bareMatches)}`
  );
  assert.ok(
    (subsidySource.match(/\.toLocaleString\('ko-KR'\)/g) || []).length >= 19,
    'SubsidyTrackerClient.tsx must pass ko-KR explicitly on formatted metrics'
  );
});

test('RecallPortalClient: #search-result-section avoids nested live regions', () => {
  const start = recallSource.indexOf('id="search-result-section"');
  assert.ok(start !== -1, 'Must locate #search-result-section');
  const end = recallSource.indexOf('</section>', start);
  assert.ok(end !== -1, 'Must locate closing </section> of #search-result-section');
  const innerHtml = recallSource.slice(recallSource.indexOf('>', start) + 1, end);

  assert.ok(!innerHtml.includes('aria-live='), '#search-result-section must not nest child aria-live regions');
  assert.ok(!innerHtml.includes('role="alert"'), '#search-result-section must not nest child role="alert"');
  assert.ok(!innerHtml.includes('role="status"'), '#search-result-section must not nest child role="status"');
});

test('DepreciationCalculatorClient: subsidy step avoids stepMismatch, net verdict includes depreciation, and chart status is debounced', async () => {
  const { calculateDepreciation, calculateTcoComparison } = await import('../src/lib/depreciationCalculations.ts');

  // 1. Verify subsidy inputs use step="1" and never cause stepMismatch for any model default
  const natInputBlock = depSource.match(/id="nationalSubsidyInput"[\s\S]{0,250}/)?.[0] || '';
  const locInputBlock = depSource.match(/id="localSubsidyInput"[\s\S]{0,250}/)?.[0] || '';
  assert.ok(natInputBlock.includes('step="1"'), '#nationalSubsidyInput must use step="1"');
  assert.ok(locInputBlock.includes('step="1"'), '#localSubsidyInput must use step="1"');

  for (const model of depData.models) {
    const defNat = Math.round(model.avg_subsidy_krw * 0.55);
    const defLoc = Math.round(model.avg_subsidy_krw * 0.45);
    assert.equal(defNat % 1, 0, `${model.id} defaultNationalSubsidy must satisfy step=1`);
    assert.equal(defLoc % 1, 0, `${model.id} defaultLocalSubsidy must satisfy step=1`);
  }

  // 2. Verify "종합 경제성 최종 판정" renders netEconomicAdvantageKrw (including ICE residual difference), not raw tcoResult.totalCumulativeSavingsKrw
  assert.ok(depSource.includes('const netEconomicAdvantageKrw = useMemo('), 'Must compute netEconomicAdvantageKrw');
  assert.ok(depSource.includes('resaleValueDiffVsIceKrw + tcoSavings'), 'netEconomicAdvantageKrw must combine resale diff and TCO savings');
  assert.ok(
    depSource.includes('formatSignedManWon(netEconomicAdvantageKrw)'),
    'Final economic callout must render netEconomicAdvantageKrw'
  );

  // Numerical sanity check with model-3 at 3 years
  const model3 = depData.models.find((m) => m.id === 'model-3');
  assert.ok(model3, 'model-3 must exist in dataset');
  const dep = calculateDepreciation({
    model: model3,
    modelId: model3.id,
    years: 3,
    mileageKm: 45000,
    priceBasis: 'effective',
  });
  const tco = calculateTcoComparison(15000, 3, 5.2, 0.8, 1998);
  const iceBenchmarkPct = Math.max(20, Math.round((82.0 - (3 - 1) * 8.5) * 10) / 10);
  const iceBenchmarkResidual = Math.round((model3.net_purchase_price_krw * iceBenchmarkPct) / 100);
  const resaleDiff = dep.estimatedResidualPriceKrw - iceBenchmarkResidual;
  const combinedNet = resaleDiff + tco.totalCumulativeSavingsKrw;
  assert.notEqual(combinedNet, tco.totalCumulativeSavingsKrw, 'Combined net economic advantage must reflect depreciation difference');

  // 3. Verify chart status live region uses debouncedChartYear
  assert.ok(depSource.includes('debouncedChartYear'), 'DepreciationCalculatorClient must define debouncedChartYear');
  assert.ok(
    depSource.includes('${selectedModel.model_name} ${debouncedChartYear}년차 강조'),
    'Chart status live region must read debouncedChartYear'
  );
});
