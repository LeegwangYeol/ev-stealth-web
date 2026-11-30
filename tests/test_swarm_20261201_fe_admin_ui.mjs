import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');

const ADMIN_CLIENT_PATH = path.join(PROJECT_ROOT, 'src/app/secret-admin-reports/AdminDashboardClient.tsx');
const ADMIN_PROXY_PATH = path.join(PROJECT_ROOT, 'src/components/AdminDashboardClient.tsx');
const ADMIN_PAGE_PATH = path.join(PROJECT_ROOT, 'src/app/secret-admin-reports/page.tsx');
const ADMIN_ERROR_PATH = path.join(PROJECT_ROOT, 'src/app/secret-admin-reports/error.tsx');
const ADMIN_LOADING_PATH = path.join(PROJECT_ROOT, 'src/app/secret-admin-reports/loading.tsx');

const adminSource = fs.readFileSync(ADMIN_CLIENT_PATH, 'utf-8');

test('AdminDashboardClient: maskReportPii & vehicle_brand sanitization guards', () => {
  assert.ok(
    adminSource.includes('const stripped = sanitizeText(stripHtmlTags(raw));'),
    'maskReportPii must sanitize control/bidi chars after stripHtmlTags'
  );
  assert.ok(
    adminSource.includes("masked === '익명 제보자' && stripped !== '익명 제보자' ? '' : masked"),
    'maskReportPii must never leak 익명 제보자 fallback into non-author fields'
  );
  assert.ok(
    adminSource.includes('const maskedBrand = maskReportPii(r.vehicle_brand);') &&
      adminSource.includes('const normBrand = normalizeBrand(maskedBrand);'),
    'vehicle_brand must be HTML/PII-masked before normalizeBrand populates filter dropdown'
  );
  assert.ok(
    adminSource.includes('const clean = rawBrand.trim();\n  if (!clean) return \'기타\';'),
    'normalizeBrand must map whitespace-only brands to 기타'
  );
});

test('AdminDashboardClient: statistics top_model/top_platform fallback after sanitization, uid/id guards, and modal flex wrap', () => {
  assert.ok(
    adminSource.includes('if (reports.length > 0 && (!safeTopModel || !safeTopPlatform))'),
    'statistics must fall back to computed top model/platform when rawStats values sanitize to empty'
  );
  assert.ok(
    adminSource.includes("typeof r.id === 'number' && Number.isFinite(r.id)"),
    'safeId must reject non-finite numeric IDs (NaN/Infinity)'
  );
  assert.ok(
    adminSource.includes("replace(/\\s+/g, '_')"),
    '_uid must sanitize whitespace so aria-describedby IDs remain single valid tokens'
  );
  assert.ok(
    adminSource.includes('function getSeverityWeight('),
    'Shared getSeverityWeight helper must unify critical/recent severity sorting'
  );
  assert.ok(
    adminSource.includes('className="space-y-1 min-w-0 flex-1"') &&
      adminSource.includes('className="shrink-0 p-2 min-w-[44px] min-h-[44px]'),
    'Modal header must apply min-w-0 flex-1 and shrink-0 close button to guard mobile overflow'
  );
});

test('Admin route companion files exist and maintain private/a11y invariants', () => {
  const proxySrc = fs.readFileSync(ADMIN_PROXY_PATH, 'utf-8');
  const pageSrc = fs.readFileSync(ADMIN_PAGE_PATH, 'utf-8');
  const errorSrc = fs.readFileSync(ADMIN_ERROR_PATH, 'utf-8');
  const loadingSrc = fs.readFileSync(ADMIN_LOADING_PATH, 'utf-8');

  assert.ok(proxySrc.includes("from '@/app/secret-admin-reports/AdminDashboardClient'"));
  assert.ok(pageSrc.includes('index: false') && pageSrc.includes('follow: false'));
  assert.ok(errorSrc.includes('role="alert"') && errorSrc.includes('min-h-[44px]'));
  assert.ok(loadingSrc.includes('role="status"') && loadingSrc.includes('motion-reduce:animate-none'));
});
