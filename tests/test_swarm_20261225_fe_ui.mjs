/**
 * tests/test_swarm_20261225_fe_ui.mjs
 * Regression tests for verified frontend_components fixes:
 * 1. PdiChecklistClient: loadChecklistFromStorage clears 'unavailable' lastStorageError when sessionStorage fallback succeeds.
 * 2. DepreciationCalculatorClient: handleBrandTabKeyDown and handleSliderKeyDown ignore modified keys (ctrlKey/metaKey/altKey).
 * 3. RecallPortalClient: resolveModelAndBrand enforces model-number/attached-digit collision guards (iX3 != iX).
 * 4. RecallPortalClient & ReliabilityDashboardClient: cross-portal links pass &brand= and uncatalogued models surface 0-recall Mode B results.
 * 5. RecallPortalClient: MODEL_YEAR_OPTIONS includes 2017 so 2017 Bolt EV / ?year=2017 works end-to-end.
 */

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

const PDI_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/pdi-checklist/PdiChecklistClient.tsx');
const DEP_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/depreciation-calculator/DepreciationCalculatorClient.tsx');
const RECALL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/recall-portal/RecallPortalClient.tsx');
const REL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
const SANITIZE_URL_PATH = path.join(PROJECT_ROOT, 'src/lib/sanitizeUrl.ts');
const RECALL_DB_PATH = path.join(PROJECT_ROOT, 'src/data/ev_recall_database.json');
const REL_DATA_PATH = path.join(PROJECT_ROOT, 'src/data/ev_reliability_trends.json');

const pdiSource = fs.readFileSync(PDI_CLIENT_PATH, 'utf-8');
const depSource = fs.readFileSync(DEP_CLIENT_PATH, 'utf-8');
const recallSource = fs.readFileSync(RECALL_CLIENT_PATH, 'utf-8');
const relSource = fs.readFileSync(REL_CLIENT_PATH, 'utf-8');
const sanitizeSource = fs.readFileSync(SANITIZE_URL_PATH, 'utf-8');
const recallDb = JSON.parse(fs.readFileSync(RECALL_DB_PATH, 'utf-8'));
const relData = JSON.parse(fs.readFileSync(REL_DATA_PATH, 'utf-8'));

function extractFunctionFromTsx(sourceText, fileName, funcName) {
  const sf = ts.createSourceFile(fileName, sourceText, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
  for (const stmt of sf.statements) {
    if (ts.isFunctionDeclaration(stmt) && stmt.name?.text === funcName) {
      return sourceText.slice(stmt.getStart(sf), stmt.getEnd());
    }
  }
  throw new Error(`Function ${funcName} not found in ${fileName}`);
}

function extractConstFromTsx(sourceText, fileName, constName) {
  const sf = ts.createSourceFile(fileName, sourceText, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
  for (const stmt of sf.statements) {
    if (ts.isVariableStatement(stmt)) {
      for (const decl of stmt.declarationList.declarations) {
        if (ts.isIdentifier(decl.name) && decl.name.text === constName) {
          return sourceText.slice(stmt.getStart(sf), stmt.getEnd());
        }
      }
    }
  }
  throw new Error(`Const ${constName} not found in ${fileName}`);
}

function compileAndRunModule(tsCode, context = {}) {
  const jsCode = ts.transpileModule(tsCode, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.React,
    },
  }).outputText;
  const mod = { exports: {} };
  const sandbox = {
    module: mod,
    exports: mod.exports,
    console,
    ...context,
  };
  vm.runInNewContext(jsCode, sandbox);
  return mod.exports;
}

function createMemoryStorage() {
  const store = new Map();
  return {
    getItem(k) {
      return store.has(k) ? store.get(k) : null;
    },
    setItem(k, v) {
      store.set(k, String(v));
    },
    removeItem(k) {
      store.delete(k);
    },
    clear() {
      store.clear();
    },
  };
}

function runPdiMountEffect(windowMock) {
  const sanitizeJs = ts.transpileModule(sanitizeSource, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const pdiJs = ts.transpileModule(pdiSource, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.React },
  }).outputText;

  const loadMod = (code, extraModules = {}, winObj = {}) => {
    const mod = { exports: {} };
    const fn = new Function('require', 'module', 'exports', 'window', 'document', code);
    const states = [];
    let stateCursor = 0;
    const effects = [];
    const localRequire = (id) => {
      if (id in extraModules) return extraModules[id];
      if (id === 'react') {
        const reactObj = {
          memo: (c) => c,
          createElement: () => null,
          Fragment: () => null,
          useRef: (init) => ({ current: init }),
          useState: (init) => {
            const idx = stateCursor++;
            if (!(idx in states)) states[idx] = init;
            const setter = (val) => {
              states[idx] = typeof val === 'function' ? val(states[idx]) : val;
            };
            return [states[idx], setter];
          },
          useEffect: (eff, deps) => {
            effects.push({ eff, deps });
          },
          useMemo: (f) => f(),
          useCallback: (f) => f,
        };
        return { default: reactObj, ...reactObj };
      }
      if (id === 'next/link') return () => null;
      throw new Error(`Unexpected require: ${id}`);
    };
    fn(localRequire, mod, mod.exports, winObj, { getElementById: () => null });
    return { exports: mod.exports, states, effects, resetCursor: () => { stateCursor = 0; } };
  };

  const sanitizeMod = loadMod(sanitizeJs, {}, windowMock).exports;
  const prevWin = globalThis.window;
  const prevDoc = globalThis.document;
  globalThis.window = windowMock;
  globalThis.document = { getElementById: () => null };
  try {
    const loaded = loadMod(pdiJs, { '@/lib/sanitizeUrl': sanitizeMod }, windowMock);
    const PdiChecklistClient = loaded.exports.default;
    // Render once to capture useState slots and mount useEffect
    PdiChecklistClient();
    // Run mount effect (second useEffect: setMounted, setStorageType, loadChecklistFromStorage, setStorageError)
    assert.ok(loaded.effects.length >= 2, 'Expected mount effects');
    loaded.effects[1].eff();
    return {
      // State order in PdiChecklistClient: 0: items, 1: mounted, 2: storageType, 3: storageError
      mounted: loaded.states[1],
      storageType: loaded.states[2],
      storageError: loaded.states[3],
      items: loaded.states[0],
      exports: loaded.exports,
    };
  } finally {
    globalThis.window = prevWin;
    globalThis.document = prevDoc;
  }
}

test('PdiChecklistClient: sessionStorage fallback clears unavailable localStorage error on mount', () => {
  const throwingStorage = {
    getItem() {
      throw new Error('SecurityError');
    },
    setItem() {
      throw new Error('SecurityError');
    },
    removeItem() {
      throw new Error('SecurityError');
    },
  };

  // 1. localStorage throws SecurityError, sessionStorage is accessible and empty
  const sessionOkEmpty = createMemoryStorage();
  const resEmpty = runPdiMountEffect({
    localStorage: throwingStorage,
    sessionStorage: sessionOkEmpty,
  });
  assert.equal(resEmpty.mounted, true);
  assert.equal(resEmpty.storageType, 'sessionStorage');
  assert.equal(
    resEmpty.storageError,
    null,
    'storageError must be null when sessionStorage fallback succeeds empty'
  );

  // 2. localStorage throws SecurityError, sessionStorage has saved valid state
  const sessionOkSaved = createMemoryStorage();
  sessionOkSaved.setItem('ev_pdi_checklist_state_v1', JSON.stringify(['1']));
  const resSaved = runPdiMountEffect({
    localStorage: throwingStorage,
    sessionStorage: sessionOkSaved,
  });
  assert.equal(resSaved.storageType, 'sessionStorage');
  assert.equal(
    resSaved.storageError,
    null,
    'storageError must be null when sessionStorage fallback restores saved items'
  );
  assert.equal(resSaved.items.find((i) => i.id === '1')?.checked, true);

  // 3. Both localStorage and sessionStorage throw SecurityError -> memory + unavailable
  const resBothBlocked = runPdiMountEffect({
    localStorage: throwingStorage,
    sessionStorage: throwingStorage,
  });
  assert.equal(resBothBlocked.storageType, 'memory');
  assert.equal(resBothBlocked.storageError, 'unavailable');

  // 4. Corrupted localStorage JSON + empty sessionStorage still surfaces 'corrupted'
  const localCorrupted = createMemoryStorage();
  localCorrupted.setItem('ev_pdi_checklist_state_v1', '{broken-json');
  const resCorrupted = runPdiMountEffect({
    localStorage: localCorrupted,
    sessionStorage: createMemoryStorage(),
  });
  assert.equal(resCorrupted.storageType, 'localStorage');
  assert.equal(resCorrupted.storageError, 'corrupted');
});

test('DepreciationCalculatorClient: handleBrandTabKeyDown and handleSliderKeyDown allow modified OS/browser shortcuts', () => {
  const brandMatch = depSource.match(
    /const handleBrandTabKeyDown = useCallback\(([\s\S]*?)\n  \}, \[brands\]\);/
  );
  assert.ok(brandMatch, 'Must locate handleBrandTabKeyDown');
  assert.ok(
    brandMatch[1].includes('if (e.ctrlKey || e.metaKey || e.altKey) return;'),
    'handleBrandTabKeyDown must bail out when ctrlKey, metaKey, or altKey is pressed'
  );

  const sliderMatch = depSource.match(
    /const handleSliderKeyDown = useCallback\(\s*([\s\S]*?)\n  \);/
  );
  assert.ok(sliderMatch, 'Must locate handleSliderKeyDown');
  assert.ok(
    sliderMatch[1].includes('if (e.ctrlKey || e.metaKey || e.altKey) return;'),
    'handleSliderKeyDown must bail out when ctrlKey, metaKey, or altKey is pressed'
  );

  // Behavioral check by extracting the callback arrow functions via TS AST
  const sf = ts.createSourceFile('DepreciationCalculatorClient.tsx', depSource, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
  const extractCallbackArrow = (varName) => {
    let found = null;
    const visit = (node) => {
      if (found) return;
      if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.name.text === varName && node.initializer && ts.isCallExpression(node.initializer)) {
        found = depSource.slice(node.initializer.arguments[0].getStart(sf), node.initializer.arguments[0].getEnd());
        return;
      }
      ts.forEachChild(node, visit);
    };
    visit(sf);
    return found;
  };
  const brandFnSrc = extractCallbackArrow('handleBrandTabKeyDown');
  const sliderFnSrc = extractCallbackArrow('handleSliderKeyDown');
  assert.ok(brandFnSrc && sliderFnSrc, 'Must extract callback arrow functions');
  let selectedBrand = 'hyundai';
  let sliderVal = 3;
  let preventCount = 0;

  const { brandHandler, sliderHandler } = compileAndRunModule(
    `
    const brands = [{ id: 'hyundai' }, { id: 'kia' }, { id: 'tesla' }];
    export const brandHandler = ${brandFnSrc};
    export const sliderHandler = ${sliderFnSrc};
    `,
    {
      document: { getElementById: () => null },
      setSelectedBrand: (b) => {
        selectedBrand = b;
      },
    }
  );

  const makeEvt = (key, mods = {}) => ({
    key,
    ctrlKey: Boolean(mods.ctrlKey),
    metaKey: Boolean(mods.metaKey),
    altKey: Boolean(mods.altKey),
    preventDefault() {
      preventCount += 1;
    },
  });

  // Modified keys must NOT call preventDefault or mutate state
  for (const mod of [{ altKey: true }, { metaKey: true }, { ctrlKey: true }]) {
    brandHandler(makeEvt('ArrowLeft', mod), 0);
    brandHandler(makeEvt('Home', mod), 1);
    sliderHandler(makeEvt('ArrowRight', mod), sliderVal, 1, 5, 0.5, 1, (v) => {
      sliderVal = v;
    });
    sliderHandler(makeEvt('PageUp', mod), sliderVal, 1, 5, 0.5, 1, (v) => {
      sliderVal = v;
    });
  }
  assert.equal(preventCount, 0, 'Modified key combinations must not be prevented');
  assert.equal(selectedBrand, 'hyundai');
  assert.equal(sliderVal, 3);

  // Unmodified keys DO call preventDefault and navigate/step normally
  brandHandler(makeEvt('ArrowRight'), 0);
  assert.equal(selectedBrand, 'kia');
  sliderHandler(makeEvt('ArrowRight'), sliderVal, 1, 5, 0.5, 1, (v) => {
    sliderVal = v;
  });
  assert.equal(sliderVal, 3.5);
  assert.equal(preventCount, 2);
});

test('RecallPortalClient: resolveModelAndBrand blocks iX3 -> iX collision and preserves valid matches', async () => {
  const {
    normalizeManufacturer,
    getDistinctBrands,
    getModelsForBrand,
    isModelMatchForCampaign,
    checkRecallsByModel,
  } = await import('../src/lib/recallCalculations.ts');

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

  const { resolveModelAndBrand } = compileAndRunModule(
    `
      ${brandSynonymsSrc}
      ${normalizeSearchTextSrc}
      export ${resolveBrandSrc}
      export ${resolveModelAndBrandSrc}
    `,
    { normalizeManufacturer, getModelsForBrand, isModelMatchForCampaign }
  );

  const availableBrands = getDistinctBrands(recallDb);

  // 1. BMW iX3 must never resolve to BMW iX (with or without brand param)
  assert.equal(
    resolveModelAndBrand('iX3 (iX3 M Sport)', null, recallDb, availableBrands),
    null,
    'Uncatalogued iX3 without brand must not falsely resolve to BMW iX'
  );
  const ix3WithBrand = resolveModelAndBrand('iX3 (iX3 M Sport)', 'BMW', recallDb, availableBrands);
  assert.equal(ix3WithBrand?.brand, 'BMW');
  assert.equal(ix3WithBrand?.model, 'iX3 (iX3 M Sport)');

  // Verify checkRecallsByModel returns 0 recalls (SAFE) for uncatalogued iX3, G80, Seal
  for (const [brand, model] of [
    ['BMW', 'iX3 (iX3 M Sport)'],
    ['제네시스', 'G80 전동화 모델 (Electrified G80)'],
    ['BYD', '씰 (Seal)'],
  ]) {
    const brandModels = getModelsForBrand(brand, recallDb);
    assert.equal(brandModels.includes(model), false, `${model} is uncatalogued in recallDb`);
    const res = checkRecallsByModel(brand, model, undefined, recallDb);
    assert.equal(res.valid, true);
    assert.equal(res.recalls.length, 0, `${model} must have 0 recalls`);
    assert.equal(res.overallRiskGrade, 'SAFE');
  }

  // 2. Valid models from ev_reliability_trends.json still resolve accurately
  const expectedResolutions = [
    ['아이오닉 5 (Ioniq 5)', '현대자동차', '현대자동차', '아이오닉 5'],
    ['아이오닉 6 (Ioniq 6)', '현대자동차', '현대자동차', '아이오닉 6'],
    ['EQE (EQE 350+ / 300)', '메르세데스-벤츠', '메르세데스-벤츠', 'EQE 350+'],
    ['i4 (i4 eDrive40 / M50)', 'BMW', 'BMW', 'i4 eDrive40 / M50'],
    ['볼트 EV (Bolt EV)', 'GM 쉐보레', '쉐보레', '볼트 EV'],
    ['아토 3 (Atto 3)', '비야디 (BYD)', 'BYD', '아토 3 (Atto 3)'],
  ];
  for (const [modelName, brandName, expBrand, expModel] of expectedResolutions) {
    const resolved = resolveModelAndBrand(modelName, brandName, recallDb, availableBrands);
    assert.equal(resolved?.brand, expBrand);
    assert.equal(resolved?.model, expModel);
  }
});

test('RecallPortalClient & ReliabilityDashboardClient: cross-portal &brand= links, 0-recall fallback, and 2017 year option', async () => {
  // 1. ReliabilityDashboardClient links pass &brand= for both heatmap dialog and model cards
  assert.ok(
    relSource.includes(
      'href={`/recall-portal?model=${encodeURIComponent(hoveredCell.modelName || \'\')}&brand=${encodeURIComponent(hoveredCell.brandName || \'\')}`}'
    ),
    'Heatmap dialog link must pass &brand= query parameter'
  );
  assert.ok(
    relSource.includes(
      'href={`/recall-portal?model=${encodeURIComponent(model.name || \'\')}&brand=${encodeURIComponent(model.brand_name_ko || \'\')}`}'
    ),
    'Model card link must pass &brand= query parameter'
  );

  // Verify every model in ev_reliability_trends.json belongs to a brand whose name_ko resolves via resolveBrand
  const { normalizeManufacturer, getDistinctBrands, checkRecallsByModel } = await import(
    '../src/lib/recallCalculations.ts'
  );
  const brandSynonymsSrc = extractConstFromTsx(recallSource, 'RecallPortalClient.tsx', 'BRAND_SYNONYMS');
  const resolveBrandSrc = extractFunctionFromTsx(recallSource, 'RecallPortalClient.tsx', 'resolveBrand');
  const { resolveBrand } = compileAndRunModule(
    `${brandSynonymsSrc}\nexport ${resolveBrandSrc}`,
    { normalizeManufacturer }
  );
  const availableBrands = getDistinctBrands(recallDb);
  for (const b of relData.brands) {
    assert.ok(
      resolveBrand(b.name_ko, availableBrands),
      `Reliability brand "${b.name_ko}" must resolve cleanly in RecallPortalClient`
    );
  }

  // 2. MODEL_YEAR_OPTIONS includes 2017 and Bolt EV 2017 matches GM fire campaign
  const yearOptionsSrc = extractConstFromTsx(recallSource, 'RecallPortalClient.tsx', 'MODEL_YEAR_OPTIONS');
  const { MODEL_YEAR_OPTIONS } = compileAndRunModule(`export ${yearOptionsSrc}`);
  assert.ok(MODEL_YEAR_OPTIONS.includes(2017), 'MODEL_YEAR_OPTIONS must include 2017');
  const bolt2017 = checkRecallsByModel('쉐보레', '볼트 EV', 2017, recallDb);
  assert.ok(
    bolt2017.recalls.some((r) => r.id === 'RC-2021-GM-BOLT-FIRE'),
    '2017 Bolt EV must match RC-2021-GM-BOLT-FIRE'
  );

  // 3. SearchParamsWatcher handles uncatalogued ?model= (when resolveModelAndBrand returns null or !isCatalogued)
  assert.ok(
    recallSource.includes('isCatalogued') &&
      recallSource.includes("checkRecallsByModel(brand || '미확인 브랜드', model, year, initialDatabase)"),
    'RecallPortalClient must surface 0-recall Mode B result for uncatalogued ?model= queries'
  );
});
