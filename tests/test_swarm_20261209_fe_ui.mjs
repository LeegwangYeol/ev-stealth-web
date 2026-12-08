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

const RECALL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/recall-portal/RecallPortalClient.tsx');
const RECALL_DB_PATH = path.join(PROJECT_ROOT, 'src/data/ev_recall_database.json');
const DEP_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/depreciation-calculator/DepreciationCalculatorClient.tsx');
const REL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
const SUBSIDY_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/subsidy-tracker/SubsidyTrackerClient.tsx');

const recallSource = fs.readFileSync(RECALL_CLIENT_PATH, 'utf-8');
const recallDb = JSON.parse(fs.readFileSync(RECALL_DB_PATH, 'utf-8'));
const depSource = fs.readFileSync(DEP_CLIENT_PATH, 'utf-8');
const relSource = fs.readFileSync(REL_CLIENT_PATH, 'utf-8');
const subsidySource = fs.readFileSync(SUBSIDY_CLIENT_PATH, 'utf-8');

function extractFunctionFromTsx(sourceText, fileName, funcName) {
  const sf = ts.createSourceFile(fileName, sourceText, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
  for (const stmt of sf.statements) {
    if (ts.isFunctionDeclaration(stmt) && stmt.name?.text === funcName) {
      return sourceText.slice(stmt.getStart(sf), stmt.getEnd());
    }
  }
  throw new Error(`Function ${funcName} not found in ${fileName}`);
}

function extractConstFromTsx(sourceText, fileName, varName) {
  const sf = ts.createSourceFile(fileName, sourceText, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
  for (const stmt of sf.statements) {
    if (ts.isVariableStatement(stmt)) {
      for (const decl of stmt.declarationList.declarations) {
        if (ts.isIdentifier(decl.name) && decl.name.text === varName) {
          return sourceText.slice(stmt.getStart(sf), stmt.getEnd());
        }
      }
    }
  }
  throw new Error(`Const ${varName} not found in ${fileName}`);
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

test('RecallPortalClient: resolveBrand and resolveModelAndBrand resolve Korean/alias brand query params via normalizeManufacturer', async () => {
  const { normalizeManufacturer, getDistinctBrands, getModelsForBrand } = await import(
    '../src/lib/recallCalculations.ts'
  );
  const brandSynonymsSrc = extractConstFromTsx(recallSource, 'RecallPortalClient.tsx', 'BRAND_SYNONYMS');
  const normalizeSearchTextSrc = extractFunctionFromTsx(
    recallSource,
    'RecallPortalClient.tsx',
    'normalizeSearchText'
  );
  const resolveBrandSrc = extractFunctionFromTsx(recallSource, 'RecallPortalClient.tsx', 'resolveBrand');
  const resolveModelAndBrandSrc = extractFunctionFromTsx(
    recallSource,
    'RecallPortalClient.tsx',
    'resolveModelAndBrand'
  );

  const { resolveBrand, resolveModelAndBrand } = compileAndRunModule(
    `
      ${brandSynonymsSrc}
      ${normalizeSearchTextSrc}
      export ${resolveBrandSrc}
      export ${resolveModelAndBrandSrc}
    `,
    { normalizeManufacturer, getModelsForBrand }
  );

  const availableBrands = getDistinctBrands(recallDb);
  assert.ok(availableBrands.includes('현대자동차'));
  assert.ok(availableBrands.includes('쉐보레'));
  assert.ok(availableBrands.includes('BYD'));

  // Korean / alias brand query parameters previously missed by BRAND_SYNONYMS
  assert.equal(resolveBrand('현대차', availableBrands), '현대자동차');
  assert.equal(resolveBrand('현대차'.normalize('NFD'), availableBrands), '현대자동차');
  assert.equal(resolveBrand('비야디', availableBrands), 'BYD');
  assert.equal(resolveBrand('gm', availableBrands), '쉐보레');
  assert.equal(resolveBrand('GM', availableBrands), '쉐보레');
  assert.equal(resolveBrand('한국지엠', availableBrands), '쉐보레');
  assert.equal(resolveBrand('기아자동차', availableBrands), '기아');

  // resolveModelAndBrand works when only ?brand=... is provided
  for (const [alias, expectedCanonical] of [
    ['현대차', '현대자동차'],
    ['비야디', 'BYD'],
    ['gm', '쉐보레'],
  ]) {
    const resolved = resolveModelAndBrand(null, alias, recallDb, availableBrands);
    assert.ok(resolved, `resolveModelAndBrand(null, "${alias}") must not return null`);
    assert.equal(resolved.brand, expectedCanonical);
    assert.ok(resolved.model.length > 0);
  }

  // Prototype pollution and malformed input safety
  for (const bad of ['', '   ', 'constructor', '__proto__', 'toString', null, undefined, 123]) {
    assert.equal(resolveBrand(bad, availableBrands), undefined);
  }

  // Backward-compat: resolveBrand still succeeds if an external test extracts it without normalizeManufacturer
  const { resolveBrand: isolatedResolveBrand } = compileAndRunModule(`
    ${brandSynonymsSrc}
    export ${resolveBrandSrc}
  `);
  assert.equal(isolatedResolveBrand('현대'.normalize('NFD'), ['현대자동차', '테슬라']), '현대자동차');
  assert.equal(isolatedResolveBrand('tesla', ['현대자동차', '테슬라']), '테슬라');
});

test('DepreciationCalculatorClient: light and dark form controls satisfy WCAG 1.4.11 >= 3:1 border contrast', () => {
  const WHITE = [255, 255, 255];
  const SLATE_50 = [248, 250, 252];
  const SLATE_300 = [203, 213, 225];
  const SLATE_400 = [148, 163, 184];
  const SLATE_500 = [100, 116, 139];
  const SLATE_700 = [51, 65, 85];
  const SLATE_800 = [30, 41, 59];
  const SLATE_900 = [15, 23, 42];

  // Contrast math checks
  assert.ok(contrastRatio(SLATE_300, WHITE) < 3.0);
  assert.ok(contrastRatio(SLATE_300, SLATE_50) < 3.0);
  assert.ok(contrastRatio(SLATE_700, SLATE_800) < 3.0);
  assert.ok(contrastRatio(SLATE_700, SLATE_900) < 3.0);

  assert.ok(contrastRatio(SLATE_500, WHITE) >= 3.0, 'border-slate-500 on bg-white >= 3:1');
  assert.ok(contrastRatio(SLATE_500, SLATE_50) >= 3.0, 'border-slate-500 on bg-slate-50 >= 3:1');
  assert.ok(contrastRatio(SLATE_400, SLATE_800) >= 3.0, 'border-slate-400 on bg-slate-800 >= 3:1');
  assert.ok(contrastRatio(SLATE_400, SLATE_900) >= 3.0, 'border-slate-400 on bg-slate-900 >= 3:1');

  const sf = ts.createSourceFile(
    'DepreciationCalculatorClient.tsx',
    depSource,
    ts.ScriptTarget.ESNext,
    true,
    ts.ScriptKind.TSX
  );
  const foundControls = new Map();

  function visit(node) {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tagName = node.tagName.getText(sf);
      if (tagName === 'input' || tagName === 'select') {
        let idVal = null;
        let classText = '';
        for (const prop of node.attributes.properties) {
          if (ts.isJsxAttribute(prop)) {
            const name = prop.name.getText(sf);
            if (name === 'id' && prop.initializer && ts.isStringLiteral(prop.initializer)) {
              idVal = prop.initializer.text;
            } else if (name === 'className' && prop.initializer) {
              classText = depSource.slice(prop.initializer.getStart(sf), prop.initializer.getEnd());
            }
          }
        }
        if (idVal) foundControls.set(idVal, classText);
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);

  for (const lightId of ['vehicle-search-input', 'customPriceInputField', 'ice-displacement-select']) {
    const cls = foundControls.get(lightId);
    assert.ok(cls, `Light control #${lightId} must exist`);
    assert.ok(cls.includes('border-slate-500'), `#${lightId} must use border-slate-500`);
    assert.equal(cls.includes('border-slate-300'), false, `#${lightId} must not use border-slate-300`);
  }

  for (const darkId of ['nationalSubsidyInput', 'localSubsidyInput']) {
    const cls = foundControls.get(darkId);
    assert.ok(cls, `Dark control #${darkId} must exist`);
    assert.ok(cls.includes('border-slate-400'), `#${darkId} must use border-slate-400`);
    assert.equal(cls.includes('border-slate-700'), false, `#${darkId} must not use border-slate-700`);
  }
});

test('Interactive <button> components use phrasing content (<span>) instead of flow/block elements', () => {
  // 1. CategoryShareCard in ReliabilityDashboardClient.tsx: zero <div> or <p> inside <button>
  const catCardSrc = extractConstFromTsx(relSource, 'ReliabilityDashboardClient.tsx', 'CategoryShareCard');
  const catButtonMatch = catCardSrc.match(/<button[\s\S]*<\/button>/);
  assert.ok(catButtonMatch, 'CategoryShareCard must contain <button>');
  assert.equal(/<(div|p)\b/.test(catButtonMatch[0]), false, 'CategoryShareCard <button> must not contain <div> or <p>');
  assert.ok(catButtonMatch[0].includes('id={`cat-title-${cat.code}`}'));
  assert.ok(catButtonMatch[0].includes('id={`cat-desc-${cat.code}`}'));
  assert.ok(catButtonMatch[0].includes('id={`cat-cost-${cat.code}`}'));

  // 2. BrandRankingItem in ReliabilityDashboardClient.tsx: inner elements converted to <span> while preserving backward-compat header wrapper
  const brandItemSrc = extractConstFromTsx(relSource, 'ReliabilityDashboardClient.tsx', 'BrandRankingItem');
  const brandButtonMatch = brandItemSrc.match(/<button[\s\S]*<\/button>/);
  assert.ok(brandButtonMatch, 'BrandRankingItem must contain <button>');
  assert.equal(/<p\b/.test(brandButtonMatch[0]), false, 'BrandRankingItem <button> must not contain <p>');
  const divMatches = brandButtonMatch[0].match(/<div\b/g) || [];
  assert.equal(
    divMatches.length,
    1,
    'BrandRankingItem <button> should only retain the single test-pinned header container <div>; progress bar and inner flex groups must be <span>'
  );
  assert.ok(
    brandButtonMatch[0].includes('block w-full bg-slate-200 border border-slate-500 rounded-full'),
    'BrandRankingItem progress bar track must use <span className="block ...">'
  );

  // 3. RecallPortalClient sample VIN quick-select buttons: zero <div> or <p> inside <button>
  const vinBtnMatch = recallSource.match(
    /onClick=\{\(\) => item\.sample_full_vin && handleSelectSampleVin\(item\.sample_full_vin\)\}[\s\S]{0,1200}?<\/button>/
  );
  assert.ok(vinBtnMatch, 'Sample VIN <button> must exist');
  assert.equal(/<(div|p)\b/.test(vinBtnMatch[0]), false, 'Sample VIN <button> must not contain <div> or <p>');

  // 4. SubsidyTrackerClient alert tier filter buttons: zero <div> or <p> inside <button>
  const alertBtnMatch = subsidySource.match(
    /onClick=\{\(\) => onSelectAlertFilter\(key\)\}[\s\S]{0,1500}?<\/button>/
  );
  assert.ok(alertBtnMatch, 'Alert tier filter <button> must exist');
  assert.equal(/<(div|p)\b/.test(alertBtnMatch[0]), false, 'Alert tier filter <button> must not contain <div> or <p>');
});

test('ReliabilityDashboardClient: CATEGORY_KEYWORDS.DRIVING_POWERTRAIN includes iccu to align with resolveCategoryKey', () => {
  const catKeywordsSrc = extractConstFromTsx(relSource, 'ReliabilityDashboardClient.tsx', 'CATEGORY_KEYWORDS');
  const resolveCategoryKeySrc = extractFunctionFromTsx(
    relSource,
    'ReliabilityDashboardClient.tsx',
    'resolveCategoryKey'
  );
  const { CATEGORY_KEYWORDS, resolveCategoryKey } = compileAndRunModule(`
    export ${catKeywordsSrc}
    export ${resolveCategoryKeySrc}
  `);

  const categories = [
    { code: 'BATTERY_CHARGING', label_ko: '배터리·충전·BMS' },
    { code: 'DRIVING_POWERTRAIN', label_ko: '모터·감속기·ICCU 구동계' },
  ];

  const resolvedIccu = resolveCategoryKey('iccu', categories);
  assert.equal(resolvedIccu, 'DRIVING_POWERTRAIN');
  assert.ok(
    Array.isArray(CATEGORY_KEYWORDS[resolvedIccu]) &&
      CATEGORY_KEYWORDS[resolvedIccu].some((kw) => kw.toLowerCase() === 'iccu'),
    `CATEGORY_KEYWORDS.${resolvedIccu} must include 'iccu' so ?category=iccu matches ICCU-affected models`
  );
});

test('ReliabilityDashboardClient: HeatmapRow renders fallback <td> when heatmapYears is empty to match 3-column <thead>', () => {
  const heatmapRowSrc = extractConstFromTsx(relSource, 'ReliabilityDashboardClient.tsx', 'HeatmapRow');
  assert.ok(
    heatmapRowSrc.includes('heatmapYears.length === 0'),
    'HeatmapRow must handle heatmapYears.length === 0'
  );
  const fallbackMatch = heatmapRowSrc.match(/heatmapYears\.length === 0 \? \(\s*<td[\s\S]*?<\/td>/);
  assert.ok(
    fallbackMatch,
    'HeatmapRow must render a fallback <td> cell when heatmapYears.length === 0 to match 3-column thead (모델명, 브랜드, 연식)'
  );
  assert.ok(
    fallbackMatch[0].includes('연식별 데이터 없음'),
    'Fallback <td> must include accessible sr-only text for screen readers'
  );
});
