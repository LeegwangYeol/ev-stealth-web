import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

import { resolveBrandReliability } from '../src/lib/reliabilityCalculations.ts';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');
const REL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
const relSource = fs.readFileSync(REL_CLIENT_PATH, 'utf-8');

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

test('resolveBrandId & resolveCategoryKey safely guard non-string and malformed inputs', () => {
  const brandFnSrc = extractFunctionFromTsx(relSource, 'ReliabilityDashboardClient.tsx', 'resolveBrandId');
  const catFnSrc = extractFunctionFromTsx(relSource, 'ReliabilityDashboardClient.tsx', 'resolveCategoryKey');

  const { resolveBrandId, resolveCategoryKey } = compileAndRunModule(
    `${brandFnSrc}\nexport ${catFnSrc}`,
    { resolveBrandReliability }
  );

  for (const bad of [null, undefined, 123, {}, [], true, '', '   ']) {
    assert.equal(resolveBrandId(bad, []), null);
    assert.equal(resolveCategoryKey(bad, []), null);
  }

  assert.equal(resolveBrandId('all', []), 'ALL');
  assert.equal(resolveCategoryKey('all', []), 'ALL');
  assert.equal(resolveCategoryKey('battery_charging', [{ code: 'BATTERY_CHARGING', label_ko: '배터리' }]), 'BATTERY_CHARGING');
});

test('ReliabilityDashboardClient enforces consistent [0, 100] clamping and finite year checks', () => {
  assert.ok(
    relSource.includes("typeof y.year === 'number' && Number.isFinite(y.year)"),
    'allModels year range indexing must guard against NaN/Infinity years'
  );
  assert.ok(
    relSource.includes('const CATEGORY_KEYWORD_ENTRIES = Object.entries(CATEGORY_KEYWORDS);'),
    'CATEGORY_KEYWORD_ENTRIES must be hoisted out of nested allModels loop'
  );
  assert.ok(
    relSource.includes('Math.max(0, Math.floor(brand.total_reports)) + 0'),
    'Brand DSI SVG bar must clamp and floor total_reports consistently with tooltip'
  );
  assert.ok(
    relSource.includes('const safeCritRate = Number.isFinite(brand.critical_issue_rate)'),
    'Brand DSI SVG bar must clamp critical_issue_rate to [0, 100]'
  );
  assert.ok(
    relSource.includes('const safeShare = Number.isFinite(cat.industry_share_pct) ? Math.min(100, Math.max(0, cat.industry_share_pct)) + 0 : 0;'),
    'Category proportional bar must clamp industry_share_pct to [0, 100]'
  );
});
