/**
 * tests/test_frontend_remediation_20261206.mjs
 * Targeted regression suite verifying WCAG AA contrast, focus-not-obscured,
 * label-in-name, live-region mounting, and test harness fixes (2026-12-06).
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const WEB_ROOT = path.resolve(__dirname, '..');

function readRel(relPath) {
  return fs.readFileSync(path.join(WEB_ROOT, relPath), 'utf-8');
}

test('SubsidyTrackerClient: #panel-regional-grid provides explicit dark surface for white/slate-300 text', () => {
  const src = readRel('src/app/subsidy-tracker/SubsidyTrackerClient.tsx');
  const panelMatch = src.match(/<section[\s\S]*?id="panel-regional-grid"[\s\S]*?>/);
  assert.ok(panelMatch, 'Must locate <section id="panel-regional-grid">');
  const panelTag = panelMatch[0];

  assert.ok(panelTag.includes('bg-slate-950'), '#panel-regional-grid must declare bg-slate-950');
  assert.ok(panelTag.includes('rounded-2xl'), '#panel-regional-grid must keep rounded-2xl');
  assert.ok(/p-\d/.test(panelTag), '#panel-regional-grid must declare padding');
  assert.ok(
    src.includes('id="regional-grid-heading" className="text-xl sm:text-2xl font-bold text-white'),
    'regional-grid-heading must retain text-white inside dark surface'
  );
});

test('globals.css: light-background guards use :where() and dark rules handle same-element, opacity, and gradients', () => {
  const css = readRel('src/app/globals.css');

  assert.ok(
    css.includes(':where(.bg-slate-50, .bg-slate-100, .bg-white) .text-slate-400'),
    'Light guard for text-slate-400 must be wrapped in :where()'
  );
  assert.ok(
    css.includes(':where(.bg-slate-50, .bg-slate-100, .bg-white) .text-slate-500'),
    'Light guard for text-slate-500 must be wrapped in :where()'
  );

  // Unwrapped `.bg-slate-50 .text-slate-400` with 0,2,0 specificity must not remain
  assert.equal(
    /^\s*\.bg-slate-50\s+\.text-slate-[45]00/m.test(css),
    false,
    'Must not retain high-specificity unwrapped .bg-slate-50 .text-slate-400/500 selectors'
  );

  // Same-element dark surfaces
  for (const cls of ['.bg-slate-800.text-slate-400', '.bg-slate-900.text-slate-400', '.bg-slate-950.text-slate-400']) {
    assert.ok(css.includes(cls), `globals.css must include same-element selector ${cls}`);
  }
  for (const cls of ['.bg-slate-800.text-slate-500', '.bg-slate-900.text-slate-500', '.bg-slate-950.text-slate-500']) {
    assert.ok(css.includes(cls), `globals.css must include same-element selector ${cls}`);
  }

  // Opacity & gradient dark surfaces
  assert.ok(css.includes('bg-slate-900/'), 'globals.css must cover bg-slate-900/* opacity backgrounds');
  assert.ok(css.includes('.from-slate-900 .text-slate-400'), 'globals.css must cover dark gradient backgrounds');
});

test('PdiChecklistClient: sticky progress/tablist offsets below global header and sections have scroll-mt-*', () => {
  const src = readRel('src/app/pdi-checklist/PdiChecklistClient.tsx');

  assert.equal(
    src.includes('sticky top-0'),
    false,
    'PdiChecklistClient must not pin sticky bar at top-0 behind global header'
  );
  assert.ok(
    src.includes('sticky top-16 sm:top-[68px]') && src.includes('z-20'),
    'Sticky progress/tablist container must offset below global header with z-20'
  );

  const tabpanelMatch = src.match(/id="pdi-checklist-tabpanel"[\s\S]{0,250}className="[^"]*"/);
  assert.ok(tabpanelMatch && tabpanelMatch[0].includes('scroll-mt-'), '#pdi-checklist-tabpanel must include scroll-mt-*');

  const fieldsetMatch = src.match(/<fieldset[\s\S]*?aria-labelledby=\{headingId\}[\s\S]*?>/);
  assert.ok(fieldsetMatch && fieldsetMatch[0].includes('scroll-mt-'), 'Checklist <fieldset> sections must include scroll-mt-*');
});

test('RecallPortalClient: sample VIN buttons satisfy Label-in-Name and #search-result-section stays mounted', () => {
  const src = readRel('src/app/recall-portal/RecallPortalClient.tsx');

  // 1. Sample VIN quick-selector Label-in-Name alignment
  assert.ok(
    src.includes("const displayModelName = item.model_name || '차종 미상';") &&
      src.includes("const displayBrand = item.brand || '제조사 미상';") &&
      src.includes('const displayPrefix = `${item.prefix}...`;'),
    'Sample VIN buttons must share display constants with consistent fallbacks'
  );
  assert.ok(
    src.includes('aria-label={`${displayModelName} ${displayBrand} ${displayPrefix} 샘플 차대번호('),
    'Sample VIN button aria-label must match visible order: model -> brand -> prefix...'
  );

  // 2. Permanent #search-result-section mount in DOM
  const sectionIdx = src.indexOf('id="search-result-section"');
  assert.ok(sectionIdx !== -1, 'Must locate #search-result-section');
  const beforeSection = src.slice(Math.max(0, sectionIdx - 250), sectionIdx);
  assert.equal(
    beforeSection.includes('{checkResult && ('),
    false,
    '#search-result-section must not be conditionally mounted inside {checkResult && (...)}'
  );
  assert.ok(
    src.includes("className={checkResult ? 'space-y-6 scroll-mt-24 focus:outline-none' : 'sr-only'}"),
    '#search-result-section must stay permanently mounted and visually hidden via sr-only when empty'
  );
});

test('ReliabilityDashboardClient: select controls do not override htmlFor labels with mismatched aria-label', () => {
  const src = readRel('src/app/reliability-analytics/ReliabilityDashboardClient.tsx');

  const selectIds = [
    'compare-brand-a-select',
    'compare-brand-b-select',
    'mobile-brand-filter-select',
  ];

  for (const id of selectIds) {
    assert.ok(src.includes(`htmlFor="${id}"`), `Must have <label htmlFor="${id}">`);
    const idIdx = src.indexOf(`id="${id}"`);
    assert.ok(idIdx !== -1, `Must locate <select id="${id}">`);
    const tagStart = src.lastIndexOf('<select', idIdx);
    const tagEnd = src.indexOf('className=', idIdx);
    const selectTagHeader = src.slice(tagStart, tagEnd);
    assert.equal(
      selectTagHeader.includes('aria-label='),
      false,
      `<select id="${id}"> must not override its <label htmlFor> with aria-label`
    );
  }
});

test('Test harnesses: security audit awaits async test without temp fixture, stress matrix uses ceil and exits non-zero on failures', () => {
  const secAudit = readRel('tests/test_security_sanitization_audit.mjs');
  assert.ok(
    secAudit.includes("await testAsync('getDailyReports correctly loads and sanitizes raw report items'"),
    'test_security_sanitization_audit.mjs must await testAsync for getDailyReports test'
  );
  assert.equal(
    secAudit.includes('temp_security_daily_fixture.ts'),
    false,
    'test_security_sanitization_audit.mjs must not rely on fixed temp_security_daily_fixture.ts'
  );

  const stressMatrix = readRel('tests/adversarial_stress_matrix.mjs');
  assert.ok(
    stressMatrix.includes('tco.yearlyBreakdown.length !== Math.ceil(yr)'),
    'adversarial_stress_matrix.mjs must validate TCO pro-rata length against Math.ceil(yr)'
  );
  assert.ok(
    stressMatrix.includes('if (results.failures.length > 0)') && stressMatrix.includes('process.exit(1)'),
    'adversarial_stress_matrix.mjs must exit non-zero when results.failures.length > 0'
  );
});
