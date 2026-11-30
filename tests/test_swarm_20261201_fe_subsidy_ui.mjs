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

const CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/subsidy-tracker/SubsidyTrackerClient.tsx');
const PROGRESS_PATH = path.join(PROJECT_ROOT, 'src/components/subsidy/SubsidyProgressBar.tsx');
const TABLE_PATH = path.join(PROJECT_ROOT, 'src/components/subsidy/SubsidyTableView.tsx');
const BADGE_PATH = path.join(PROJECT_ROOT, 'src/components/subsidy/SubsidyBadge.tsx');

const clientSource = fs.readFileSync(CLIENT_PATH, 'utf-8');
const progressSource = fs.readFileSync(PROGRESS_PATH, 'utf-8');
const tableSource = fs.readFileSync(TABLE_PATH, 'utf-8');
const badgeSource = fs.readFileSync(BADGE_PATH, 'utf-8');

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

test('SubsidyProgressBar: getDepletionColor, non-string guard, negative fallback, and omitted status resolution', async () => {
  const { resolveAlertSeverity, getStatusLabel } = await import('../src/lib/subsidyCalculations.ts');
  const getDepletionColorSrc = extractDeclFromTsx(progressSource, 'SubsidyProgressBar.tsx', 'getDepletionColor');
  const { getDepletionColor } = compileAndRunModule(getDepletionColorSrc);

  assert.equal(getDepletionColor(NaN).bar, 'bg-emerald-500');
  assert.equal(getDepletionColor(-5).bar, 'bg-emerald-500');
  assert.equal(getDepletionColor(60).bar, 'bg-amber-400');
  assert.equal(getDepletionColor(80).bar, 'bg-orange-500');
  assert.equal(getDepletionColor(95).bar, 'bg-rose-500');
  assert.equal(getDepletionColor(100).bar, 'bg-slate-500');
  assert.equal(getDepletionColor(10, 'CLOSED').bar, 'bg-slate-500');
  assert.equal(getDepletionColor(10, 'emergency').bar, 'bg-rose-500');

  // Non-string regionName/categoryLabel guard & omitted status resolution
  assert.ok(progressSource.includes("typeof regionName === 'string' && regionName.trim()"));
  assert.ok(progressSource.includes("typeof categoryLabel === 'string' && categoryLabel.trim()"));
  assert.ok(progressSource.includes('resolveAlertSeverity(undefined, safeDepletion)'));
  assert.ok(progressSource.includes('isValidNonNeg(depletionRate)'));
  assert.ok(progressSource.includes('isValidNonNeg(remainingUnits)'));

  // Verify status resolution when status is omitted on high depletion rate
  const resolved = resolveAlertSeverity(undefined, 98.5);
  assert.equal(resolved, 'CRITICAL');
  assert.equal(getStatusLabel(resolved).replace(/^[^a-zA-Z0-9가-힣]+\s*/, ''), '마감임박');
});

test('SubsidyTableView: getSortAria trims whitespace, normalizeTableStatus handles aliases, expandedRegions null-safe', async () => {
  const { resolveAlertSeverity } = await import('../src/lib/subsidyCalculations.ts');
  const getSortAriaSrc = extractDeclFromTsx(tableSource, 'SubsidyTableView.tsx', 'getSortAria');
  const normalizeTableStatusSrc = extractDeclFromTsx(tableSource, 'SubsidyTableView.tsx', 'normalizeTableStatus');
  const { getSortAria, normalizeTableStatus } = compileAndRunModule(
    `export ${getSortAriaSrc}\nexport ${normalizeTableStatusSrc}`,
    { resolveAlertSeverity }
  );

  assert.equal(getSortAria('DEPLETION', '  depletion_desc  '), 'descending');
  assert.equal(getSortAria('NAME', ' name_asc '), 'ascending');
  assert.equal(getSortAria('REMAINING', 'REMAINING_DESC'), 'descending');
  assert.equal(getSortAria('LOCAL_SUBSIDY', 'LOCAL_SUBSIDY_ASC'), 'ascending');
  assert.equal(getSortAria('NAME', 'DEPLETION_DESC'), 'none');

  assert.equal(normalizeTableStatus('available', 99), 'HEALTHY');
  assert.equal(normalizeTableStatus('closed', 10), 'DEPLETED');
  assert.equal(normalizeTableStatus('', 96), 'CRITICAL');
  assert.equal(normalizeTableStatus(null, 85), 'WARNING');

  assert.ok(tableSource.includes('expandedRegions && typeof expandedRegions === \'object\' ? expandedRegions : EMPTY_EXPANDED'));
  assert.ok(tableSource.includes('isValidNonNeg(cat?.depletion_rate)'));
  assert.ok(tableSource.includes('isValidNonNeg(muni.depletion_rate)'));
});

test('SubsidyTrackerClient: normalizeMsrpDigits, getRegionZone, NFC search normalization, and input safety', () => {
  const normalizeMsrpDigitsSrc = extractDeclFromTsx(clientSource, 'SubsidyTrackerClient.tsx', 'normalizeMsrpDigits');
  const getRegionZoneSrc = extractDeclFromTsx(clientSource, 'SubsidyTrackerClient.tsx', 'getRegionZone');
  const { normalizeMsrpDigits, getRegionZone } = compileAndRunModule(
    `export ${normalizeMsrpDigitsSrc}\nexport ${getRegionZoneSrc}`
  );

  assert.equal(normalizeMsrpDigits('00054000000'), '54000000');
  assert.equal(normalizeMsrpDigits('54,900,000원'), '54900000');
  assert.equal(normalizeMsrpDigits('0'), '0');
  assert.equal(normalizeMsrpDigits('abc'), '');
  assert.equal(normalizeMsrpDigits('99999999999'), '10000000000');

  assert.equal(getRegionZone('kr-11'), 'CAPITAL');
  assert.equal(getRegionZone('KR-36'), 'CHUNGCHEONG');
  assert.equal(getRegionZone('KR-50'), 'CHUNGCHEONG');
  assert.equal(getRegionZone('KR-49'), 'GANGWON_JEJU');
  assert.equal(getRegionZone('   '), 'ALL');

  // Verify macOS NFD Hangul search query matches NFC region names once normalized
  const nfdSeoul = '서울'.normalize('NFD');
  const nfcSeoul = '서울특별시'.normalize('NFC');
  assert.equal(nfcSeoul.includes(nfdSeoul), false);
  assert.equal(nfcSeoul.normalize('NFC').includes(nfdSeoul.normalize('NFC')), true);

  // Verify source-level fixes
  assert.ok(clientSource.includes("deferredSearchQuery.trim().normalize('NFC').toLowerCase()"));
  assert.ok(clientSource.includes('e.nativeEvent?.isComposing'));
  assert.ok(clientSource.includes('pointer-events-none'));
  assert.ok(clientSource.includes('isValidNonNeg(cat?.depletion_rate)'));
  assert.ok(clientSource.includes('isValidNonNeg(region?.residency_requirement_days)'));
  assert.ok(badgeSource.includes('LEADING_EMOJI_SPACE_RE'));
});
