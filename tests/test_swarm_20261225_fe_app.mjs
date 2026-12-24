import test from 'node:test';
import assert from 'node:assert/strict';

import * as recallCalc from '../src/lib/recallCalculations.ts';
import * as getRecall from '../src/lib/getRecallData.ts';
import * as getRel from '../src/lib/getReliabilityData.ts';
import * as relCalc from '../src/lib/reliabilityCalculations.ts';

test('BMW i4 base model matches trim-suffixed brake recall and battery profile without relaxing numeric collision guards', () => {
  const db = getRecall.getRecallDatabase();

  for (const mod of [recallCalc, getRecall]) {
    // 1. Base query "i4" matches trim-qualified recall & battery profile
    const res = mod.checkRecallsByModel('BMW', 'i4', 2023, db);
    assert.equal(res.valid, true);
    assert.ok(
      res.recalls.some((r) => r.id === 'RC-2024-BMW-I4-BRAKE'),
      'BMW i4 2023 must match RC-2024-BMW-I4-BRAKE'
    );
    assert.equal(res.batteryProfile?.model_id, 'bmw-i4');
    assert.notEqual(res.overallRiskGrade, 'SAFE');

    // 2. Direct model matching positive & negative collision guards
    assert.equal(mod.isModelMatchForCampaign('i4', 'i4 eDrive40, i4 M50, iX, i7'), true);
    assert.equal(mod.isModelMatchForCampaign('i4', 'i4 eDrive40 / M50'), true);
    assert.equal(mod.isModelMatchForCampaign('i4 eDrive40', 'i4'), true);

    // Distinct model numbers must still be rejected
    assert.equal(mod.isModelMatchForCampaign('i4', 'i40'), false);
    assert.equal(mod.isModelMatchForCampaign('EV6', 'EV9'), false);
    assert.equal(mod.isModelMatchForCampaign('모델 3', '모델 300'), false);
    assert.equal(mod.isModelMatchForCampaign('EQE 300', 'EQE 350+'), false);
    assert.equal(mod.isModelMatchForCampaign('i4 eDrive40', 'i4 M50'), false);
  }
});

test('Parenthetical trim qualifiers select the exact matching battery profile in checkRecallsByModel and decodeVinAndCheckRecalls', () => {
  const db = getRecall.getRecallDatabase();

  for (const mod of [recallCalc, getRecall]) {
    const rwd2024 = mod.checkRecallsByModel('테슬라', '모델 Y (RWD)', 2024, db);
    assert.equal(rwd2024.batteryProfile?.model_id, 'tesla-model-y-rwd');
    assert.equal(rwd2024.batteryProfile?.cell_supplier, 'CATL');
    assert.equal(rwd2024.batteryProfile?.recommended_soc_limit, 100);

    const lr2024 = mod.checkRecallsByModel('테슬라', '모델 Y (롱레인지/퍼포먼스)', 2024, db);
    assert.equal(lr2024.batteryProfile?.model_id, 'tesla-model-y-lr');
    assert.equal(lr2024.batteryProfile?.cell_supplier, 'LG에너지솔루션');
    assert.equal(lr2024.batteryProfile?.recommended_soc_limit, 80);

    // Partial parenthetical token match
    const lrPartial = mod.checkRecallsByModel('테슬라', '모델 Y (롱레인지)', 2024, db);
    assert.equal(lrPartial.batteryProfile?.model_id, 'tesla-model-y-lr');

    // VIN decode path with explicit parenthetical trim prefix
    const customDb = {
      ...db,
      vin_prefixes: [
        {
          prefix: 'LRWY7EK',
          wmi: 'LRW',
          brand: '테슬라',
          model_name: '모델 Y (RWD)',
          country: '중국',
          sample_full_vin: 'LRWY7EK00RC123456',
          sample_description: 'Test RWD',
          note: 'Test',
        },
      ],
    };
    const vinRes = mod.decodeVinAndCheckRecalls('LRWY7EK00RC123456', customDb);
    assert.equal(vinRes.valid, true);
    assert.equal(vinRes.decodedYear, 2024);
    assert.equal(vinRes.batteryProfile?.model_id, 'tesla-model-y-rwd');
  }
});

test('getModelsForBrand separates Genesis models from Hyundai while keeping Genesis list intact', () => {
  const db = getRecall.getRecallDatabase();

  for (const mod of [recallCalc, getRecall]) {
    const hyundaiModels = mod.getModelsForBrand('현대자동차', db);
    assert.ok(hyundaiModels.includes('아이오닉 5'));
    assert.ok(hyundaiModels.includes('아이오닉 6'));
    assert.equal(
      hyundaiModels.some((m) => /제네시스|genesis|^gv?\d+/i.test(m)),
      false,
      `Hyundai models must not include Genesis models: ${JSON.stringify(hyundaiModels)}`
    );

    const genesisModels = mod.getModelsForBrand('제네시스', db);
    assert.ok(genesisModels.includes('GV60'));
    assert.ok(genesisModels.includes('GV70 전동화'));

    // Querying GV60 under Genesis resolves genesis-gv60 battery profile and Hyundai ICCU recall
    const gv60Res = mod.checkRecallsByModel('제네시스', 'GV60', 2023, db);
    assert.equal(gv60Res.batteryProfile?.model_id, 'genesis-gv60');
    assert.ok(gv60Res.recalls.some((r) => r.id === 'RC-2024-HYUNDAI-ICCU'));
  }
});

test('Recall database metadata active_fire_campaigns matches active FIRE_HAZARD recalls', () => {
  const db = getRecall.getRecallDatabase();
  const kpis = recallCalc.calculateRecallKPIs(db);

  assert.equal(db.metadata.active_fire_campaigns, 2);
  assert.equal(db.metadata.active_fire_campaigns, kpis.activeFireHazards);
});

test('Reliability trends loader aligns metadata, category shares, and model avg_dsi with underlying data', () => {
  const db = getRel.getReliabilityTrendsData();
  const kpis = getRel.calculateReliabilityKPIs(db);

  const brandReportsSum = db.brands.reduce((sum, b) => sum + b.total_reports, 0);
  assert.equal(brandReportsSum, 1682);
  assert.equal(db.metadata.total_records_analyzed, brandReportsSum);
  assert.equal(kpis.totalAnalyzedPosts, brandReportsSum);

  // Weighted brand mean DSI across 9 brands
  assert.equal(db.metadata.avg_industry_dsi, 58.7);
  assert.equal(kpis.industryAvgDsi, 58.7);

  // Category industry_share_pct derived from summed brand category_distribution counts
  const expectedShares = {
    BATTERY_CHARGING: 29.7,
    DRIVING_POWERTRAIN: 24.9,
    SOFTWARE_ELECTRONICS: 19.3,
    BUILD_QUALITY: 14.1,
    SERVICE_REPAIR_COST: 7.8,
    COLD_WEATHER: 4.3,
  };
  const aggCats = relCalc.aggregateCategoryComplaintCounts(db.brands);
  for (const cat of db.categories ?? []) {
    assert.equal(cat.industry_share_pct, expectedShares[cat.code]);
    assert.equal(cat.industry_share_pct, aggCats[cat.code].percentage);
  }

  // Model avg_dsi matches arithmetic mean of year_evaluations[].dsi_score (rounded to 1 decimal)
  for (const brand of db.brands) {
    for (const model of brand.models) {
      if (model.year_evaluations.length > 0) {
        const mean =
          model.year_evaluations.reduce((s, y) => s + y.dsi_score, 0) /
          model.year_evaluations.length;
        const expected = Math.round(mean * 10) / 10;
        assert.equal(
          model.avg_dsi,
          expected,
          `${brand.id}/${model.id} avg_dsi (${model.avg_dsi}) must equal year mean (${expected})`
        );
      }
    }
  }
});
