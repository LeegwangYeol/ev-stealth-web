import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { isModelMatchForCampaign as matchFromCalc } from '../src/lib/recallCalculations.ts';
import { isModelMatchForCampaign as matchFromData } from '../src/lib/getRecallData.ts';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, '..');

function readSource(relPath) {
  return fs.readFileSync(path.join(projectRoot, relPath), 'utf-8');
}

// 1. Recall model matching: space+trim vs attached-digit false-negative regression & collision guards
for (const [label, matchFn] of [
  ['recallCalculations.ts', matchFromCalc],
  ['getRecallData.ts', matchFromData],
]) {
  assert.equal(matchFn('아이오닉 5 롱레인지', '아이오닉5'), true, `${label}: 아이오닉 5 롱레인지 vs 아이오닉5`);
  assert.equal(matchFn('아이오닉5', '아이오닉 5 롱레인지'), true, `${label}: 아이오닉5 vs 아이오닉 5 롱레인지`);
  assert.equal(matchFn('EV6 GT', 'EV 6'), true, `${label}: EV6 GT vs EV 6`);
  assert.equal(matchFn('EV 6', 'EV6 GT'), true, `${label}: EV 6 vs EV6 GT`);
  assert.equal(matchFn('모델3 RWD', '모델 3'), true, `${label}: 모델3 RWD vs 모델 3`);
  assert.equal(matchFn('모델 3', '모델3 RWD'), true, `${label}: 모델 3 vs 모델3 RWD`);

  assert.equal(matchFn('iX', 'iX3'), false, `${label}: iX must not match iX3`);
  assert.equal(matchFn('iX3', 'iX'), false, `${label}: iX3 must not match iX`);
  assert.equal(matchFn('GV', 'GV60'), false, `${label}: GV must not match GV60`);
  assert.equal(matchFn('GV60', 'GV'), false, `${label}: GV60 must not match GV`);
  assert.equal(matchFn('아이오닉 5', '아이오닉 6'), false, `${label}: 아이오닉 5 must not match 아이오닉 6`);
  assert.equal(matchFn('아이오닉 5', '아이오닉 EV'), false, `${label}: 아이오닉 5 must not match 아이오닉 EV`);
  assert.equal(matchFn('모델 Y', '모델 3'), false, `${label}: 모델 Y must not match 모델 3`);
}
console.log('✓ Recall model matching regression & collision guard checks passed');

// 2. WCAG 1.4.11 non-text contrast regressions
{
  const layout = readSource('src/app/layout.tsx');
  assert.match(layout, /<summary[\s\S]*?border-slate-500/, 'layout.tsx mobile <summary> should use border-slate-500');

  const errorTsx = readSource('src/app/error.tsx');
  assert.equal(
    (errorTsx.match(/bg-slate-100 hover:bg-slate-200 text-slate-800 font-semibold border border-slate-500/g) || []).length,
    2,
    'error.tsx secondary buttons must use border-slate-500'
  );

  const globalError = readSource('src/app/global-error.tsx');
  assert.equal(
    (globalError.match(/bg-slate-800 hover:bg-slate-700 text-slate-200 font-semibold border border-slate-500/g) || []).length,
    2,
    'global-error.tsx secondary buttons must use border-slate-500'
  );

  const notFound = readSource('src/app/not-found.tsx');
  assert.equal(
    (notFound.match(/className="group min-h-\[44px\] p-5 rounded-2xl border border-slate-500 bg-slate-50/g) || []).length,
    6,
    'not-found.tsx all 6 navigation card links must use border-slate-500'
  );

  const subsidyTracker = readSource('src/app/subsidy-tracker/SubsidyTrackerClient.tsx');
  assert.match(
    subsidyTracker,
    /bg-rose-900 border border-rose-400 text-rose-200/,
    'SubsidyTrackerClient critical region buttons must use border-rose-400'
  );

  const pdiClient = readSource('src/app/pdi-checklist/PdiChecklistClient.tsx');
  assert.match(pdiClient, /bg-blue-50 text-blue-700 border-blue-600/, 'PdiChecklistClient pressed toggle must use border-blue-600');
  assert.match(pdiClient, /bg-white text-slate-700 border-slate-500/, 'PdiChecklistClient unpressed toggle must use border-slate-500');
  assert.match(pdiClient, /hover:text-red-700 bg-white hover:bg-red-50 border border-slate-500/, 'PdiChecklistClient reset button must use border-slate-500');
  assert.equal(
    (pdiClient.match(/'bg-white text-slate-700 border-slate-500 hover:bg-slate-50'/g) || []).length,
    3,
    'PdiChecklistClient unpressed toggle and unselected category tabs must use border-slate-500'
  );

  const recallPortal = readSource('src/app/recall-portal/RecallPortalClient.tsx');
  assert.equal(
    (recallPortal.match(/bg-slate-900 text-slate-300 hover:bg-slate-800 border border-slate-500/g) || []).length,
    4,
    'RecallPortalClient filter chip groups must use border-slate-500'
  );
  assert.match(recallPortal, /bg-slate-900 hover:bg-blue-900\/40 border-slate-500/, 'RecallPortalClient sample VIN buttons must use border-slate-500');
  assert.equal(
    (recallPortal.match(/bg-slate-800 hover:bg-slate-700 text-blue-300 border border-slate-500/g) || []).length,
    4,
    'RecallPortalClient pagination buttons must use border-slate-500'
  );
  assert.match(
    recallPortal,
    /bg-slate-800 border border-slate-500 hover:bg-slate-700/,
    'RecallPortalClient detail toggle buttons must use border-slate-500'
  );
}
console.log('✓ WCAG 1.4.11 border contrast checks passed');

// 3. WCAG 2.5.3 Label in Name in BrandComparisonNav.tsx
{
  const brandNav = readSource('src/components/BrandComparisonNav.tsx');
  assert.match(
    brandNav,
    /const visibleLabel = brand\.badge \? `\$\{brand\.shortLabel\} \$\{brand\.badge\}` : brand\.shortLabel;/,
    'BrandComparisonNav tab accessibleLabel must start with contiguous visibleLabel'
  );
  assert.match(
    brandNav,
    /aria-label=\{`\$\{brand\.label\}\$\{brand\.badge \? ` \$\{brand\.badge\}` : ''\} 가이드 보기 \(연식별 결함\)`\}/,
    'OtherBrandsCrossNav aria-label must start with contiguous visible text'
  );
}
console.log('✓ WCAG 2.5.3 BrandComparisonNav Label in Name checks passed');

// 4. ReliabilityDashboardClient radar Escape focus restoration & contrast borders
{
  const reliability = readSource('src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
  assert.match(reliability, /id="radar-compare-tooltip"/, 'Radar tooltip popover must have id="radar-compare-tooltip"');
  assert.match(reliability, /suppressRadarTooltipOnFocusRef/, 'Radar Escape focus restoration must use suppressRadarTooltipOnFocusRef');
  assert.match(
    reliability,
    /document\.getElementById\('radar-compare-tooltip'\)\?\.contains\(document\.activeElement\)/,
    'Escape handler must check whether focus was inside #radar-compare-tooltip'
  );
  assert.match(reliability, /const returnFocusId = activeRadarCode \? `radar-axis-\$\{activeRadarCode\}` : null;/);
  assert.match(reliability, /id="compare-brand-a-select"[\s\S]*?border border-slate-500/);
  assert.match(reliability, /id="compare-brand-b-select"[\s\S]*?border border-slate-500/);
  assert.match(reliability, /id="reliability-search-input"[\s\S]*?border border-slate-500/);
  assert.match(reliability, /id="mobile-brand-filter-select"[\s\S]*?border border-slate-500/);
  assert.equal(
    (reliability.match(/w-full bg-slate-200 border border-slate-500 rounded-full/g) || []).length,
    6,
    'ReliabilityDashboardClient all 6 progressbar/meter tracks must use border-slate-500'
  );
  assert.equal(
    (reliability.match(/w-full bg-slate-200 border border-slate-300 rounded-full/g) || []).length,
    0,
    'ReliabilityDashboardClient should have no remaining border-slate-300 on progressbar/meter tracks'
  );
}
console.log('✓ ReliabilityDashboardClient focus restoration & contrast checks passed');

// 5. Error pages focus-visible ring contrast >= 3:1
{
  const pdiError = readSource('src/app/pdi-checklist/error.tsx');
  assert.match(pdiError, /focus-visible:ring-cyan-700/);
  assert.match(pdiError, /focus-visible:ring-emerald-700/);
  assert.match(pdiError, /focus-visible:ring-amber-700/);

  const recallError = readSource('src/app/recall-portal/error.tsx');
  assert.match(recallError, /focus-visible:ring-amber-700/);
  assert.match(recallError, /focus-visible:ring-cyan-700/);
  assert.match(recallError, /focus-visible:ring-emerald-700/);

  const depError = readSource('src/app/depreciation-calculator/error.tsx');
  assert.match(depError, /focus-visible:ring-emerald-700/);
}
console.log('✓ Error boundary focus ring contrast checks passed');
