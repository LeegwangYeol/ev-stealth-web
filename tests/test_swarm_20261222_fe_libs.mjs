import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  rankRegionsByDepletion,
  sortRegions,
} from '../src/lib/subsidyCalculations.ts';
import { stripHtmlTags, sanitizeHtml } from '../src/lib/sanitizeUrl.ts';
import * as depCalc from '../src/lib/depreciationCalculations.ts';
import * as depData from '../src/lib/getDepreciationData.ts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB_ROOT = path.resolve(__dirname, '..');

test('rankRegionsByDepletion rejects Infinity/-Infinity/NaN for depletionRate and remainingUnits while sortRegions keeps Infinity first', () => {
  const regions = [
    {
      region_id: 'R-INF',
      name_ko: '무한지역',
      categories: {
        passenger: {
          announced_units: 100,
          applied_units: 90,
          depletion_rate: Infinity,
          remaining_units: Infinity,
        },
      },
    },
    {
      region_id: 'R-NEG-INF',
      name_ko: '음무한지역',
      categories: {
        passenger: {
          announced_units: 100,
          applied_units: 50,
          depletion_rate: -Infinity,
          remaining_units: -Infinity,
        },
      },
    },
    {
      region_id: 'R-NORMAL',
      name_ko: '정상지역',
      categories: {
        passenger: {
          announced_units: 100,
          applied_units: 80,
          depletion_rate: 80.0,
          remaining_units: 20,
        },
      },
    },
  ];

  // sortRegions preserves Infinity-first ordering via extractRegionSortMetric
  const sorted = sortRegions(regions, 'DEPLETION_DESC', 'passenger');
  assert.equal(sorted[0].region_id, 'R-INF');

  // rankRegionsByDepletion falls back to finite calculated metrics
  const ranked = rankRegionsByDepletion(regions, 'passenger');
  assert.equal(ranked.length, 3);

  for (const entry of ranked) {
    assert.ok(Number.isFinite(entry.depletionRate), `${entry.regionId} depletionRate must be finite`);
    assert.ok(Number.isFinite(entry.remainingUnits), `${entry.regionId} remainingUnits must be finite`);
  }

  const infEntry = ranked.find((r) => r.regionId === 'R-INF');
  assert.ok(infEntry);
  assert.equal(infEntry.depletionRate, 90.0);
  assert.equal(infEntry.remainingUnits, 10);

  const negInfEntry = ranked.find((r) => r.regionId === 'R-NEG-INF');
  assert.ok(negInfEntry);
  assert.equal(negInfEntry.depletionRate, 50.0);
  assert.equal(negInfEntry.remainingUnits, 50);

  // Ensure JSON serialization does not turn rates/units into null
  const roundTripped = JSON.parse(JSON.stringify(ranked));
  for (const entry of roundTripped) {
    assert.equal(typeof entry.depletionRate, 'number');
    assert.equal(typeof entry.remainingUnits, 'number');
  }
});

test('stripHtmlTags preserves ordinary on-prefixed words with = while stripping real DOM/SVG event handlers', () => {
  assert.equal(
    stripHtmlTags('one=two online=true only=1 on=off offline=false once=1 onto=next'),
    'one=two online=true only=1 on=off offline=false once=1 onto=next'
  );
  assert.equal(
    sanitizeHtml('정비 비율 one=2, 상태 online=true, 옵션 only=1 확인'),
    '정비 비율 one=2, 상태 online=true, 옵션 only=1 확인'
  );

  // Real DOM/SVG event handler attributes and javascript: URIs must still be stripped
  assert.equal(stripHtmlTags('정상 <img src=x onerror=alert(1)> 텍스트'), '정상 텍스트');
  assert.equal(stripHtmlTags('정상 <svg><svg></svg>onload=alert(1)</svg> 보고'), '정상 보고');
  assert.equal(stripHtmlTags('bad onmouseover="alert(1)" text'), 'bad text');
  assert.equal(stripHtmlTags("bad onfocus='alert(1)' text"), 'bad text');
  assert.equal(stripHtmlTags('bad ononline=alert(1) onoffline=alert(1) text'), 'bad text');
  assert.equal(stripHtmlTags('bad onbegin=alert(1) onwebkitanimationend=alert(1) text'), 'bad text');
  assert.equal(stripHtmlTags('javascript:alert(1)'), 'alert(1)');
});

test('getDepreciationData and depreciationCalculations share identical single-source-of-truth fallback constants', () => {
  const fb = depData.DEFAULT_FALLBACK_DEPRECIATION_DATABASE;

  assert.deepEqual(fb.chemistries, depCalc.DEFAULT_CHEMISTRY_PROFILES);
  assert.equal(fb.chemistries.LFP.calendar_baseline_annual_loss_pct, 0.9);
  assert.equal(fb.chemistries.LFP.dcfc_acceleration_multiplier_max, 1.35);

  assert.deepEqual(fb.adjustment_factors.warranty_cliff, depCalc.DEFAULT_ADJUSTMENT_FACTORS.warranty_cliff);
  assert.deepEqual(fb.adjustment_factors.battery_chemistry, depCalc.DEFAULT_ADJUSTMENT_FACTORS.battery_chemistry);
  assert.deepEqual(fb.adjustment_factors.mileage_sensitivity, depCalc.DEFAULT_ADJUSTMENT_FACTORS.mileage_sensitivity);
  assert.equal(fb.adjustment_factors.mileage_sensitivity.penalty_per_10000km_excess, -0.015);
  assert.equal(fb.adjustment_factors.mileage_sensitivity.bonus_per_10000km_deficit, 0.01);

  assert.deepEqual(fb.battery_replacement_costs, depCalc.DEFAULT_REPLACEMENT_TIERS);
  assert.deepEqual(fb.subsidy_clawback_schedule.tiers, depCalc.DEFAULT_CLAWBACK_TIERS);
  assert.deepEqual(fb.tco_parameters, depCalc.DEFAULT_TCO_PARAMETERS);
  assert.deepEqual(fb.models[0], depCalc.FALLBACK_MODEL);

  // Pure vs data-loader calculation parity when custom/fallback constants apply
  const batPure = depCalc.simulateBatteryHealth({ chemistry: 'LFP', years: 5, totalKm: 75000 });
  const batCustomFromFb = depCalc.simulateBatteryHealth(
    { chemistry: 'LFP', years: 5, totalKm: 75000 },
    fb.chemistries,
    fb.battery_replacement_costs
  );
  assert.deepEqual(batPure, batCustomFromFb);

  const depPure = depCalc.calculateDepreciation({ years: 3, mileageKm: 65000 });
  const depWithFbFactors = depCalc.calculateDepreciation(
    { years: 3, mileageKm: 65000 },
    { adjustmentFactors: fb.adjustment_factors }
  );
  assert.deepEqual(depPure, depWithFbFactors);
});

test('layout.tsx removes dead tailwindcss-animate utility classes and applies responsive scroll-mt on #main-content', () => {
  const layoutSrc = fs.readFileSync(path.join(WEB_ROOT, 'src/app/layout.tsx'), 'utf-8');
  assert.ok(layoutSrc.includes('<html lang="ko" suppressHydrationWarning>'));
  assert.equal(layoutSrc.includes('animate-in'), false);
  assert.equal(layoutSrc.includes('fade-in'), false);
  assert.equal(layoutSrc.includes('slide-in-from-top-2'), false);
  assert.ok(/id="main-content"[^>]*scroll-mt-24\s+md:scroll-mt-36/.test(layoutSrc));
});

test('page.tsx entrypoint cards use aria-labelledby and aria-describedby instead of overriding aria-label', () => {
  const pageSrc = fs.readFileSync(path.join(WEB_ROOT, 'src/app/page.tsx'), 'utf-8');
  const linkMatches = pageSrc.match(/<Link\b[\s\S]*?<\/Link>/g) ?? [];
  assert.equal(linkMatches.length, 10, 'Expected 10 service/guide Link cards on home page');

  for (const card of linkMatches) {
    const openingTag = card.match(/<Link\b[^>]*>/)?.[0] ?? '';
    assert.equal(openingTag.includes('aria-label='), false, `Home card <Link> must not override with aria-label: ${openingTag}`);
    const labelledBy = openingTag.match(/aria-labelledby="([^"]+)"/)?.[1];
    const describedBy = openingTag.match(/aria-describedby="([^"]+)"/)?.[1];
    assert.ok(labelledBy, `Home card <Link> missing aria-labelledby: ${openingTag}`);
    assert.ok(describedBy, `Home card <Link> missing aria-describedby: ${openingTag}`);

    for (const idRef of [...labelledBy.split(/\s+/), ...describedBy.split(/\s+/)]) {
      assert.ok(card.includes(`id="${idRef}"`), `Card missing referenced id="${idRef}"`);
    }
  }
});

test('brand/latest pages add scroll-mt-* to heading anchors and remove redundant table aria-label', () => {
  const routes = ['2026-latest', 'byd', 'tesla', 'hyundai-kia', 'global-brands'];
  for (const route of routes) {
    const src = fs.readFileSync(path.join(WEB_ROOT, `src/app/${route}/page.tsx`), 'utf-8');
    const tableTags = src.match(/<table\b[^>]*>/g) ?? [];
    assert.ok(tableTags.length >= 1, `${route} must have at least one <table>`);
    for (const t of tableTags) {
      assert.equal(t.includes('aria-label='), false, `${route} <table> must not declare redundant aria-label overriding <caption>: ${t}`);
    }

    const h2Tags = src.match(/<h2\b[^>]*id="heading-[^"]+"[^>]*>/g) ?? [];
    assert.ok(h2Tags.length >= 2, `${route} must have heading-id h2 anchors`);
    for (const h2 of h2Tags) {
      assert.ok(h2.includes('scroll-mt-24'), `${route} heading anchor missing scroll-mt-24: ${h2}`);
    }
  }
});
