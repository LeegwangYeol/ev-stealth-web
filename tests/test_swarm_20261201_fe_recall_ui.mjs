import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');
const RECALL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/recall-portal/RecallPortalClient.tsx');

const recallSource = fs.readFileSync(RECALL_CLIENT_PATH, 'utf8');

function extractFunctionFromTsx(source, fileName, funcName) {
  const sf = ts.createSourceFile(fileName, source, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
  let extracted = null;
  function visit(node) {
    if (ts.isFunctionDeclaration(node) && node.name && node.name.text === funcName) {
      extracted = source.slice(node.getStart(sf), node.getEnd());
      return;
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);
  assert.ok(extracted, `Could not find function ${funcName} in ${fileName}`);
  return extracted;
}

test('SearchParamsWatcher ignores whitespace/dash/ZWSP-only ?vin= so ?model= fallback still works', () => {
  const watcherFn = extractFunctionFromTsx(recallSource, 'RecallPortalClient.tsx', 'SearchParamsWatcher');
  assert.ok(
    watcherFn.includes('if (vinParam && normalizeVinInput(vinParam) && onSelectVin)'),
    'SearchParamsWatcher must check normalizeVinInput(vinParam) before invoking onSelectVin'
  );
  assert.ok(
    watcherFn.includes('onSelectVin(vinParam);'),
    'SearchParamsWatcher must preserve onSelectVin(vinParam) invocation'
  );
});

test('sampleVinPrefixes guards against null/malformed entries in vin_prefixes', () => {
  assert.ok(
    recallSource.includes('const sampleVinPrefixes = useMemo('),
    'RecallPortalClient must memoize filtered sampleVinPrefixes'
  );
  assert.ok(
    recallSource.includes('.filter((item): item is VinPrefixMapping => Boolean(item && typeof item === \'object\'))'),
    'sampleVinPrefixes must filter out null/non-object entries'
  );
  assert.ok(
    recallSource.includes('{sampleVinPrefixes.map((item, idx) =>'),
    'Sample VIN buttons must iterate over sanitized sampleVinPrefixes'
  );
});

test('RecallCard and RecallTableView use safe targetModel/defectTitle fallbacks in headings and aria-labels', () => {
  const cardMatch = recallSource.match(/export const RecallCard = React\.memo\([\s\S]*?\n\}\);/);
  assert.ok(cardMatch, 'Must locate RecallCard component');
  const cardSrc = cardMatch[0];
  assert.ok(cardSrc.includes('{defectTitle}'), 'RecallCard heading must render defectTitle fallback');
  assert.ok(
    !cardSrc.includes('>{campaign.defect_title}<'),
    'RecallCard heading must not render raw campaign.defect_title'
  );
  assert.ok(
    cardSrc.includes('aria-label={`${targetModel} ${defectTitle}'),
    'RecallCard toggle button aria-label must use targetModel and defectTitle fallbacks'
  );

  const tableMatch = recallSource.match(/export const RecallTableView = React\.memo\([\s\S]*?\n\}\);/);
  assert.ok(tableMatch, 'Must locate RecallTableView component');
  const tableSrc = tableMatch[0];
  assert.ok(
    tableSrc.includes('aria-label={`${targetModel} ${defectTitle}'),
    'RecallTableView toggle button aria-label must use targetModel and defectTitle fallbacks'
  );
});

test('normalizeVinInput and clampSocLimitPercent handle adversarial edge cases', async () => {
  const sanitizeUrlSrc = fs.readFileSync(path.join(PROJECT_ROOT, 'src/lib/sanitizeUrl.ts'), 'utf8');
  const sanitizeTextSrc = extractFunctionFromTsx(sanitizeUrlSrc, 'sanitizeUrl.ts', 'sanitizeText');
  const normalizeVinSrc = extractFunctionFromTsx(recallSource, 'RecallPortalClient.tsx', 'normalizeVinInput');
  const clampSocSrc = extractFunctionFromTsx(recallSource, 'RecallPortalClient.tsx', 'clampSocLimitPercent');

  const tsCode = `
    ${sanitizeTextSrc}
    export ${normalizeVinSrc}
    export ${clampSocSrc}
  `;
  const jsCode = ts.transpileModule(tsCode, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  }).outputText;

  const modUrl = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  const mod = await import(modUrl);

  // Whitespace, dash, and zero-width characters normalize to empty string
  assert.equal(mod.normalizeVinInput('   --- \u200B\u00AD\uFEFF  '), '');
  // Full-width NFKC normalization + slice to maxLength 17
  assert.equal(
    mod.normalizeVinInput('ｋｍ８－ｋｎ４－ａｅ４－ｎｕ１２３４５６７８', 17),
    'KM8KN4AE4NU123456'
  );
  assert.equal(mod.normalizeVinInput(null), '');

  // clampSocLimitPercent handles NaN, Infinity, -0, out-of-range
  assert.equal(mod.clampSocLimitPercent(NaN), 100);
  assert.equal(mod.clampSocLimitPercent(Infinity), 100);
  assert.equal(mod.clampSocLimitPercent(-Infinity), 100);
  assert.ok(Object.is(mod.clampSocLimitPercent(-0), 0));
  assert.ok(Object.is(mod.clampSocLimitPercent(-15), 0));
  assert.equal(mod.clampSocLimitPercent(150), 100);
  assert.equal(mod.clampSocLimitPercent(89.6), 90);
});
