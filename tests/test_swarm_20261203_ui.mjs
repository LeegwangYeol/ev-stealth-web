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
const SUBSIDY_BADGE_PATH = path.join(PROJECT_ROOT, 'src/components/subsidy/SubsidyBadge.tsx');
const RELIABILITY_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
const DEPRECIATION_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/depreciation-calculator/DepreciationCalculatorClient.tsx');
const ADMIN_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/secret-admin-reports/AdminDashboardClient.tsx');

const subsidyClientSrc = fs.readFileSync(SUBSIDY_CLIENT_PATH, 'utf-8');
const subsidyBadgeSrc = fs.readFileSync(SUBSIDY_BADGE_PATH, 'utf-8');
const reliabilityClientSrc = fs.readFileSync(RELIABILITY_CLIENT_PATH, 'utf-8');
const depreciationClientSrc = fs.readFileSync(DEPRECIATION_CLIENT_PATH, 'utf-8');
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

test('SubsidyTrackerClient: no animate-pulse on text-bearing badges or loading text fallback', () => {
  assert.equal(
    subsidyClientSrc.includes('animate-pulse'),
    false,
    'SubsidyTrackerClient.tsx must not apply animate-pulse to text-bearing badges or loading text'
  );

  const getBadgeStyleSrc = extractDeclFromTsx(subsidyClientSrc, 'SubsidyTrackerClient.tsx', 'getBadgeStyle');
  const { getBadgeStyle } = compileAndRunModule(getBadgeStyleSrc);

  for (const status of ['critical', 'danger', 'emergency', 'CRITICAL']) {
    const cls = getBadgeStyle(status);
    assert.ok(cls.includes('bg-rose-950'));
    assert.ok(cls.includes('text-rose-200'));
    assert.ok(cls.includes('border-rose-400'));
    assert.equal(cls.includes('animate-pulse'), false);
    assert.equal(cls.includes('motion-reduce:animate-none'), false);
  }
});

test('SubsidyBadge: strips animate-pulse and motion-reduce:animate-none from shared getBadgeStyle', async () => {
  const { getBadgeStyle } = await import('../src/lib/subsidyCalculations.ts');
  const stripPulseSrc = extractDeclFromTsx(subsidyBadgeSrc, 'SubsidyBadge.tsx', 'stripPulseClasses');
  const { stripPulseClasses } = compileAndRunModule(stripPulseSrc);

  for (const status of ['CRITICAL', 'DANGER', 'EMERGENCY']) {
    const stripped = stripPulseClasses(getBadgeStyle(status));
    assert.equal(stripped, 'bg-rose-950 text-rose-200 border-rose-400');
  }
  assert.ok(subsidyBadgeSrc.includes('stripPulseClasses(getBadgeStyle(status))'));
});

test('ReliabilityDashboardClient: brand swap button satisfies WCAG 2.5.3 Label in Name and BrandRankingItem wraps cleanly', () => {
  const swapMatch = reliabilityClientSrc.match(
    /aria-label="비교 브랜드 A와 B 맞바꾸기"[\s\S]{0,160}<span>([^<]+)<\/span>/
  );
  assert.ok(swapMatch, 'Brand swap button must exist with accessible aria-label');
  const visibleLabel = swapMatch[1].trim();
  assert.ok(
    '비교 브랜드 A와 B 맞바꾸기'.includes(visibleLabel),
    `aria-label must contain visible text "${visibleLabel}"`
  );

  // BrandRankingItem responsive layout: flex-wrap and shrink-0 on rank badge
  const rankingMatch = reliabilityClientSrc.match(
    /<div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1 sm:gap-4 mb-2">[\s\S]{0,320}/
  );
  assert.ok(rankingMatch, 'BrandRankingItem header container must exist');
  assert.ok(rankingMatch[0].includes('flex-wrap'), 'Brand identity container must include flex-wrap');
  assert.ok(rankingMatch[0].includes('w-6 h-6 shrink-0 rounded-full'), 'Rank badge must include shrink-0');
});

test('DepreciationCalculatorClient: formatChartYAxisTick avoids duplicate 0만 ticks for <50,000 KRW and 0 KRW', () => {
  const formatTickSrc = extractDeclFromTsx(
    depreciationClientSrc,
    'DepreciationCalculatorClient.tsx',
    'formatChartYAxisTick'
  );
  const { formatChartYAxisTick } = compileAndRunModule(formatTickSrc);

  // Zero KRW falls back to percentage scale without duplicate '0만'
  const zeroTicks = [100, 80, 60, 40, 20, 0].map((p) => formatChartYAxisTick(p, 0, 'price'));
  assert.deepEqual(zeroTicks, ['100%', '80%', '60%', '40%', '20%', '0%']);
  assert.equal(new Set(zeroTicks).size, 6);

  // Sub-50,000 KRW (e.g. 4,000 KRW) renders distinct 원 ticks
  const smallTicks = [100, 80, 60, 40, 20, 0].map((p) => formatChartYAxisTick(p, 4000, 'price'));
  assert.deepEqual(smallTicks, ['4,000원', '3,200원', '2,400원', '1,600원', '800원', '0원']);
  assert.equal(new Set(smallTicks).size, 6);

  // Very tiny KRW (1 KRW) renders distinct decimal 원 ticks
  const tinyTicks = [100, 80, 60, 40, 20, 0].map((p) => formatChartYAxisTick(p, 1, 'price'));
  assert.equal(new Set(tinyTicks).size, 6);

  // Standard 50,000+ KRW renders 만 / 억 ticks
  const stdTicks = [100, 80, 60, 40, 20, 0].map((p) => formatChartYAxisTick(p, 50_000_000, 'price'));
  assert.deepEqual(stdTicks, ['5,000만', '4,000만', '3,000만', '2,000만', '1,000만', '0만']);

  const billionTicks = [100, 80, 60, 40, 20, 0].map((p) => formatChartYAxisTick(p, 2_000_000_000, 'price'));
  assert.deepEqual(billionTicks, ['20억', '16억', '12억', '80,000만', '40,000만', '0만']);

  // Percentage mode unchanged
  const pctTicks = [100, 80, 60, 40, 20, 0].map((p) => formatChartYAxisTick(p, 50_000_000, 'percentage'));
  assert.deepEqual(pctTicks, ['100%', '80%', '60%', '40%', '20%', '0%']);

  assert.ok(depreciationClientSrc.includes('formatChartYAxisTick(pct, currentPurchasePrice, chartViewMode)'));
  assert.ok(depreciationClientSrc.includes('formatChartYAxisTick(0, currentPurchasePrice, chartViewMode)'));
});

test('AdminDashboardClient: table and modal external links satisfy WCAG 2.5.3 Label in Name', () => {
  // Table row external link: visible text '(원문 링크)' must be inside aria-label
  const tableLinkMatch = adminClientSrc.match(
    /<a\b[\s\S]{0,300}aria-describedby=\{`report-table-title-\$\{report\._uid\}`\}[\s\S]{0,400}>\s*\(원문 링크\)\s*<\/a>/
  );
  assert.ok(tableLinkMatch, 'Table row external link must exist');
  const tableAriaMatch = tableLinkMatch[0].match(/aria-label="([^"]+)"/);
  assert.ok(tableAriaMatch, 'Table row external link must have aria-label');
  assert.ok(
    tableAriaMatch[1].includes('(원문 링크)') && tableAriaMatch[1].includes('게시글 원문 보기 (새 창에서 열림)'),
    `Unexpected table link aria-label: ${tableAriaMatch[1]}`
  );

  // Modal external link: visible text '원문 링크 바로가기' must be inside aria-label
  const modalLinkMatch = adminClientSrc.match(
    /href=\{safeModalUrl\}[\s\S]{0,700}<span>원문 링크 바로가기<\/span>/
  );
  assert.ok(modalLinkMatch, 'Modal external link must exist');
  assert.ok(
    modalLinkMatch[0].includes("aria-label={`'${activeModalReport.title}' 원문 링크 바로가기 (새 창에서 열림)`}"),
    'Modal link aria-label must contain visible text "원문 링크 바로가기"'
  );
});
