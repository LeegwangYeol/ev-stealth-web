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
const REL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
const RECALL_DB_PATH = path.join(PROJECT_ROOT, 'src/data/ev_recall_database.json');

const recallSource = fs.readFileSync(RECALL_CLIENT_PATH, 'utf-8');
const relSource = fs.readFileSync(REL_CLIENT_PATH, 'utf-8');
const recallDb = JSON.parse(fs.readFileSync(RECALL_DB_PATH, 'utf-8'));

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

test('RecallPortalClient: all form input and select controls meet WCAG 1.4.11 >= 3:1 border contrast', () => {
  const SLATE_500 = [100, 116, 139]; // #64748b
  const SLATE_700 = [51, 65, 85];    // #334155
  const SLATE_900 = [15, 23, 42];    // #0f172a
  const SLATE_950 = [2, 6, 23];      // #020617

  // Verify the contrast math for border-slate-500 vs bg-slate-900 and bg-slate-950
  assert.ok(contrastRatio(SLATE_700, SLATE_900) < 3.0, 'Sanity check: border-slate-700 fails 3:1 against bg-slate-900');
  assert.ok(contrastRatio(SLATE_700, SLATE_950) < 3.0, 'Sanity check: border-slate-700 fails 3:1 against bg-slate-950');
  assert.ok(contrastRatio(SLATE_500, SLATE_900) >= 3.0, 'border-slate-500 must achieve >= 3:1 against bg-slate-900');
  assert.ok(contrastRatio(SLATE_500, SLATE_950) >= 3.0, 'border-slate-500 must achieve >= 3:1 against bg-slate-950');

  const controlIds = [
    'vin-input',
    'brand-select',
    'model-select',
    'year-select',
    'battery-search-input',
    'recall-catalog-search-input',
    'recall-brand-filter',
  ];

  const sf = ts.createSourceFile('RecallPortalClient.tsx', recallSource, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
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
              classText = recallSource.slice(prop.initializer.getStart(sf), prop.initializer.getEnd());
            }
          }
        }
        if (idVal) {
          foundControls.set(idVal, { tagName, classText });
        }
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);

  for (const id of controlIds) {
    const info = foundControls.get(id);
    assert.ok(info, `Control #${id} must exist in RecallPortalClient.tsx`);
    assert.ok(
      info.classText.includes('border-slate-500'),
      `Control #${id} must use border-slate-500 for WCAG 1.4.11 >= 3:1 contrast (got ${info.classText})`
    );
    assert.equal(
      info.classText.includes('border-slate-700'),
      false,
      `Control #${id} must not use low-contrast border-slate-700`
    );
  }
});

test('RecallPortalClient: resolveAlignedBrandAndModel & handleSelectFromParams synchronize Mode B select and checkResult', async () => {
  const { getDistinctBrands, getModelsForBrand, checkRecallsByModel } = await import(
    '../src/lib/recallCalculations.ts'
  );
  const helperSrc = extractFunctionFromTsx(
    recallSource,
    'RecallPortalClient.tsx',
    'resolveAlignedBrandAndModel'
  );
  const { resolveAlignedBrandAndModel } = compileAndRunModule(`export ${helperSrc}`, {
    getModelsForBrand,
  });

  const availableBrands = getDistinctBrands(recallDb);
  assert.ok(availableBrands.includes('테슬라'), 'Recall DB must include 테슬라');

  // 1. Known brand + unrecognized model (e.g. ?brand=tesla&model=Cybertruck)
  const teslaModels = getModelsForBrand('테슬라', recallDb);
  assert.ok(teslaModels.length > 0 && !teslaModels.includes('Cybertruck'));
  const alignedUnrecognized = resolveAlignedBrandAndModel('테슬라', 'Cybertruck', availableBrands, recallDb);
  assert.equal(alignedUnrecognized.brand, '테슬라');
  assert.equal(alignedUnrecognized.model, teslaModels[0]);
  const checkRes = checkRecallsByModel(alignedUnrecognized.brand, alignedUnrecognized.model, undefined, recallDb);
  assert.equal(checkRes.decodedBrand, '테슬라');
  assert.equal(checkRes.decodedModel, alignedUnrecognized.model);

  // 2. Known brand + recognized model preserves exact selection
  const hyundaiModels = getModelsForBrand('현대자동차', recallDb);
  assert.ok(hyundaiModels.length > 0);
  const alignedExact = resolveAlignedBrandAndModel('현대자동차', hyundaiModels[0], availableBrands, recallDb);
  assert.equal(alignedExact.brand, '현대자동차');
  assert.equal(alignedExact.model, hyundaiModels[0]);

  // 3. Unknown brand falls back to first available brand and its first model
  const firstBrandModels = getModelsForBrand(availableBrands[0], recallDb);
  const alignedUnknownBrand = resolveAlignedBrandAndModel('MartianMotors', 'FlyingSaucer', availableBrands, recallDb);
  assert.equal(alignedUnknownBrand.brand, availableBrands[0]);
  assert.equal(alignedUnknownBrand.model, firstBrandModels[0] || '');

  // 4. Empty availableBrands falls back cleanly
  const alignedEmpty = resolveAlignedBrandAndModel('테슬라', 'Cybertruck', [], recallDb);
  assert.equal(alignedEmpty.brand, '');
  assert.equal(alignedEmpty.model, '');

  // 5. Verify handleSelectFromParams calls resolveAlignedBrandAndModel and passes aligned values
  const handlerMatch = recallSource.match(
    /const handleSelectFromParams = useCallback\([\s\S]*?\n\s*\);/
  );
  assert.ok(handlerMatch, 'Must find handleSelectFromParams in RecallPortalClient.tsx');
  assert.ok(
    handlerMatch[0].includes('resolveAlignedBrandAndModel(brand, model, availableBrands, initialDatabase)'),
    'handleSelectFromParams must align brand/model with available dropdown options'
  );
  assert.ok(
    handlerMatch[0].includes('setSelectedBrand(aligned.brand)') &&
      handlerMatch[0].includes('setSelectedModel(aligned.model)') &&
      handlerMatch[0].includes('checkRecallsByModel(aligned.brand, aligned.model, year, initialDatabase)'),
    'handleSelectFromParams must synchronize selectedBrand, selectedModel, and checkRecallsByModel'
  );
});

test('ReliabilityDashboardClient: Escape inside #brand-dsi-svg-tooltip dismisses tooltip without onFocus reopening it', () => {
  const sf = ts.createSourceFile(
    'ReliabilityDashboardClient.tsx',
    relSource,
    ts.ScriptTarget.ESNext,
    true,
    ts.ScriptKind.TSX
  );

  // Locate the Escape handler useEffect for brand-dsi-svg-tooltip
  let escapeEffectFnText = null;
  let barOnFocusFnText = null;

  function visit(node) {
    if (
      ts.isCallExpression(node) &&
      node.expression.getText(sf) === 'useEffect' &&
      node.arguments.length >= 1
    ) {
      const text = node.getText(sf);
      if (text.includes('brand-dsi-svg-tooltip') && text.includes('suppressTooltipOnFocusRef')) {
        escapeEffectFnText = node.arguments[0].getText(sf);
      }
    }
    if (ts.isJsxOpeningElement(node) && node.tagName.getText(sf) === 'g') {
      const text = node.getText(sf);
      if (text.includes('brand-dsi-bar-')) {
        for (const prop of node.attributes.properties) {
          if (ts.isJsxAttribute(prop) && prop.name.getText(sf) === 'onFocus' && prop.initializer && ts.isJsxExpression(prop.initializer)) {
            barOnFocusFnText = prop.initializer.expression.getText(sf);
          }
        }
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);

  assert.ok(escapeEffectFnText, 'Must find Escape useEffect referencing #brand-dsi-svg-tooltip and suppressTooltipOnFocusRef');
  assert.ok(barOnFocusFnText, 'Must find onFocus handler on brand-dsi-bar-* SVG <g> element');
  assert.ok(relSource.includes('const suppressTooltipOnFocusRef = React.useRef<boolean>(false);'));

  // Compile and simulate the exact Escape -> focus() -> onFocus sequence
  const brand = { id: 'tesla', name_ko: '테슬라', name_en: 'Tesla' };
  let hoveredSvgBrand = brand;
  const suppressTooltipOnFocusRef = { current: false };
  const listeners = new Map();
  let focusCallCount = 0;

  const { onFocus } = compileAndRunModule(
    `export const onFocus = ${barOnFocusFnText};`,
    {
      brand,
      suppressTooltipOnFocusRef,
      setHoveredSvgBrand: (val) => {
        hoveredSvgBrand = val;
      },
    }
  );

  const tooltipButton = { id: 'tooltip-filter-btn' };
  const tooltipEl = {
    contains: (el) => el === tooltipButton,
  };
  const barEl = {
    focus: () => {
      focusCallCount += 1;
      mockDocument.activeElement = barEl;
      onFocus();
    },
  };
  const mockDocument = {
    activeElement: tooltipButton,
    getElementById: (id) => {
      if (id === 'brand-dsi-svg-tooltip') return tooltipEl;
      if (id === 'brand-dsi-bar-tesla') return barEl;
      return null;
    },
  };
  const mockWindow = {
    addEventListener: (evt, fn) => listeners.set(evt, fn),
    removeEventListener: (evt, fn) => {
      if (listeners.get(evt) === fn) listeners.delete(evt);
    },
  };

  const { setupEscapeEffect } = compileAndRunModule(
    `export const setupEscapeEffect = ${escapeEffectFnText};`,
    {
      hoveredSvgBrandId: 'tesla',
      activeChartTab: 'brand_ranking',
      document: mockDocument,
      window: mockWindow,
      suppressTooltipOnFocusRef,
      setHoveredSvgBrand: (val) => {
        hoveredSvgBrand = val;
      },
    }
  );

  const cleanup = setupEscapeEffect();
  const keydownHandler = listeners.get('keydown');
  assert.ok(typeof keydownHandler === 'function', 'Escape listener must be registered');

  let defaultPrevented = false;
  keydownHandler({
    key: 'Escape',
    preventDefault: () => {
      defaultPrevented = true;
    },
  });

  assert.equal(defaultPrevented, true, 'Escape must call preventDefault()');
  assert.equal(focusCallCount, 1, 'Focus must return to the originating SVG bar');
  assert.equal(mockDocument.activeElement, barEl, 'activeElement must move to the originating SVG bar');
  assert.equal(hoveredSvgBrand, null, 'Tooltip must remain dismissed after returning focus to the SVG bar');
  assert.equal(suppressTooltipOnFocusRef.current, false, 'Ref guard must be reset after Escape handling');

  // Subsequent normal user Tab focus onto the bar must reopen the tooltip
  onFocus();
  assert.equal(hoveredSvgBrand, brand, 'Normal user focus on SVG bar must still open tooltip');

  // Even if focus() does not fire onFocus synchronously, finally block must reset the ref guard
  hoveredSvgBrand = brand;
  mockDocument.activeElement = tooltipButton;
  barEl.focus = () => {
    focusCallCount += 1;
  };
  keydownHandler({ key: 'Escape', preventDefault: () => {} });
  assert.equal(hoveredSvgBrand, null);
  assert.equal(suppressTooltipOnFocusRef.current, false, 'finally block must clear ref guard even if onFocus did not fire');

  if (typeof cleanup === 'function') cleanup();
});
