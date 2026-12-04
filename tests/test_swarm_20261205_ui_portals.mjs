import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

import { normalizeSubsidyDataset } from '../src/lib/getSubsidyData.ts';
import { stripHtmlTags, sanitizeHtml } from '../src/lib/sanitizeUrl.ts';
import * as depCalc from '../src/lib/depreciationCalculations.ts';
import * as depData from '../src/lib/getDepreciationData.ts';

const require = createRequire(import.meta.url);
const ts = require('typescript');

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');

const DEPRECIATION_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/depreciation-calculator/DepreciationCalculatorClient.tsx');
const RECALL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/recall-portal/RecallPortalClient.tsx');
const ADMIN_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/secret-admin-reports/AdminDashboardClient.tsx');

const depreciationClientSrc = fs.readFileSync(DEPRECIATION_CLIENT_PATH, 'utf-8');
const recallClientSrc = fs.readFileSync(RECALL_CLIENT_PATH, 'utf-8');
const adminClientSrc = fs.readFileSync(ADMIN_CLIENT_PATH, 'utf-8');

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

test('getSubsidyData: normalizeSubsidyDataset fallback uses zeroed counts and summary matching empty regions', () => {
  for (const invalidInput of [null, undefined, {}, { regions: 'not-an-array' }, 123]) {
    const fb = normalizeSubsidyDataset(invalidInput);
    assert.equal(fb.regions.length, 0);
    assert.equal(fb.popular_models_matrix.length, 0);
    assert.equal(fb.metadata.total_regions_tracked, 0);
    assert.equal(fb.metadata.total_municipalities_tracked, 0);
    assert.equal(fb.nationwide_summary.total_announced_units, 0);
    assert.equal(fb.nationwide_summary.total_applied_units, 0);
    assert.equal(fb.nationwide_summary.total_delivered_units, 0);
    assert.equal(fb.nationwide_summary.total_remaining_units, 0);
    assert.equal(fb.nationwide_summary.nationwide_depletion_rate, 0);
    assert.equal(fb.nationwide_summary.total_budget_billion_krw, 0);
    assert.equal(fb.nationwide_summary.disbursed_budget_billion_krw, 0);
    assert.deepEqual(fb.nationwide_summary.alert_region_counts, {
      healthy: 0,
      caution: 0,
      warning: 0,
      critical: 0,
      depleted: 0,
    });
  }
});

test('sanitizeUrl: stripHtmlTags does not mispair hyphenated custom tags with real executable closing tags', () => {
  assert.equal(
    stripHtmlTags('<script-loader>safe</script-loader><script>alert(1)</script>'),
    'safe'
  );
  assert.equal(
    sanitizeHtml('<style-wrapper>keep me</style-wrapper><style>body{display:none}</style>'),
    'keep me'
  );
  assert.equal(
    stripHtmlTags('<template-slot>ok</template-slot><template>hidden</template>'),
    'ok'
  );
  assert.equal(
    stripHtmlTags('<svg-icon>icon label</svg-icon><svg onload="alert(1)">bad</svg>'),
    'icon label'
  );

  // Split & nested real executable blocks must still be stripped completely
  assert.equal(stripHtmlTags('<scr<script></script>ipt>alert(1)</script>'), '');
  assert.equal(stripHtmlTags('<script<style></style>>alert(1)</script>'), '');
  assert.equal(stripHtmlTags('<template<style></style>>alert(1)</template>'), '');
  assert.equal(
    stripHtmlTags('<script<style></style>-loader>safe</script-loader>'),
    'safe'
  );
});

test('depreciation engines: in-place array element replacement or id mutation invalidates model index cache', () => {
  const templateModel = depData.getAllModels()[0];
  assert.ok(templateModel, 'Must load a baseline EV depreciation model');

  const baseModelA = {
    ...templateModel,
    id: 'model-a',
    model_name: 'Model Alpha',
    msrp_krw_baseline: 50_000_000,
    net_purchase_price_krw: 45_000_000,
    battery_specs: {
      ...templateModel.battery_specs,
      chemistry: 'NCM 811',
    },
  };
  const baseModelB = {
    ...templateModel,
    id: 'model-b',
    model_name: 'Model Beta',
    msrp_krw_baseline: 70_000_000,
    net_purchase_price_krw: 65_000_000,
    battery_specs: {
      ...templateModel.battery_specs,
      chemistry: 'LFP',
    },
  };

  for (const engine of [depCalc, depData]) {
    const mutableModels = [
      { ...baseModelA },
      { ...baseModelB },
    ];

    const r1 = engine.calculateDepreciation(
      { modelId: 'model-a', years: 3, priceBasis: 'msrp' },
      { models: mutableModels }
    );
    assert.equal(r1.model.id, 'model-a');
    assert.equal(r1.model.model_name, 'Model Alpha');
    assert.equal(r1.basePurchasePriceKrw, 50_000_000);

    // Replace element in place with same array reference and length
    mutableModels[0] = {
      ...baseModelA,
      id: 'model-c',
      model_name: 'Model Gamma',
      msrp_krw_baseline: 90_000_000,
      net_purchase_price_krw: 85_000_000,
    };

    const r2 = engine.calculateDepreciation(
      { modelId: 'model-c', years: 3, priceBasis: 'msrp' },
      { models: mutableModels }
    );
    assert.equal(r2.model.id, 'model-c');
    assert.equal(r2.model.model_name, 'Model Gamma');
    assert.equal(r2.basePurchasePriceKrw, 90_000_000);

    // Also mutate id in place on the existing element reference
    mutableModels[1].id = 'model-d';
    const sim = engine.simulateBatteryHealth(
      { modelId: 'model-d', years: 4 },
      undefined,
      undefined,
      { models: mutableModels }
    );
    assert.equal(sim.chemistry, 'LFP');
    assert.equal(depCalc.findModelById(mutableModels, 'model-b'), undefined);
    assert.equal(depCalc.findModelById(mutableModels, 'model-d')?.model_name, 'Model Beta');
  }
});

test('DepreciationCalculatorClient: formatChartPriceValue matches Y-axis thresholds across 원, 만, and 억 scales', () => {
  const formatPriceSrc = extractDeclFromTsx(
    depreciationClientSrc,
    'DepreciationCalculatorClient.tsx',
    'formatChartPriceValue'
  );
  const { formatChartPriceValue } = compileAndRunModule(formatPriceSrc);

  // Sub-50,000 KRW renders in 원 (no '0만 원' rounding collapse)
  assert.equal(formatChartPriceValue(3_200, 4_000, 'bar'), '3,200원');
  assert.equal(formatChartPriceValue(3_200, 4_000, 'full'), '3,200원');
  assert.equal(formatChartPriceValue(0, 4_000, 'full'), '0원');
  assert.equal(formatChartPriceValue(0.6, 1, 'bar'), '0.6원');

  // Standard 50,000 .. <1,000,000,000 KRW renders in 만 / 만 원
  assert.equal(formatChartPriceValue(32_500_000, 50_000_000, 'bar'), '3,250만');
  assert.equal(formatChartPriceValue(32_500_000, 50_000_000, 'full'), '3,250만 원');

  // 10억+ (>= 1,000,000,000 KRW) renders in 억 / 억 원
  assert.equal(formatChartPriceValue(1_500_000_000, 2_000_000_000, 'bar'), '15억');
  assert.equal(formatChartPriceValue(1_500_000_000, 2_000_000_000, 'full'), '15억 원');
  assert.equal(formatChartPriceValue(800_000_000, 2_000_000_000, 'bar'), '80,000만');

  // Verify SVG bars, tooltips, and SR table use formatChartPriceValue
  assert.ok(depreciationClientSrc.includes("formatChartPriceValue(safeEvPrice, currentPurchasePrice, 'bar')"));
  assert.ok(depreciationClientSrc.includes("formatChartPriceValue(safeEvPrice, currentPurchasePrice, 'full')"));
  assert.ok(depreciationClientSrc.includes("formatChartPriceValue(safeEvAvgPrice, currentPurchasePrice, 'full')"));
  assert.ok(depreciationClientSrc.includes("formatChartPriceValue(safeIcePrice, currentPurchasePrice, 'full')"));
  assert.ok(depreciationClientSrc.includes("formatChartPriceValue(pt.evResidualPriceKrw, currentPurchasePrice, 'full')"));
});

test('RecallPortalClient: pagination buttons satisfy WCAG 2.5.3 Label in Name', () => {
  // Battery "더보기" & "전체 보기" (table + card views -> 2 occurrences each)
  const batteryMoreMatches = recallClientSrc.match(
    /aria-label=\{`배터리 차종 더보기 \(\+\$\{Math\.min\(PAGE_SIZE_BATTERIES, filteredBatteryProfiles\.length - visibleBatteryCount\)\}개\)[^`]*`\}/g
  );
  assert.equal(batteryMoreMatches?.length, 2, 'Both battery views must include (+N개) in 더보기 aria-label');

  const batteryAllMatches = recallClientSrc.match(
    /aria-label=\{`배터리 차종 전체 보기 \(\$\{filteredBatteryProfiles\.length\}개 차종\)`\}/g
  );
  assert.equal(batteryAllMatches?.length, 2, 'Both battery views must include exact visible text in 전체 보기 aria-label');

  // Recall "더보기" & "전체 보기" (table + card views -> 2 occurrences each)
  const recallMoreMatches = recallClientSrc.match(
    /aria-label=\{`리콜 캠페인 더보기 \(\+\$\{Math\.min\(PAGE_SIZE_RECALLS, filteredRecalls\.length - visibleRecallCount\)\}건\)[^`]*`\}/g
  );
  assert.equal(recallMoreMatches?.length, 2, 'Both recall views must include (+N건) in 더보기 aria-label');

  const recallAllMatches = recallClientSrc.match(
    /aria-label=\{`리콜 캠페인 전체 보기 \(\$\{filteredRecalls\.length\}건 리콜\)`\}/g
  );
  assert.equal(recallAllMatches?.length, 2, 'Both recall views must include exact visible text in 전체 보기 aria-label');
});

test('AdminDashboardClient: category tabs and source filters satisfy WCAG 2.5.3 Label in Name', () => {
  assert.ok(
    adminClientSrc.includes('aria-label={`${tab.label} ${count}건 (카테고리)`}'),
    'Category tab aria-label must keep `${tab.label} ${count}` contiguous'
  );
  assert.equal(
    adminClientSrc.includes('aria-label={`${tab.label} 카테고리 (${count}건)`}'),
    false,
    'Old mismatched category tab aria-label must be removed'
  );

  assert.ok(
    adminClientSrc.includes('aria-label={`${src.label} ${count}건 (필터)`}'),
    'Source filter aria-label must keep `${src.label} ${count}` contiguous'
  );
  assert.equal(
    adminClientSrc.includes('aria-label={`${src.label} 필터 (${count}건)`}'),
    false,
    'Old mismatched source filter aria-label must be removed'
  );
});
