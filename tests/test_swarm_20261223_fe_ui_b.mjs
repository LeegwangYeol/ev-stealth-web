/**
 * tests/test_swarm_20261223_fe_ui_b.mjs
 * Targeted regression suite verifying Frontend Pages B fixes (2026-12-23):
 * 1. ReliabilityDashboardClient radar unpin button focus restoration suppresses tooltip reopen.
 * 2. depreciation-calculator/error.tsx & reliability-analytics/error.tsx secondary button borders >= 3:1 contrast (border-slate-500).
 * 3. AdminDashboardClient sort selector mobile flex-wrap + max-w-full and sticky left-0 table scroll hint.
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');

function readRel(relPath) {
  return fs.readFileSync(path.join(PROJECT_ROOT, relPath), 'utf-8');
}

const relClientSrc = readRel('src/app/reliability-analytics/ReliabilityDashboardClient.tsx');
const depErrorSrc = readRel('src/app/depreciation-calculator/error.tsx');
const relErrorSrc = readRel('src/app/reliability-analytics/error.tsx');
const adminClientSrc = readRel('src/app/secret-admin-reports/AdminDashboardClient.tsx');

test('ReliabilityDashboardClient: radar unpin button restores focus without re-opening tooltip', () => {
  assert.match(
    relClientSrc,
    /const focusRadarAxisWithoutTooltip = useCallback\(\(targetId: string\) => \{[\s\S]*?suppressRadarTooltipOnFocusRef\.current = true;[\s\S]*?try \{[\s\S]*?axisEl\.focus\(\);[\s\S]*?\} finally \{[\s\S]*?suppressRadarTooltipOnFocusRef\.current = false;[\s\S]*?\}/,
    'focusRadarAxisWithoutTooltip must wrap axisEl.focus() with suppressRadarTooltipOnFocusRef try/finally'
  );

  // Both Escape handler and unpin button must use focusRadarAxisWithoutTooltip
  const escapeBlock = relClientSrc.match(
    /if \(wasInTooltip && returnFocusId\) \{[\s\S]*?\n\s*\}/
  );
  assert.ok(escapeBlock, 'Must find Escape focus restoration block');
  assert.ok(
    escapeBlock[0].includes('focusRadarAxisWithoutTooltip(returnFocusId)'),
    'Escape handler must call focusRadarAxisWithoutTooltip(returnFocusId)'
  );

  const unpinButtonBlock = relClientSrc.match(
    /id="radar-compare-tooltip"[\s\S]*?고정 해제[\s\S]*?<\/button>/
  );
  assert.ok(unpinButtonBlock, 'Must find radar unpin button inside #radar-compare-tooltip');
  assert.ok(
    unpinButtonBlock[0].includes('setPinnedRadarCategory(null);') &&
      unpinButtonBlock[0].includes('setHoveredRadarCategory(null);') &&
      unpinButtonBlock[0].includes('focusRadarAxisWithoutTooltip(targetId);'),
    'Unpin button onClick must clear radar state and call focusRadarAxisWithoutTooltip(targetId)'
  );

  // Behavioral simulation of synchronous .focus() -> onFocus sequence
  const suppressRef = { current: false };
  let hovered = 'battery';
  let pinned = 'battery';
  let focused = null;

  const axisOnFocus = (code) => {
    focused = code;
    if (suppressRef.current) {
      suppressRef.current = false;
      return;
    }
    hovered = code;
  };

  const focusWithoutTooltip = (code) => {
    suppressRef.current = true;
    try {
      // Simulate synchronous DOM .focus() triggering React onFocus
      axisOnFocus(code);
    } finally {
      suppressRef.current = false;
    }
  };

  pinned = null;
  hovered = null;
  focusWithoutTooltip('battery');
  assert.equal(pinned, null);
  assert.equal(hovered, null, 'Tooltip must remain closed when focus returns from unpin button');
  assert.equal(focused, 'battery');
  assert.equal(suppressRef.current, false);
});

test('error.tsx boundaries: secondary reload and home controls use border-slate-500 for WCAG 1.4.11 contrast', () => {
  for (const [name, src] of [
    ['src/app/depreciation-calculator/error.tsx', depErrorSrc],
    ['src/app/reliability-analytics/error.tsx', relErrorSrc],
  ]) {
    const reloadBtn = src.match(/aria-label="페이지 새로고침"[\s\S]*?className="([^"]+)"/);
    assert.ok(reloadBtn, `${name}: must find reload button`);
    assert.ok(
      reloadBtn[1].includes('border-slate-500') && !reloadBtn[1].includes('border-slate-200'),
      `${name}: reload button must use border-slate-500 instead of border-slate-200`
    );

    const homeLink = src.match(/aria-label="메인 홈으로 이동"[\s\S]*?className="([^"]+)"/);
    assert.ok(homeLink, `${name}: must find home link`);
    assert.ok(
      homeLink[1].includes('border-slate-500') && !homeLink[1].includes('border-slate-200'),
      `${name}: home link must use border-slate-500 instead of border-slate-200`
    );
  }
});

test('AdminDashboardClient: mobile sort selector wraps cleanly and table scroll hint stays sticky left-0', () => {
  const sortGroupMatch = adminClientSrc.match(
    /<div role="group" aria-label="결함 제보 정렬 기준" className="([^"]+)">\s*<span[^>]*>정렬:<\/span>\s*<div className="([^"]+)">/
  );
  assert.ok(sortGroupMatch, 'Must find sort selector group and inner button wrapper');
  assert.ok(
    sortGroupMatch[1].includes('flex-wrap') && sortGroupMatch[1].includes('max-w-full'),
    'Sort selector outer group must include flex-wrap and max-w-full'
  );
  assert.ok(
    sortGroupMatch[2].includes('flex-wrap') && sortGroupMatch[2].includes('max-w-full'),
    'Sort selector inner button wrapper must include flex-wrap and max-w-full'
  );

  const scrollHintMatch = adminClientSrc.match(
    /<div className="([^"]+)" aria-hidden="true"><span>← 좌우로 밀어서 전체 제보 내역 확인<\/span>/
  );
  assert.ok(scrollHintMatch, 'Must find AdminDashboardClient mobile table horizontal scroll hint');
  assert.ok(
    scrollHintMatch[1].includes('sm:hidden') &&
      scrollHintMatch[1].includes('sticky') &&
      scrollHintMatch[1].includes('left-0'),
    'AdminDashboardClient mobile scroll hint must include sm:hidden sticky left-0'
  );
});
