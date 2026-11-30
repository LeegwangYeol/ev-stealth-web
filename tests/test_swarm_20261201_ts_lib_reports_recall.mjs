import assert from 'node:assert/strict';
import { test } from 'node:test';

import * as reportCalc from '../src/lib/reportCalculations.ts';
import * as dailyReports from '../src/lib/getDailyReports.ts';
import * as recallCalc from '../src/lib/recallCalculations.ts';
import * as recallData from '../src/lib/getRecallData.ts';

test('isModelMatchForCampaign and getModelsForBrand strip parenthetical commas before splitting target_model', () => {
  const targetWithParenCommas = '모델 S (Long Range, Plaid), 타이칸 (4S, 터보)';

  for (const mod of [recallCalc, recallData]) {
    assert.equal(mod.isModelMatchForCampaign('모델 S', targetWithParenCommas), true);
    assert.equal(mod.isModelMatchForCampaign('타이칸', targetWithParenCommas), true);
    assert.equal(mod.isModelMatchForCampaign('모델 X', targetWithParenCommas), false);

    const customDb = {
      metadata: mod.DEFAULT_RECALL_METADATA,
      vin_prefixes: [],
      battery_profiles: [],
      recalls: [
        {
          id: 'RC-PAREN-COMMA-1',
          campaign_no: 'MOLIT-2026-0001',
          agency: 'MOLIT',
          agency_ko: '국토교통부',
          brand: '테슬라',
          target_model: '모델 S (Long Range, Plaid), 모델 X',
          target_model_years: '2022 ~ 2025',
          production_date_range: '2022.01.01 ~ 2025.01.01',
          affected_kdm_units: 100,
          defect_title: '테스트 리콜',
          risk_level: 'SOFTWARE_REGULATION',
          risk_level_ko: '소프트웨어/규정',
          defect_detail: '상세',
          remedy_type: 'OTA_WIRELESS',
          remedy_type_ko: '무선(OTA) 업데이트',
          remedy_action: '업데이트',
          consumer_emergency_guide: '없음',
          service_center_contact: '080-000-0000',
          official_link: 'https://www.car.go.kr',
          status: 'ACTIVE',
        },
      ],
    };

    const models = mod.getModelsForBrand('Tesla', customDb);
    assert.deepEqual(models, ['모델 S', '모델 X']);
  }
});

test('resolveCategory and normalizeReport mask sensitive tokens and internal paths in unrecognized custom categories', () => {
  for (const mod of [reportCalc, dailyReports]) {
    const res = mod.resolveCategory(
      'CUSTOM_/Users/admin/secret_Bearer sk-proj-12345678901234567890',
      '커스텀 /Users/admin/keys Bearer sk-proj-12345678901234567890'
    );
    assert.ok(!res.code.includes('/Users/admin/'));
    assert.ok(!res.code.includes('sk-proj-'));
    assert.ok(!res.ko.includes('/Users/admin/'));
    assert.ok(!res.ko.includes('sk-proj-'));

    const norm = mod.normalizeReport(
      {
        category: 'CUSTOM_CAT',
        category_ko: '내부경로 /Users/dev/token Bearer sk-proj-12345678901234567890',
      },
      0
    );
    assert.ok(!norm.defect_category_ko.includes('/Users/dev/'));
    assert.ok(!norm.defect_category_ko.includes('sk-proj-'));
  }
});

test('calculateKPIs enforces consistent zero-state fallbacks when reports array is empty', () => {
  for (const mod of [reportCalc, dailyReports]) {
    const kpis = mod.calculateKPIs([], {
      total_scraped: 42,
      avg_negativity_score: 0.92,
      critical_defect_count: 5,
      top_model: '아이오닉5 (5건)',
      top_platform: '보배드림 (50%)',
      duplicates_removed: 3,
    });

    assert.equal(kpis.total_scraped, 42);
    assert.equal(kpis.total_filtered_defects, 0);
    assert.equal(kpis.avg_negativity_score, 0);
    assert.equal(kpis.critical_defect_count, 0);
    assert.equal(kpis.top_model, '해당 없음 (0건)');
    assert.equal(kpis.top_platform, '해당 없음 (0%)');
    assert.equal(kpis.duplicates_removed, 3);
  }
});
