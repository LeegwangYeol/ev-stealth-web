import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  getModelYearEvaluation as getModelYearEvalPure,
  getDefectsForModel,
} from '../src/lib/reliabilityCalculations.ts';
import {
  getModelYearEvaluation as getModelYearEvalData,
  calculateStealthScore as calculateStealthScoreData,
} from '../src/lib/getReliabilityData.ts';
import { calculateTcoComparison as calculateTcoPure } from '../src/lib/depreciationCalculations.ts';
import { calculateTcoComparison as calculateTcoData } from '../src/lib/getDepreciationData.ts';
import {
  stripHtmlTags,
  sanitizeSafeUrl,
  isPrototypePollutionKey,
} from '../src/lib/sanitizeUrl.ts';

test('getModelYearEvaluation does not falsely match malformed year entries as year 0', () => {
  const db = {
    metadata: { version: '1.0.0' },
    repair_cost_matrix: [],
    brands: [
      {
        id: 'hyundai',
        name_ko: '현대자동차',
        name_en: 'Hyundai',
        country: 'KR',
        overall_dsi: 50,
        total_reports: 100,
        critical_issue_rate: 10,
        category_distribution: {},
        models: [
          {
            id: 'ioniq5',
            name: '아이오닉 5',
            segment: 'CUV',
            brand_id: 'hyundai',
            overall_grade: 'B',
            avg_dsi: 45,
            top_category: 'BATTERY_CHARGING',
            year_evaluations: [
              {
                verdict: 'AVOID',
                dsi_score: 90,
                incident_rate: 30,
                primary_defect: 'missing year',
                estimated_repair_cost: '500만',
                chronic_symptoms: [],
                raw_quote: '',
              },
              {
                year: 'not-a-year',
                verdict: 'CAUTION',
                dsi_score: 60,
                incident_rate: 15,
                primary_defect: 'bad year',
                estimated_repair_cost: '200만',
                chronic_symptoms: [],
                raw_quote: '',
              },
              {
                year: 2024,
                verdict: ' buy_safe ',
                dsi_score: 25,
                incident_rate: 5,
                primary_defect: '안정화',
                estimated_repair_cost: '80만',
                chronic_symptoms: [],
                raw_quote: '',
              },
            ],
          },
        ],
      },
    ],
  };

  for (const fn of [getModelYearEvalPure, getModelYearEvalData]) {
    assert.equal(fn('ioniq5', 0, db), undefined);
    assert.equal(fn('ioniq5', '0', db), undefined);
    const valid = fn('ioniq5', 2024, db);
    assert.ok(valid);
    assert.equal(valid.year, 2024);
    assert.equal(valid.verdict, 'BUY_SAFE');
    assert.equal(valid.dsi_score, 25);
  }

  assert.equal(getDefectsForModel('ioniq5', db).length, 3);
});

test('getReliabilityData.calculateStealthScore ignores non-plain-object array input', () => {
  const arrInput = Object.assign([], { 0: 'noise' });
  const res = calculateStealthScoreData(arrInput);
  assert.ok(Number.isFinite(res.stealthScore));
  assert.equal(res.confidenceScore, 0);
  assert.equal(res.recommendedVerdict, 'CAUTION');
});

test('calculateTcoComparison resolves ice_displacement_tiers regardless of array ordering', () => {
  const sortedTiers = [
    { max_cc: 1000, rate_per_cc_krw: 80, name: '경차' },
    { max_cc: 1600, rate_per_cc_krw: 140, name: '소형' },
    { max_cc: null, rate_per_cc_krw: 200, name: '중대형' },
  ];
  const reversedTiers = [...sortedTiers].reverse();

  for (const calcTco of [calculateTcoPure, calculateTcoData]) {
    for (const cc of [800, 1500, 2000]) {
      const a = calcTco(15000, 5, 5.2, 0.7, cc, {
        tax_parameters: { ice_displacement_tiers: sortedTiers },
      });
      const b = calcTco(15000, 5, 5.2, 0.7, cc, {
        tax_parameters: { ice_displacement_tiers: reversedTiers },
      });
      assert.equal(b.iceTotalTaxKrw, a.iceTotalTaxKrw);
      assert.equal(b.taxSavingsKrw, a.taxSavingsKrw);
    }
  }
});

test('sanitizeUrl precompiled regex helpers preserve XSS/ReDoS/prototype-pollution defenses', () => {
  const payload =
    '<scr<style>x</style>ipt>alert(1)</script>' +
    '<iframe src="x"></iframe>' +
    '&lt;svg onload=alert(1)&gt;</svg>' +
    '안전한 텍스트';
  assert.equal(stripHtmlTags(payload), '안전한 텍스트');

  assert.equal(isPrototypePollutionKey('%255f%255fproto%255f%255f'), true);
  assert.equal(isPrototypePollutionKey('modelId'), false);

  assert.equal(sanitizeSafeUrl('/path/..//evil.com'), '#');
  assert.equal(sanitizeSafeUrl('/%2e%2e%2f/evil.com'), '#');
  assert.equal(
    sanitizeSafeUrl('https://ev.or.kr/recall?model=ioniq5&__proto__[x]=1'),
    'https://ev.or.kr/recall?model=ioniq5'
  );
});
