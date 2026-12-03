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

const SUBSIDY_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/subsidy-tracker/SubsidyTrackerClient.tsx');
const SUBSIDY_TABLE_PATH = path.join(PROJECT_ROOT, 'src/components/subsidy/SubsidyTableView.tsx');
const SUBSIDY_ERROR_PATH = path.join(PROJECT_ROOT, 'src/components/subsidy/SubsidyErrorBoundary.tsx');
const DEPRECIATION_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/depreciation-calculator/DepreciationCalculatorClient.tsx');

const subsidyClientSrc = fs.readFileSync(SUBSIDY_CLIENT_PATH, 'utf-8');
const subsidyTableSrc = fs.readFileSync(SUBSIDY_TABLE_PATH, 'utf-8');
const subsidyErrorSrc = fs.readFileSync(SUBSIDY_ERROR_PATH, 'utf-8');
const depreciationClientSrc = fs.readFileSync(DEPRECIATION_CLIENT_PATH, 'utf-8');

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

test('SubsidyTrackerClient: AlertLegendSection buttons do not override visible text with mismatched aria-label', () => {
  const alertSectionMatch = subsidyClientSrc.match(
    /function AlertLegendSection[\s\S]*?\n\}\);/
  );
  assert.ok(alertSectionMatch, 'AlertLegendSection must exist');
  const sectionSrc = alertSectionMatch[0];
  assert.equal(
    sectionSrc.includes("aria-label={`${t?.label_ko || key} 경보 필터"),
    false,
    'AlertLegendSection button must not override visible status badge text with mismatched aria-label'
  );
  assert.ok(
    sectionSrc.includes('cleanStatusLabel') && sectionSrc.includes('aria-hidden="true">{statusEmoji}'),
    'AlertLegendSection must hide decorative status emoji and expose clean status label'
  );
  assert.ok(
    sectionSrc.includes('className="sr-only"') && sectionSrc.includes("경보 필터 ${isSelected ? '해제' : '적용'}"),
    'AlertLegendSection must expose filter action context via sr-only span without dropping visible text'
  );
});

test('SubsidyTrackerClient: RegionCard municipality toggle & calculator button satisfy WCAG 2.5.3 Label in Name', () => {
  assert.ok(
    subsidyClientSrc.includes("<span>세부 시·군·구 {munis.length}개 현황 {isExpanded ? '접기' : '보기'}</span>"),
    'RegionCard municipality toggle visible text must switch between 보기 and 접기 in sync with isExpanded'
  );
  assert.equal(
    subsidyClientSrc.includes('<span>세부 시·군·구 {munis.length}개 현황 보기</span>'),
    false,
    'RegionCard municipality toggle must not hardcode 보기 when expanded'
  );
  assert.ok(
    subsidyClientSrc.includes('aria-label={`${regionName} 세부 시·군·구 ${munis.length}개 현황 ${isExpanded ? \'접기\' : \'보기\'}`}'),
    'RegionCard municipality toggle aria-label must preserve parent region name and state'
  );
  assert.equal(
    subsidyClientSrc.includes('aria-label={`${regionName} 보조금으로 실구매가 계산`}'),
    false,
    'RegionCard calculator button must not replace visible "이 지역(...)" label with mismatched aria-label'
  );
});

test('SubsidyTrackerClient: critical region pills and MSRP preset buttons satisfy WCAG 2.5.3 Label in Name', () => {
  assert.ok(
    subsidyClientSrc.includes('aria-label={`${critName} (${critRate.toFixed(1)}%) - 소진율 확인 및 보조금 계산기로 이동`}'),
    'TrackerHeader critical region button aria-label must contain exact visible "{critName} ({critRate}%)" text'
  );
  assert.ok(
    subsidyClientSrc.includes('aria-label="6,200만 원 (50% 감액) 구간 출고가 프리셋 적용"'),
    '6,200만 원 preset button aria-label must contain exact visible "6,200만 원 (50% 감액)" text'
  );
  assert.ok(
    subsidyClientSrc.includes('aria-label="8,600만 원 (보조금 0원) 구간 출고가 프리셋 적용"'),
    '8,600만 원 preset button aria-label must contain exact visible "8,600만 원 (보조금 0원)" text'
  );
});

test('SubsidyTableView: municipality toggle and local subsidy sort button satisfy WCAG 2.5.3 Label in Name', () => {
  assert.ok(
    subsidyTableSrc.includes("`${regionName} ${munis.length}개 시·군 세부 현황 보기`"),
    'Collapsed SubsidyTableView municipality toggle aria-label must include "${munis.length}개 시·군"'
  );
  assert.ok(
    subsidyTableSrc.includes("`${regionName} 세부 시·군·구 ${munis.length}개 현황 접기`"),
    'Expanded SubsidyTableView municipality toggle aria-label must include "접기"'
  );
  assert.ok(
    subsidyTableSrc.includes('<span>{isExpanded ? \'접기\' : `${munis.length}개 시·군`}</span>'),
    'SubsidyTableView municipality toggle must render visible label matching aria-label'
  );
  assert.ok(
    subsidyTableSrc.includes('aria-label={`지방비 최대 지원금 ${normSort === \'LOCAL_SUBSIDY_DESC\' ? \'낮은 순(오름차순)으로 정렬\' : \'높은 순(내림차순)으로 정렬\'}`}'),
    'SubsidyTableView local subsidy sort button aria-label must contain exact visible "지방비 최대" text'
  );
});

test('SubsidyErrorBoundary: retry button preserves visible retryText as accessible name', () => {
  assert.equal(
    subsidyErrorSrc.includes("'보조금 계산 다시 시도'"),
    false,
    'SubsidyErrorBoundary retry button must not override "다시 계산 시도" with "보조금 계산 다시 시도"'
  );
  const retryBtnMatch = subsidyErrorSrc.match(/<button[\s\S]*?ref=\{this\.retryButtonRef\}[\s\S]*?<\/button>/);
  assert.ok(retryBtnMatch, 'Retry button must exist in SubsidyErrorBoundary');
  assert.equal(
    retryBtnMatch[0].includes('aria-label='),
    false,
    'Retry button should let visible retryText serve directly as its accessible name'
  );
});

test('DepreciationCalculatorClient: zero/invalid purchase price consistently switches chart bars and Y-axis to percentage scale', () => {
  const shouldUsePctSrc = extractDeclFromTsx(
    depreciationClientSrc,
    'DepreciationCalculatorClient.tsx',
    'shouldUsePercentageScale'
  );
  const formatTickSrc = extractDeclFromTsx(
    depreciationClientSrc,
    'DepreciationCalculatorClient.tsx',
    'formatChartYAxisTick'
  );
  const getBarYSrc = extractDeclFromTsx(
    depreciationClientSrc,
    'DepreciationCalculatorClient.tsx',
    'getChartBarY'
  );

  const { shouldUsePercentageScale, formatChartYAxisTick, getChartBarY } = compileAndRunModule(
    `${shouldUsePctSrc}\n${formatTickSrc}\nexport ${getBarYSrc}`
  );

  // When price is 0 (or negative/NaN) in 'price' mode, scale must fall back to percentage
  assert.equal(shouldUsePercentageScale(0, 'price'), true);
  assert.equal(shouldUsePercentageScale(-100, 'price'), true);
  assert.equal(shouldUsePercentageScale(Number.NaN, 'price'), true);
  assert.equal(shouldUsePercentageScale(50_000_000, 'percentage'), true);
  assert.equal(shouldUsePercentageScale(50_000_000, 'price'), false);
  assert.equal(shouldUsePercentageScale(4_000, 'price'), false);

  // Verify Y-axis ticks and bar coordinates agree at 0 KRW in 'price' mode
  assert.equal(formatChartYAxisTick(100, 0, 'price'), '100%');
  assert.equal(formatChartYAxisTick(0, 0, 'price'), '0%');
  const usePct = shouldUsePercentageScale(0, 'price');
  const maxRef = usePct ? 100 : 0;
  const evVal = usePct ? 65 : 0;
  assert.equal(getChartBarY(evVal, maxRef), 100); // 230 - 0.65 * 200 = 100 (not flat 230)

  // Verify source uses usePercentageScale across maxRef, values, labels, and titles
  assert.ok(depreciationClientSrc.includes('const usePercentageScale = shouldUsePercentageScale(currentPurchasePrice, chartViewMode);'));
  assert.ok(depreciationClientSrc.includes('const maxRef = usePercentageScale ? 100 : currentPurchasePrice;'));
  assert.ok(depreciationClientSrc.includes('const evVal = usePercentageScale ? safeEvPct : safeEvPrice;'));
  assert.ok(depreciationClientSrc.includes('const evAvgVal = usePercentageScale ? safeEvAvgPct : safeEvAvgPrice;'));
  assert.ok(depreciationClientSrc.includes('const iceVal = usePercentageScale ? safeIcePct : safeIcePrice;'));
});
