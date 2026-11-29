import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import path from 'node:path';

import {
  getAllEnrichedModels,
  getModelReliabilityById,
  getDefectsForModel,
  getModelYearEvaluation,
} from '../src/lib/reliabilityCalculations.ts';
import {
  DEFAULT_RECALL_METADATA as DEFAULT_RECALL_METADATA_CALC,
  validateRecallDatabaseSchema as validateRecallSchemaCalc,
} from '../src/lib/recallCalculations.ts';
import {
  DEFAULT_RECALL_METADATA as DEFAULT_RECALL_METADATA_DATA,
  validateRecallDatabaseSchema as validateRecallSchemaData,
  getRecallDatabase,
} from '../src/lib/getRecallData.ts';

test('enrichModelItem unconditionally normalizes YearEvaluation.verdict while getDefectsForModel filters missing raw verdicts', () => {
  const rawDb = {
    metadata: { version: '1.0.0' },
    repair_cost_matrix: [],
    brands: [
      {
        id: 'hyundai',
        name_ko: '현대자동차',
        name_en: 'Hyundai',
        country: 'KR',
        overall_dsi: 52,
        total_reports: 120,
        critical_issue_rate: 12,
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
              { year: 2021, dsi_score: 65, incident_rate: 20 }, // missing verdict
              { year: 2022, verdict: '', dsi_score: 55, incident_rate: 15 }, // empty verdict
              { year: 2023, verdict: '   ', dsi_score: 50, incident_rate: 12 }, // whitespace verdict
              { year: 2024, verdict: null, dsi_score: 40, incident_rate: 10 }, // null verdict
              { year: 2025, verdict: 123, dsi_score: 35, incident_rate: 8 }, // non-string verdict
              { year: 2026, verdict: 'UNKNOWN_VERDICT', dsi_score: 30, incident_rate: 6 }, // unknown verdict string
              { year: 2027, verdict: ' buy_safe ', dsi_score: 20, incident_rate: 4 }, // valid padded lowercase verdict
              { year: 2028, verdict: 'avoid', dsi_score: 85, incident_rate: 40 }, // valid lowercase verdict
            ],
          },
        ],
      },
    ],
  };

  const enrichedAll = getAllEnrichedModels(rawDb);
  assert.equal(enrichedAll.length, 1);
  assert.equal(enrichedAll[0].year_evaluations.length, 8);
  assert.deepEqual(
    enrichedAll[0].year_evaluations.map((y) => [y.year, y.verdict]),
    [
      [2021, 'CAUTION'],
      [2022, 'CAUTION'],
      [2023, 'CAUTION'],
      [2024, 'CAUTION'],
      [2025, 'CAUTION'],
      [2026, 'CAUTION'],
      [2027, 'BUY_SAFE'],
      [2028, 'AVOID'],
    ]
  );

  const byId = getModelReliabilityById('ioniq5', rawDb);
  assert.ok(byId);
  assert.equal(byId.year_evaluations.length, 8);
  for (const ev of byId.year_evaluations) {
    assert.ok(
      ev.verdict === 'BUY_SAFE' || ev.verdict === 'CAUTION' || ev.verdict === 'AVOID',
      `Expected valid ModelYearVerdict, got ${String(ev.verdict)}`
    );
  }

  // getDefectsForModel must still exclude entries whose raw verdict is missing, empty, null, or non-string
  const defects = getDefectsForModel('ioniq5', rawDb);
  assert.deepEqual(
    defects.map((y) => [y.year, y.verdict]),
    [
      [2026, 'CAUTION'],
      [2027, 'BUY_SAFE'],
      [2028, 'AVOID'],
    ]
  );

  assert.equal(getModelYearEvaluation('ioniq5', 2021, rawDb), undefined);
  assert.equal(getModelYearEvaluation('ioniq5', 2022, rawDb), undefined);
  assert.equal(getModelYearEvaluation('ioniq5', 2024, rawDb), undefined);
  assert.equal(getModelYearEvaluation('ioniq5', 2025, rawDb), undefined);
  assert.equal(getModelYearEvaluation('ioniq5', 2027, rawDb)?.verdict, 'BUY_SAFE');
  assert.equal(getModelYearEvaluation('ioniq5', 2028, rawDb)?.verdict, 'AVOID');
});

test('validateRecallDatabaseSchema and getRecallDatabase use deterministic DEFAULT_RECALL_METADATA.updated_at fallback', () => {
  assert.equal(DEFAULT_RECALL_METADATA_CALC.updated_at, '2026-01-01T00:00:00.000Z');
  assert.equal(DEFAULT_RECALL_METADATA_DATA.updated_at, '2026-01-01T00:00:00.000Z');

  const missingMetaPayloads = [
    { recalls: [], battery_profiles: [], vin_prefixes: [] },
    { metadata: {}, recalls: [], battery_profiles: [], vin_prefixes: [] },
    { metadata: { version: '2.0.0', updated_at: '' }, recalls: [], battery_profiles: [], vin_prefixes: [] },
    { metadata: { version: '2.0.0', updated_at: '   ' }, recalls: [], battery_profiles: [], vin_prefixes: [] },
    { metadata: { version: '2.0.0', updated_at: null }, recalls: [], battery_profiles: [], vin_prefixes: [] },
  ];

  for (const validateFn of [validateRecallSchemaCalc, validateRecallSchemaData]) {
    for (const payload of missingMetaPayloads) {
      const resA = validateFn(payload);
      const resB = validateFn(payload);
      assert.ok(resA.database);
      assert.ok(resB.database);
      assert.equal(resA.database.metadata.updated_at, '2026-01-01T00:00:00.000Z');
      assert.equal(resB.database.metadata.updated_at, '2026-01-01T00:00:00.000Z');
    }

    const explicitPayload = {
      metadata: { version: '2.1.0', updated_at: '2026-05-10T03:00:00.000Z' },
      recalls: [],
      battery_profiles: [],
      vin_prefixes: [],
    };
    const explicitRes = validateFn(explicitPayload);
    assert.equal(explicitRes.valid, true);
    assert.equal(explicitRes.database?.metadata.updated_at, '2026-05-10T03:00:00.000Z');
  }

  // Ensure getRecallDatabase succeeds deterministically and fallback paths do not call new Date().toISOString()
  const db = getRecallDatabase();
  assert.equal(typeof db.metadata.updated_at, 'string');
  assert.ok(db.metadata.updated_at.trim().length > 0);

  const getRecallSrc = fs.readFileSync(
    path.resolve(process.cwd(), 'src/lib/getRecallData.ts'),
    'utf8'
  );
  const schemaAndLoaderMatch = getRecallSrc.match(
    /export function validateRecallDatabaseSchema[\s\S]*?export function validateVinString/
  );
  assert.ok(schemaAndLoaderMatch, 'Expected validateRecallDatabaseSchema..validateVinString block');
  assert.equal(
    schemaAndLoaderMatch[0].includes('new Date().toISOString()'),
    false,
    'Recall schema validation and database fallback loader must not use non-deterministic new Date().toISOString()'
  );
});
