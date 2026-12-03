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

const ADMIN_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/secret-admin-reports/AdminDashboardClient.tsx');
const RECALL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/recall-portal/RecallPortalClient.tsx');
const REL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
const SANITIZE_URL_PATH = path.join(PROJECT_ROOT, 'src/lib/sanitizeUrl.ts');

const adminSource = fs.readFileSync(ADMIN_CLIENT_PATH, 'utf-8');
const recallSource = fs.readFileSync(RECALL_CLIENT_PATH, 'utf-8');
const relSource = fs.readFileSync(REL_CLIENT_PATH, 'utf-8');
const sanitizeUrlSource = fs.readFileSync(SANITIZE_URL_PATH, 'utf-8');

function extractFunctionFromTs(sourceText, fileName, funcName) {
  const sf = ts.createSourceFile(fileName, sourceText, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
  let matched = null;
  function visit(node) {
    if ((ts.isFunctionDeclaration(node) || ts.isFunctionExpression(node)) && node.name?.text === funcName) {
      matched = sourceText.slice(node.getStart(sf), node.getEnd());
      return;
    }
    if (!matched) ts.forEachChild(node, visit);
  }
  visit(sf);
  if (matched) return matched;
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

test('AdminDashboardClient: static badges avoid role="status" and filtered count uses a single persistent aria-live="polite" region', () => {
  // 1. getSeverityBadge must not mount role="status" on static severity pills
  const severityFn = extractFunctionFromTs(adminSource, 'AdminDashboardClient.tsx', 'getSeverityBadge');
  assert.equal(severityFn.includes('role="status"'), false, 'getSeverityBadge must not emit role="status"');
  assert.ok(severityFn.includes('<span className="sr-only">심각도: </span>'), 'Severity badges must keep sr-only prefix');

  // 2. DefectReportCard must not mount role="status" on static category badge
  const cardFn = extractFunctionFromTs(adminSource, 'AdminDashboardClient.tsx', 'DefectReportCard');
  assert.equal(cardFn.includes('role="status"'), false, 'DefectReportCard must not emit role="status" on category badge');

  // 3. No role="status" anywhere in AdminDashboardClient static badges/cards
  const roleStatusMatches = adminSource.match(/role="status"/g) || [];
  assert.equal(roleStatusMatches.length, 0, `Expected 0 role="status" attributes in AdminDashboardClient, found ${roleStatusMatches.length}`);

  // 4. Only ONE aria-live="polite" region should exist (the persistent sr-only filtered count announcement)
  const ariaLiveMatches = adminSource.match(/aria-live="polite"/g) || [];
  assert.equal(
    ariaLiveMatches.length,
    1,
    `Expected exactly 1 consolidated aria-live="polite" region in AdminDashboardClient, found ${ariaLiveMatches.length}`
  );
  assert.ok(
    adminSource.includes('aria-live="polite"\n          aria-atomic="true"\n          className="sr-only"'),
    'Consolidated aria-live="polite" region must be the persistent sr-only announcement'
  );
});

test('RecallPortalClient: interactive RecallCard accordions sit outside #search-result-section live region', () => {
  const start = recallSource.indexOf('id="search-result-section"');
  assert.ok(start !== -1, 'Must locate #search-result-section');
  const end = recallSource.indexOf('</section>', start);
  assert.ok(end !== -1, 'Must locate closing </section> of #search-result-section');
  const liveSectionHtml = recallSource.slice(start, end + '</section>'.length);

  assert.equal(
    liveSectionHtml.includes('<RecallCard'),
    false,
    'Interactive <RecallCard /> accordions must not be nested inside #search-result-section aria-live region'
  );
  assert.equal(
    liveSectionHtml.includes('배터리 안전 제원'),
    false,
    'Detailed battery profile card must live outside #search-result-section aria-live region'
  );
  assert.ok(
    recallSource.includes('<RecallCard\n                        key={campaign.id'),
    'Matched <RecallCard /> accordions must still render for valid check results'
  );
});

test('RecallPortalClient: handleVinChange resets vinBlurred, counter hint is non-live, and ?vin= truncates to 17 chars', () => {
  // 1. handleVinChange resets vinBlurred to false when editing resumes
  const vinChangeMatch = recallSource.match(/const handleVinChange = useCallback\([\s\S]*?\n  \}, \[initialDatabase\]\);/);
  assert.ok(vinChangeMatch, 'Must locate handleVinChange callback');
  assert.ok(
    vinChangeMatch[0].includes('setVinBlurred(false);'),
    'handleVinChange must reset vinBlurred to false so editing does not fire assertive alerts on every keystroke'
  );

  // 2. #vin-counter-hint must not have role="status" or aria-live="polite"
  const counterHintMatch = recallSource.match(/<p id="vin-counter-hint"[^>]*>/);
  assert.ok(counterHintMatch, 'Must locate #vin-counter-hint element');
  assert.equal(counterHintMatch[0].includes('role="status"'), false, '#vin-counter-hint must not have role="status"');
  assert.equal(counterHintMatch[0].includes('aria-live='), false, '#vin-counter-hint must not have aria-live');

  // 3. handleSelectVinFromParams truncates normalized VIN to 17 characters
  const paramsMatch = recallSource.match(/const handleSelectVinFromParams = useCallback\([\s\S]*?\n  \}, \[initialDatabase, focusResultSection\]\);/);
  assert.ok(paramsMatch, 'Must locate handleSelectVinFromParams callback');
  assert.ok(
    paramsMatch[0].includes('normalizeVinInput(vin, 17)'),
    'handleSelectVinFromParams must pass maxLength=17 to normalizeVinInput'
  );

  // Behavioral check on normalizeVinInput(..., 17)
  const sanitizeTextSrc = extractFunctionFromTs(sanitizeUrlSource, 'sanitizeUrl.ts', 'sanitizeText');
  const normalizeVinSrc = extractFunctionFromTs(recallSource, 'RecallPortalClient.tsx', 'normalizeVinInput');
  const { normalizeVinInput } = compileAndRunModule(
    `${sanitizeTextSrc}\nexport ${normalizeVinSrc}`
  );
  const longQueryVin = 'km8-kn4ae4nu123456-EXTRA999';
  assert.equal(normalizeVinInput(longQueryVin, 17), 'KM8KN4AE4NU123456');
  assert.equal(normalizeVinInput(longQueryVin, 17).length, 17);
});

test('ReliabilityDashboardClient: hover/focus visual tooltip containers do not use role="status" or aria-live', () => {
  // 1. Heatmap Cell Instant Hover Preview Tooltip
  const heatmapTooltipMatch = relSource.match(/\{\/\* Heatmap Cell Instant Hover Preview Tooltip \*\/\}[\s\S]{0,220}/);
  assert.ok(heatmapTooltipMatch, 'Must locate Heatmap Cell Instant Hover Preview Tooltip');
  assert.equal(heatmapTooltipMatch[0].includes('role="status"'), false, 'Heatmap hover tooltip must not use role="status"');
  assert.equal(heatmapTooltipMatch[0].includes('aria-live='), false, 'Heatmap hover tooltip must not use aria-live');

  // 2. Live SVG Bar Tooltip Card (#brand-dsi-svg-tooltip)
  const barTooltipMatch = relSource.match(/id="brand-dsi-svg-tooltip"[\s\S]{0,200}/);
  assert.ok(barTooltipMatch, 'Must locate #brand-dsi-svg-tooltip');
  assert.equal(barTooltipMatch[0].includes('role="status"'), false, 'SVG bar tooltip must not use role="status"');
  assert.equal(barTooltipMatch[0].includes('aria-live='), false, 'SVG bar tooltip must not use aria-live');

  // 3. Interactive Tooltip Popover for Active Category (Radar)
  const radarTooltipMatch = relSource.match(/\{\/\* Interactive Tooltip Popover for Active Category \*\/\}[\s\S]{0,220}/);
  assert.ok(radarTooltipMatch, 'Must locate Interactive Tooltip Popover for Active Category');
  assert.equal(radarTooltipMatch[0].includes('role="status"'), false, 'Radar category tooltip must not use role="status"');
  assert.equal(radarTooltipMatch[0].includes('aria-live='), false, 'Radar category tooltip must not use aria-live');
});
