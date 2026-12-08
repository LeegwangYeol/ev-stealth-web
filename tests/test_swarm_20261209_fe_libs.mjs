import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  getRiskLevelBadgeStyle as getRiskCalc,
  getFireStatusBadgeStyle as getFireCalc,
  getRemedyTypeBadgeStyle as getRemedyCalc,
} from '../src/lib/recallCalculations.ts';
import {
  getRiskLevelBadgeStyle as getRiskData,
  getFireStatusBadgeStyle as getFireData,
  getRemedyTypeBadgeStyle as getRemedyData,
} from '../src/lib/getRecallData.ts';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');

// Tailwind CSS v3.4 sRGB palette hex values for WCAG 2.1 AA contrast verification
const TAILWIND_HEX = {
  'slate-50': '#f8fafc',
  'slate-900': '#0f172a',
  'slate-950': '#020617',
  'slate-100': '#f1f5f9',
  'slate-400': '#94a3b8',
  'rose-950': '#4c0519',
  'rose-200': '#fecdd3',
  'rose-400': '#fb7185',
  'amber-950': '#451a03',
  'amber-200': '#fde68a',
  'amber-400': '#fbbf24',
  'orange-950': '#431407',
  'orange-200': '#fed7aa',
  'orange-400': '#fb923c',
  'blue-950': '#172554',
  'blue-200': '#bfdbfe',
  'blue-400': '#60a5fa',
  'purple-950': '#3b0764',
  'purple-200': '#e9d5ff',
  'purple-400': '#c084fc',
  'emerald-950': '#022c22',
  'emerald-200': '#a7f3d0',
  'emerald-400': '#34d399',
};

function getRelativeLuminance(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function getContrastRatio(hexA, hexB) {
  const lumA = getRelativeLuminance(hexA);
  const lumB = getRelativeLuminance(hexB);
  const brightest = Math.max(lumA, lumB);
  const darkest = Math.min(lumA, lumB);
  return (brightest + 0.05) / (darkest + 0.05);
}

function assertWcagCompliantBadgeClass(badgeClass, label) {
  assert.equal(typeof badgeClass, 'string', `${label}: badgeClass must be a string`);
  assert.ok(!badgeClass.includes('/'), `${label}: must not use translucent opacity modifier (${badgeClass})`);
  assert.ok(!/\btext-[a-z]+-400\b/.test(badgeClass), `${label}: must not use low-contrast text-*-400 (${badgeClass})`);
  assert.ok(!/\bborder-slate-600\b/.test(badgeClass), `${label}: must not use low-contrast border-slate-600 (${badgeClass})`);

  const bgMatch = badgeClass.match(/\bbg-([a-z]+-950)\b/);
  const textMatch = badgeClass.match(/\btext-([a-z]+-(?:100|200))\b/);
  const borderMatch = badgeClass.match(/\bborder-([a-z]+-400)\b/);

  assert.ok(bgMatch, `${label}: expected opaque bg-*-950 class in "${badgeClass}"`);
  assert.ok(textMatch, `${label}: expected high-contrast text-*-100/200 class in "${badgeClass}"`);
  assert.ok(borderMatch, `${label}: expected high-contrast border-*-400 class in "${badgeClass}"`);

  const bgHex = TAILWIND_HEX[bgMatch[1]];
  const textHex = TAILWIND_HEX[textMatch[1]];
  const borderHex = TAILWIND_HEX[borderMatch[1]];

  assert.ok(bgHex && textHex && borderHex, `${label}: missing palette hex for ${badgeClass}`);

  // WCAG 2.1 AA 1.4.3: Normal text >= 4.5:1
  const textContrast = getContrastRatio(textHex, bgHex);
  assert.ok(
    textContrast >= 4.5,
    `${label}: text contrast ${textContrast.toFixed(2)}:1 < 4.5:1 (${badgeClass})`
  );

  // WCAG 2.1 AA 1.4.11: Non-text UI boundary contrast >= 3.0:1 across dark and light surfaces
  const borderOnBadge = getContrastRatio(borderHex, bgHex);
  const borderOnDark900 = getContrastRatio(borderHex, TAILWIND_HEX['slate-900']);
  const borderOnDark950 = getContrastRatio(borderHex, TAILWIND_HEX['slate-950']);
  const badgeOnLight50 = getContrastRatio(bgHex, TAILWIND_HEX['slate-50']);

  assert.ok(
    borderOnBadge >= 3.0,
    `${label}: border vs badge bg contrast ${borderOnBadge.toFixed(2)}:1 < 3.0:1`
  );
  assert.ok(
    borderOnDark900 >= 3.0 && borderOnDark950 >= 3.0,
    `${label}: border vs dark surfaces contrast (${borderOnDark900.toFixed(2)} / ${borderOnDark950.toFixed(2)}) < 3.0:1`
  );
  assert.ok(
    badgeOnLight50 >= 3.0,
    `${label}: badge bg vs light surface contrast ${badgeOnLight50.toFixed(2)}:1 < 3.0:1`
  );
}

test('getRiskLevelBadgeStyle returns WCAG AA compliant opaque badges and maintains full parity', () => {
  const cases = [
    ['FIRE_HAZARD', 'bg-rose-950 text-rose-200 border-rose-400', '🔥', '화재 위험'],
    ['LOSS_OF_POWER', 'bg-amber-950 text-amber-200 border-amber-400', '⚡', '동력 상실/ICCU'],
    ['BRAKE_STEERING', 'bg-orange-950 text-orange-200 border-orange-400', '🛑', '조향/제동'],
    ['SOFTWARE_REGULATION', 'bg-blue-950 text-blue-200 border-blue-400', '💻', '소프트웨어/규정'],
    ['STRUCTURAL_DEFECT', 'bg-purple-950 text-purple-200 border-purple-400', '🔩', '차체/구조 결함'],
    ['UNKNOWN_RISK', 'bg-slate-950 text-slate-100 border-slate-400', 'ℹ️', '일반 리콜'],
  ];

  for (const [input, expectedClass, expectedIcon, expectedLabel] of cases) {
    const calcRes = getRiskCalc(input);
    const dataRes = getRiskData(input);
    assert.deepEqual(calcRes, dataRes, `Parity mismatch for riskLevel=${input}`);
    assert.equal(calcRes.badgeClass, expectedClass);
    assert.equal(calcRes.icon, expectedIcon);
    assert.equal(calcRes.labelKo, expectedLabel);
    assertWcagCompliantBadgeClass(calcRes.badgeClass, `getRiskLevelBadgeStyle(${input})`);
  }

  // Case-insensitive, whitespace-trimmed, and nullish safety
  assert.deepEqual(getRiskCalc(' fire_hazard '), getRiskCalc('FIRE_HAZARD'));
  assert.deepEqual(getRiskData('loss_of_power'), getRiskCalc('LOSS_OF_POWER'));
  assert.deepEqual(getRiskCalc(null), getRiskCalc('UNKNOWN_RISK'));
  assert.deepEqual(getRiskData(undefined), getRiskData('UNKNOWN_RISK'));
});

test('getFireStatusBadgeStyle returns WCAG AA compliant opaque badges and maintains full parity', () => {
  const cases = [
    ['CRITICAL_MONITORING', 'bg-rose-950 text-rose-200 border-rose-400', '🚨', '집중 모니터링'],
    ['RECALLED_RESOLVED', 'bg-amber-950 text-amber-200 border-amber-400', '🔄', '리콜 조치 완료'],
    ['VERIFIED_SAFE', 'bg-emerald-950 text-emerald-200 border-emerald-400', '✅', '안전성 검증'],
    ['UNKNOWN_STATUS', 'bg-slate-950 text-slate-100 border-slate-400', 'ℹ️', '상태 정보 없음'],
  ];

  for (const [input, expectedClass, expectedIcon, expectedLabel] of cases) {
    const calcRes = getFireCalc(input);
    const dataRes = getFireData(input);
    assert.deepEqual(calcRes, dataRes, `Parity mismatch for fireStatus=${input}`);
    assert.equal(calcRes.badgeClass, expectedClass);
    assert.equal(calcRes.icon, expectedIcon);
    assert.equal(calcRes.labelKo, expectedLabel);
    assertWcagCompliantBadgeClass(calcRes.badgeClass, `getFireStatusBadgeStyle(${input})`);
  }

  assert.deepEqual(getFireCalc(' verified_safe '), getFireCalc('VERIFIED_SAFE'));
  assert.deepEqual(getFireData('critical_monitoring'), getFireCalc('CRITICAL_MONITORING'));
  assert.deepEqual(getFireCalc(null), getFireCalc('UNKNOWN_STATUS'));
  assert.deepEqual(getFireData(undefined), getFireData('UNKNOWN_STATUS'));
});

test('getRemedyTypeBadgeStyle returns WCAG AA compliant opaque badges and maintains full parity', () => {
  const cases = [
    ['HARDWARE_REPLACE', 'bg-rose-950 text-rose-200 border-rose-400', '🔧', '부품 교체'],
    ['SOFTWARE_UPDATE_SERVICE', 'bg-blue-950 text-blue-200 border-blue-400', '🛠️', '센터 방문 SW'],
    ['OTA_WIRELESS', 'bg-emerald-950 text-emerald-200 border-emerald-400', '📡', '무선(OTA) 업데이트'],
    ['INSPECTION_ONLY', 'bg-slate-950 text-slate-100 border-slate-400', '🔍', '점검 후 조치'],
    ['UNKNOWN_REMEDY', 'bg-slate-950 text-slate-100 border-slate-400', 'ℹ️', '조치 방법 미정'],
  ];

  for (const [input, expectedClass, expectedIcon, expectedLabel] of cases) {
    const calcRes = getRemedyCalc(input);
    const dataRes = getRemedyData(input);
    assert.deepEqual(calcRes, dataRes, `Parity mismatch for remedyType=${input}`);
    assert.equal(calcRes.badgeClass, expectedClass);
    assert.equal(calcRes.icon, expectedIcon);
    assert.equal(calcRes.labelKo, expectedLabel);
    assertWcagCompliantBadgeClass(calcRes.badgeClass, `getRemedyTypeBadgeStyle(${input})`);
  }

  assert.deepEqual(getRemedyCalc(' ota_wireless '), getRemedyCalc('OTA_WIRELESS'));
  assert.deepEqual(getRemedyData('inspection_only'), getRemedyCalc('INSPECTION_ONLY'));
  assert.deepEqual(getRemedyCalc(null), getRemedyCalc('UNKNOWN_REMEDY'));
  assert.deepEqual(getRemedyData(undefined), getRemedyData('UNKNOWN_REMEDY'));
});

test('src/lib/recallCalculations.ts and src/lib/getRecallData.ts contain zero translucent 500/10 or 500/20 badge classes', () => {
  for (const relPath of ['src/lib/recallCalculations.ts', 'src/lib/getRecallData.ts']) {
    const content = fs.readFileSync(path.join(PROJECT_ROOT, relPath), 'utf8');
    assert.equal(/bg-[a-z]+-500\/10/.test(content), false, `${relPath} must not contain bg-*-500/10`);
    assert.equal(/border-[a-z]+-500\/20/.test(content), false, `${relPath} must not contain border-*-500/20`);
    assert.equal(/text-[a-z]+-400/.test(content), false, `${relPath} must not contain low-contrast text-*-400`);
  }
});
