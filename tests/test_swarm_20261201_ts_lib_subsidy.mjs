import assert from 'node:assert/strict';
import {
  parseSubsidyNumber,
  predictExhaustionDate,
  getRegionByIdFromList,
  classifyRegionGroup,
  calculateSubsidyStatistics,
  formatCurrencyKrw,
  formatManwon,
  formatBillionKrw,
} from '../src/lib/subsidyCalculations.ts';
import {
  getSubsidyDatabase,
  getAllRegions,
  getAllModels,
  getCategoryDepletion,
} from '../src/lib/getSubsidyData.ts';

// 1. ReDoS immunity on parseSubsidyNumber & predictExhaustionDate
{
  const t0 = performance.now();
  assert.equal(parseSubsidyNumber('1'.repeat(50_000) + ' x 억', { defaultKrw: -1 }), -1);
  assert.equal(parseSubsidyNumber('1'.repeat(50_000) + ' x 만원', { defaultKrw: -1 }), -1);
  assert.equal(parseSubsidyNumber('1'.repeat(50_000) + ' x 천원', { defaultKrw: -1 }), -1);
  assert.equal(predictExhaustionDate(1, 1, '2026-01-01T00:00:00' + ' '.repeat(50_000) + 'X'), null);
  assert.equal(predictExhaustionDate(1, 1, 'Jan ' + 'a'.repeat(50_000)), null);
  const elapsedMs = performance.now() - t0;
  assert.ok(elapsedMs < 200, `Expected linear-time ReDoS immunity, took ${elapsedMs.toFixed(2)}ms`);

  // Ensure normal Korean units & UTC datetimes still parse accurately
  assert.equal(parseSubsidyNumber('1억 2,500만 원'), 125_000_000);
  assert.equal(parseSubsidyNumber('5천만원'), 50_000_000);
  assert.equal(parseSubsidyNumber('5천원'), 5_000);
  assert.equal(predictExhaustionDate(0, 1, '2026-03-01T12:00:00Z (UTC)'), '2026-03-01');
  assert.equal(predictExhaustionDate(0, 1, '2026-03-01T00:30:00+09:00'), '2026-02-28');
}

// 2. getRegionByIdFromList prefers exact stripped suffix match over earlier substring match
{
  const regions = [
    { region_id: 'R-OTHER', iso_code: 'KR-98', name_ko: '서울 강남구' },
    { region_id: 'R-EXACT', iso_code: 'KR-99', name_ko: '강남구도' },
  ];
  assert.equal(getRegionByIdFromList(regions, '강남구')?.region_id, 'R-EXACT');
}

// 3. classifyRegionGroup skips whitespace-only iso_code and falls back to region_id / code
{
  assert.equal(
    classifyRegionGroup({ iso_code: '   ', region_id: 'KR-11', name_ko: '' }),
    'metropolitan_cities'
  );
  assert.equal(
    classifyRegionGroup({ iso_code: '', region_id: '   ', code: 'KR-41', name_ko: '' }),
    'provinces'
  );
}

// 4. calculateSubsidyStatistics normalizes criticalRegions regionId & nameKo to NFC
{
  const stats = calculateSubsidyStatistics({
    regions: [
      {
        region_id: 'KR-서울'.normalize('NFD'),
        name_ko: '서울특별시'.normalize('NFD'),
        overall_depletion_rate: 98.5,
      },
    ],
  });
  assert.equal(stats.criticalRegions.length, 1);
  assert.equal(stats.criticalRegions[0].regionId, 'KR-서울');
  assert.equal(stats.criticalRegions[0].nameKo, '서울특별시');
}

// 5. Cache immutability on getSubsidyDatabase(), getAllRegions(), getAllModels()
{
  const db = getSubsidyDatabase();
  assert.ok(Object.isFrozen(db));
  assert.ok(Object.isFrozen(db.metadata));
  assert.ok(Object.isFrozen(db.nationwide_summary));
  assert.ok(Object.isFrozen(db.regions));
  assert.ok(Object.isFrozen(db.popular_models_matrix));
  if (db.regions.length > 0) {
    assert.ok(Object.isFrozen(db.regions[0]));
    assert.ok(Object.isFrozen(db.regions[0].categories));
    assert.ok(Object.isFrozen(db.regions[0].categories.passenger));
  }
  assert.throws(() => {
    getAllRegions().push({});
  }, TypeError);
  assert.throws(() => {
    getAllModels().push({});
  }, TypeError);
}

// 6. Deterministic ko-KR formatting
{
  assert.equal(formatCurrencyKrw(6_500_000), '6,500,000원');
  assert.equal(formatCurrencyKrw(-0), '0원');
  assert.equal(formatManwon(54_100_000), '5,410만 원');
  assert.equal(formatBillionKrw(2105.1), '2,105.1억 원');
  const dep = getCategoryDepletion(
    {
      region_id: 'R1',
      name_ko: '테스트',
      categories: {
        passenger: { announced_units: 1234, applied_units: 1000, remaining_units: 234, depletion_rate: 81.0 },
      },
    },
    'passenger'
  );
  assert.equal(dep.formattedAnnounced, '1,234');
  assert.equal(dep.formattedApplied, '1,000');
  assert.equal(dep.formattedRemaining, '234');
}

console.log('ALL SWARM 2026-12-01 TS LIB SUBSIDY TESTS PASSED!');
