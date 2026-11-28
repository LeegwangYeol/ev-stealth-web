import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

import { getAllEnrichedModels } from '../src/lib/reliabilityCalculations.ts';
import { getReliabilityTrendsData } from '../src/lib/getReliabilityData.ts';
import { getRecallDatabase } from '../src/lib/getRecallData.ts';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');

const REL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
const RECALL_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/recall-portal/RecallPortalClient.tsx');
const ADMIN_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/secret-admin-reports/AdminDashboardClient.tsx');

const relSource = fs.readFileSync(REL_CLIENT_PATH, 'utf-8');
const recallSource = fs.readFileSync(RECALL_CLIENT_PATH, 'utf-8');
const adminSource = fs.readFileSync(ADMIN_CLIENT_PATH, 'utf-8');

function extractFunctionFromTsx(sourceText, fileName, funcName) {
  const sf = ts.createSourceFile(fileName, sourceText, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TSX);
  for (const stmt of sf.statements) {
    if (ts.isFunctionDeclaration(stmt) && stmt.name?.text === funcName) {
      return sourceText.slice(stmt.getStart(sf), stmt.getEnd());
    }
  }
  throw new Error(`Function ${funcName} not found in ${fileName}`);
}

function extractConstInitializerFromTsx(sourceText, fileName, constName) {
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

test('ReliabilityDashboardClient: filteredModels tokenizes multi-word queries across brand, model, and symptoms', () => {
  // Extract the actual filteredModels useMemo callback body from ReliabilityDashboardClient.tsx
  const sf = ts.createSourceFile(
    'ReliabilityDashboardClient.tsx',
    relSource,
    ts.ScriptTarget.ESNext,
    true,
    ts.ScriptKind.TSX
  );

  let filteredModelsInitText = '';
  let allModelsInitText = '';
  function visit(node) {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer) {
      if (node.name.text === 'filteredModels') {
        filteredModelsInitText = relSource.slice(node.initializer.getStart(sf), node.initializer.getEnd());
      } else if (node.name.text === 'allModels') {
        allModelsInitText = relSource.slice(node.initializer.getStart(sf), node.initializer.getEnd());
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);

  assert.ok(filteredModelsInitText.includes('queryTokens'), 'filteredModels must tokenize search queries');
  assert.ok(filteredModelsInitText.includes('.split(/\\s+/)'), 'filteredModels must split query on whitespace');
  assert.ok(allModelsInitText.includes('_searchIndex'), 'allModels must build _searchIndex');

  // Execute the actual filter logic extracted from ReliabilityDashboardClient.tsx against real data
  const evalFnMatch = filteredModelsInitText.match(/useMemo\(\s*\(\)\s*=>\s*\{([\s\S]*?)\},\s*\[/);
  assert.ok(evalFnMatch, 'Must locate useMemo callback in filteredModels');

  const { runFilter } = compileAndRunModule(`
    export function runFilter(
      allModels: any[],
      deferredSearchQuery: string,
      selectedBrand = 'ALL',
      selectedCategory = 'ALL',
      selectedVerdict = 'ALL',
      selectedYearRange = 'ALL'
    ) {
      ${evalFnMatch[1]}
    }
  `);

  const db = getReliabilityTrendsData();
  const enriched = getAllEnrichedModels(db);
  const indexedModels = enriched.map((m) => {
    const yearEvals = Array.isArray(m.year_evaluations) ? m.year_evaluations : [];
    const evalTexts = [];
    const categoryMatch = new Set(m.top_category ? [m.top_category] : []);
    const verdicts = new Set();
    for (const y of yearEvals) {
      if (!y || typeof y !== 'object') continue;
      if (y.verdict) verdicts.add(y.verdict);
      const symptoms = Array.isArray(y.chronic_symptoms) ? y.chronic_symptoms : [];
      evalTexts.push(`${y.primary_defect || ''} ${symptoms.join(' ')}`.toLowerCase());
      if (y.raw_quote) evalTexts.push(y.raw_quote.toLowerCase());
    }
    const searchCorpus = [
      m.name || '',
      m.brand_name_ko || '',
      m.brand_name_en || '',
      m.segment || '',
      ...evalTexts,
    ]
      .join(' ')
      .normalize('NFC')
      .toLowerCase();
    return {
      ...m,
      _searchIndex: searchCorpus,
      _spacelessIndex: searchCorpus.replace(/\s+/g, ''),
      _categoryMatch: categoryMatch,
      _verdicts: verdicts,
      _hasEarlyYear: false,
      _hasMidYear: false,
      _hasLateYear: false,
    };
  });

  // Brand + model multi-word queries (brand appears AFTER model.name in searchCorpus)
  const hyundaiIoniq5 = runFilter(indexedModels, '현대 아이오닉 5');
  assert.ok(hyundaiIoniq5.some((m) => m.name.includes('아이오닉 5')), 'Must match "현대 아이오닉 5"');

  const hyundaiIoniq5Spaceless = runFilter(indexedModels, '현대 아이오닉5');
  assert.ok(hyundaiIoniq5Spaceless.some((m) => m.name.includes('아이오닉 5')), 'Must match "현대 아이오닉5"');

  const teslaModelY = runFilter(indexedModels, '테슬라 모델 Y');
  assert.ok(teslaModelY.some((m) => m.name.includes('모델 Y')), 'Must match "테슬라 모델 Y"');

  const benzEqe = runFilter(indexedModels, '벤츠 EQE');
  assert.ok(benzEqe.some((m) => m.name.includes('EQE')), 'Must match "벤츠 EQE"');

  // Model + symptom multi-word query
  const ioniqIccu = runFilter(indexedModels, '아이오닉 ICCU');
  assert.ok(ioniqIccu.length >= 1 && ioniqIccu.every((m) => m.name.includes('아이오닉')), 'Must match "아이오닉 ICCU"');

  // Hashtag-prefixed token & standalone '#' guard
  const hashIccu = runFilter(indexedModels, '#ICCU');
  assert.ok(hashIccu.length >= 1 && hashIccu.length < indexedModels.length);
  const hashOnly = runFilter(indexedModels, '#');
  assert.equal(hashOnly.length, 0, 'Standalone "#" must not match all models');

  // AND semantics: mismatching second token must return 0
  const mismatchedBrandModel = runFilter(indexedModels, '현대 EV9');
  assert.equal(mismatchedBrandModel.length, 0, 'Mismatched brand + model tokens must return 0 results');

  // NFD Hangul input must match NFC index
  const nfdQuery = runFilter(indexedModels, '현대 아이오닉 5'.normalize('NFD'));
  assert.equal(nfdQuery.length, hyundaiIoniq5.length);
});

test('RecallPortalClient: NFC normalization on search helpers, battery directory, and recall catalog filters', () => {
  const normalizeSearchTextSrc = extractFunctionFromTsx(
    recallSource,
    'RecallPortalClient.tsx',
    'normalizeSearchText'
  );
  const brandSynonymsSrc = extractConstInitializerFromTsx(
    recallSource,
    'RecallPortalClient.tsx',
    'BRAND_SYNONYMS'
  );
  const resolveBrandSrc = extractFunctionFromTsx(
    recallSource,
    'RecallPortalClient.tsx',
    'resolveBrand'
  );

  const { normalizeSearchText, resolveBrand } = compileAndRunModule(`
    ${brandSynonymsSrc}
    export ${normalizeSearchTextSrc}
    export ${resolveBrandSrc}
  `);

  const nfcText = '아이오닉 5 (LG에너지솔루션)';
  const nfdText = nfcText.normalize('NFD');
  assert.notEqual(nfdText, nfcText, 'Test precondition: NFD differs from NFC');
  assert.equal(normalizeSearchText(nfdText), normalizeSearchText(nfcText));
  assert.equal(normalizeSearchText(nfdText), '아이오닉5lg에너지솔루션');

  // resolveBrand handles NFD Hangul query strings
  const availableBrands = ['현대자동차', '기아', '테슬라', '메르세데스-벤츠'];
  assert.equal(resolveBrand('현대'.normalize('NFD'), availableBrands), '현대자동차');
  assert.equal(resolveBrand('테슬라'.normalize('NFD'), availableBrands), '테슬라');
  assert.equal(resolveBrand('벤츠'.normalize('NFD'), availableBrands), '메르세데스-벤츠');

  // Verify RecallPortalClient indexing & filtering blocks all call .normalize('NFC') before .toLowerCase()
  const sf = ts.createSourceFile(
    'RecallPortalClient.tsx',
    recallSource,
    ts.ScriptTarget.ESNext,
    true,
    ts.ScriptKind.TSX
  );
  const targetVarNames = new Set([
    'indexedBatteryProfiles',
    'filteredBatteryProfiles',
    'indexedSortedRecalls',
    'filteredRecalls',
  ]);
  const foundVars = new Map();
  function visit(node) {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && targetVarNames.has(node.name.text)) {
      foundVars.set(node.name.text, recallSource.slice(node.getStart(sf), node.getEnd()));
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);

  for (const name of targetVarNames) {
    const block = foundVars.get(name);
    assert.ok(block, `Expected ${name} in RecallPortalClient.tsx`);
    assert.ok(block.includes(".normalize('NFC')"), `${name} must call .normalize('NFC')`);
  }

  // Verify NFD query matches real database entries when normalized to NFC
  const recallDb = getRecallDatabase();
  const batteryEntry = recallDb.battery_profiles.find((p) => p.model_name.includes('아이오닉'));
  assert.ok(batteryEntry);
  const batteryCombinedRaw = `${batteryEntry.brand} ${batteryEntry.model_name} ${batteryEntry.cell_supplier} ${batteryEntry.cell_chemistry}`
    .normalize('NFC')
    .toLowerCase();
  const nfdBatteryQ = '아이오닉'.normalize('NFD').trim().normalize('NFC').toLowerCase();
  assert.ok(batteryCombinedRaw.includes(nfdBatteryQ));

  const recallEntry = recallDb.recalls.find((r) => r.defect_title.includes('ICCU') || r.target_model.includes('아이오닉'));
  assert.ok(recallEntry);
  const recallCombinedRaw = `${recallEntry.campaign_no} ${recallEntry.brand} ${recallEntry.target_model} ${recallEntry.defect_title}`
    .normalize('NFC')
    .toLowerCase();
  const nfdRecallQ = '현대'.normalize('NFD').trim().normalize('NFC').toLowerCase();
  assert.ok(recallCombinedRaw.includes(nfdRecallQ));
});

test('AdminDashboardClient: table view empty state eliminates duplicate message and stray (원문 링크 없음) text', () => {
  // 1. No stray "(원문 링크 없음)" on the empty-row message
  assert.ok(
    !adminSource.includes('일치하는 결함 제보 데이터가 없습니다. (원문 링크 없음)'),
    'Empty table row must not contain stray "(원문 링크 없음)" text'
  );
  assert.ok(
    adminSource.includes('일치하는 결함 제보 데이터가 없습니다.'),
    'Empty table row must retain clean empty message'
  );

  // 2. Table wrapper stays visually hidden (sr-only) when filteredReports.length === 0 in table view
  //    so it does not duplicate the empty-state card rendered below it.
  const tableWrapperMatch = adminSource.match(
    /<div\s+className=\{([^}]+)\}\s+tabIndex=\{([^}]+)\}\s+role=\{([^}]+)\}\s+aria-label=\{([^}]+)\}>/
  );
  assert.ok(tableWrapperMatch, 'Must find AdminDashboardClient summary table wrapper div');
  const [, classExpr, tabIndexExpr, roleExpr, ariaLabelExpr] = tableWrapperMatch;
  assert.ok(
    classExpr.includes("viewMode === 'table' && filteredReports.length > 0"),
    'Table wrapper className must stay sr-only when filteredReports.length === 0'
  );
  assert.ok(
    tabIndexExpr.includes("viewMode === 'table' && filteredReports.length > 0"),
    'Table wrapper tabIndex must be undefined when filteredReports.length === 0'
  );
  assert.ok(
    roleExpr.includes("viewMode === 'table' && filteredReports.length > 0"),
    'Table wrapper role must be undefined when filteredReports.length === 0'
  );
  assert.ok(
    ariaLabelExpr.includes("viewMode === 'table' && filteredReports.length > 0"),
    'Table wrapper aria-label must be undefined when filteredReports.length === 0'
  );

  // 3. Preserve .sr-only table block with accessible external link for existing WCAG audit compatibility
  const srTableMatch = adminSource.match(/<div\b[^>]*sr-only[^>]*>[\s\S]*?<table[\s\S]*?<\/table>[\s\S]*?<\/div>/);
  assert.ok(srTableMatch, 'Must preserve .sr-only table block for assistive tech');
  assert.ok(srTableMatch[0].includes('게시글 원문 보기'), 'Table block must preserve accessible 원문 링크');
});
