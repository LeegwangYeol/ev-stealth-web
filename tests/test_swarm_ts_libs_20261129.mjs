import assert from 'node:assert/strict';
import { test } from 'node:test';

import { stripHtmlTags, sanitizeHtml } from '../src/lib/sanitizeUrl.ts';
import { calculateSubsidyClawback as calculateClawbackCalc } from '../src/lib/depreciationCalculations.ts';
import { calculateSubsidyClawback as calculateClawbackData } from '../src/lib/getDepreciationData.ts';
import {
  compareRegions,
  sortRegions,
  compareModels,
  sortModels,
} from '../src/lib/subsidyCalculations.ts';
import {
  normalizeReport as normalizeReportCalc,
  getFallbackReportData as getFallbackReportDataCalc,
  getFallbackMockReportData as getFallbackMockReportDataCalc,
} from '../src/lib/reportCalculations.ts';
import {
  normalizeReport as normalizeReportDaily,
  getFallbackReportData as getFallbackReportDataDaily,
  getFallbackMockReportData as getFallbackMockReportDataDaily,
} from '../src/lib/getDailyReports.ts';

test('stripHtmlTags handles repeated unclosed executable tags with trailing closing tag in O(N) time', () => {
  const repeatedOpenWithTrailingClose = '<script>'.repeat(20000) + 'hello</div>';
  const t0 = performance.now();
  const out = stripHtmlTags(repeatedOpenWithTrailingClose);
  const elapsedMs = performance.now() - t0;

  assert.equal(out, 'hello');
  assert.ok(elapsedMs < 200, `Expected O(N) runtime (<200ms), got ${elapsedMs.toFixed(1)}ms`);

  // Multi-tag unclosed mix + valid closed executable block + rewind split tag still work accurately
  const mixed =
    '<script><style><iframe>' +
    '<script>alert(1)</script>' +
    '<scr<style>x</style>ipt>evil()</script>' +
    '<object>keep_text</div>';
  const mixedOut = sanitizeHtml(mixed);
  assert.ok(!mixedOut.includes('alert(1)'));
  assert.ok(!mixedOut.includes('evil()'));
  assert.equal(mixedOut, 'keep_text');
});

test('calculateSubsidyClawback formats inter-transfer KRW amounts explicitly with ko-KR locale', () => {
  const seenLocales = [];
  const origToLocaleString = Number.prototype.toLocaleString;
  Number.prototype.toLocaleString = function patchedToLocaleString(locale, options) {
    seenLocales.push(locale);
    return origToLocaleString.call(this, locale, options);
  };

  try {
    for (const fn of [calculateClawbackCalc, calculateClawbackData]) {
      seenLocales.length = 0;
      const res = fn(2, 4_000_000, 'inter', 6_500_000);
      assert.equal(res.localClawbackKrw, 2_800_000);
      assert.ok(res.explanation.includes('4,000,000원'));
      assert.ok(res.explanation.includes('2,800,000원'));
      assert.equal(seenLocales.length, 2);
      assert.deepEqual(seenLocales, ['ko-KR', 'ko-KR']);
    }
  } finally {
    Number.prototype.toLocaleString = origToLocaleString;
  }
});

test('subsidy region and model tie-breakers use deterministic explicit locale collation', () => {
  const r1 = { region_id: 'seoul_b', name_ko: '서울' };
  const r2 = { region_id: 'seoul_a', name_ko: '서울' };
  const sortedRegions = sortRegions([r1, r2], 'NAME_ASC');
  assert.deepEqual(
    sortedRegions.map((r) => r.region_id),
    ['seoul_a', 'seoul_b']
  );
  assert.ok(compareRegions(r2, r1, 'NAME_ASC') < 0);

  const m1 = { model_id: 'model_b', name_ko: '아이오닉5', price_krw: 50_000_000 };
  const m2 = { model_id: 'model_a', name_ko: '아이오닉5', price_krw: 50_000_000 };
  const sortedModels = sortModels([m1, m2], 'NAME_ASC');
  assert.deepEqual(
    sortedModels.map((m) => m.model_id),
    ['model_a', 'model_b']
  );
  assert.ok(compareModels(m2, m1, 'NAME_ASC') < 0);
});

test('report fallback timestamps and missing-date fallbacks are deterministic for SSR hydration', () => {
  for (const getFallback of [getFallbackReportDataCalc, getFallbackReportDataDaily]) {
    const a = getFallback();
    const b = getFallback();
    assert.equal(a.generated_at, '2026-01-01T00:00:00.000Z');
    assert.equal(b.generated_at, '2026-01-01T00:00:00.000Z');
  }

  for (const getFallbackMock of [getFallbackMockReportDataCalc, getFallbackMockReportDataDaily]) {
    const a = getFallbackMock();
    const b = getFallbackMock();
    assert.equal(a.generated_at, '2026-01-01T00:00:00.000Z');
    assert.equal(b.generated_at, '2026-01-01T00:00:00.000Z');
  }

  for (const normalizeFn of [normalizeReportCalc, normalizeReportDaily]) {
    const normalized = normalizeFn({ id: 'missing-date-1', title: '테스트' }, 0);
    assert.equal(normalized.date, '2026-01-01');
  }
});
