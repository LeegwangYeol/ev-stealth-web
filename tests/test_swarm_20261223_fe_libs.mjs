import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  getAllEnrichedModels,
  getModelReliabilityById,
  getDefectsForModel,
  getModelYearEvaluation,
  calculateModelYearDefectTrajectory,
  getSafeDefaultModelReliability,
} from '../src/lib/reliabilityCalculations.ts';

test('missing or non-finite avg_dsi and dsi_score consistently fall back to 50.0 neutral baseline', () => {
  const nonFiniteValues = [undefined, null, NaN, Infinity, -Infinity, '', '   ', 'invalid'];

  for (const badDsi of nonFiniteValues) {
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
              overall_grade: 'C',
              avg_dsi: badDsi,
              top_category: 'BATTERY_CHARGING',
              year_evaluations: [
                {
                  year: 2024,
                  verdict: 'CAUTION',
                  dsi_score: badDsi,
                  incident_rate: 10,
                  primary_defect: '미상',
                  estimated_repair_cost: '미정',
                  chronic_symptoms: [],
                  raw_quote: '',
                },
              ],
            },
          ],
        },
      ],
    };

    const enrichedAll = getAllEnrichedModels(db);
    assert.equal(enrichedAll.length, 1);
    assert.equal(enrichedAll[0].avg_dsi, 50.0);
    assert.equal(enrichedAll[0].year_evaluations[0].dsi_score, 50.0);

    const byId = getModelReliabilityById('ioniq5', db);
    assert.ok(byId);
    assert.equal(byId.avg_dsi, 50.0);
    assert.equal(byId.year_evaluations[0].dsi_score, 50.0);

    const defects = getDefectsForModel('ioniq5', db);
    assert.equal(defects.length, 1);
    assert.equal(defects[0].dsi_score, 50.0);

    const yearEval = getModelYearEvaluation('ioniq5', 2024, db);
    assert.ok(yearEval);
    assert.equal(yearEval.dsi_score, 50.0);

    const trajectory = calculateModelYearDefectTrajectory(byId);
    assert.equal(trajectory.initialDsi, 50.0);
    assert.equal(trajectory.latestDsi, 50.0);
  }

  assert.equal(getSafeDefaultModelReliability('ioniq5', 'hyundai').avg_dsi, 50.0);
});

test('explicit 0 DSI score is preserved (not overwritten by 50.0 fallback)', () => {
  const db = {
    metadata: { version: '1.0.0' },
    repair_cost_matrix: [],
    brands: [
      {
        id: 'kia',
        name_ko: '기아',
        name_en: 'Kia',
        country: 'KR',
        overall_dsi: 0,
        total_reports: 10,
        critical_issue_rate: 0,
        category_distribution: {},
        models: [
          {
            id: 'ev3',
            name: 'EV3',
            segment: 'SUV',
            brand_id: 'kia',
            overall_grade: 'A+',
            avg_dsi: 0,
            top_category: 'BUILD_QUALITY',
            year_evaluations: [
              {
                year: 2025,
                verdict: 'BUY_SAFE',
                dsi_score: 0,
                incident_rate: 0,
                primary_defect: '없음',
                estimated_repair_cost: '0원',
                chronic_symptoms: [],
                raw_quote: '',
              },
            ],
          },
        ],
      },
    ],
  };

  const enrichedAll = getAllEnrichedModels(db);
  assert.equal(enrichedAll[0].avg_dsi, 0);
  assert.equal(enrichedAll[0].year_evaluations[0].dsi_score, 0);
  assert.equal(getModelReliabilityById('ev3', db)?.avg_dsi, 0);
  assert.equal(getDefectsForModel('ev3', db)[0].dsi_score, 0);
  assert.equal(getModelYearEvaluation('ev3', 2025, db)?.dsi_score, 0);
});
