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

const adminSource = fs.readFileSync(ADMIN_CLIENT_PATH, 'utf-8');
const proxySource = fs.readFileSync(ADMIN_PROXY_PATH, 'utf-8');
const pageSource = fs.readFileSync(ADMIN_PAGE_PATH, 'utf-8');

test('AdminDashboardClient: syncedSearchRef prevents stale debounce timer after tag/clear/reset and StrictMode mount', () => {
  assert.ok(
    adminSource.includes('const syncedSearchRef = useRef(\'\')'),
    'Must track syncedSearchRef to skip redundant debounce timers'
  );
  assert.ok(
    adminSource.includes('if (searchQuery === syncedSearchRef.current) {\n      return;\n    }'),
    'Search debounce useEffect must early-return when searchQuery matches syncedSearchRef.current'
  );
  assert.ok(
    adminSource.includes('syncedSearchRef.current = clean;'),
    'handleTagClick must update syncedSearchRef synchronously'
  );
  assert.equal(
    (adminSource.match(/syncedSearchRef\.current = '';/g) || []).length,
    2,
    'handleResetFilters and handleClearSearch must both reset syncedSearchRef.current'
  );
});

test('AdminDashboardClient: reports normalization rejects nested arrays and non-string authors', () => {
  assert.ok(
    adminSource.includes('Boolean(r && typeof r === \'object\' && !Array.isArray(r))'),
    'reports normalization filter must reject array elements (!Array.isArray(r))'
  );
  assert.ok(
    adminSource.includes("typeof r.author === 'string' && r.author.trim()"),
    'author masking must check typeof r.author === string to avoid [object Object] rendering'
  );
});

test('AdminDashboardClient: KPI totalFiltered and criticalCount stay consistent at 0 when reports.length === 0', () => {
  assert.ok(
    adminSource.includes(
      'const totalFiltered =\n      reports.length > 0 &&\n      !hasClientDedup &&\n      typeof rawStats?.total_filtered_defects'
    ),
    'totalFiltered must require reports.length > 0 before trusting rawStats.total_filtered_defects'
  );
  assert.ok(
    adminSource.includes(
      'const criticalCount =\n      reports.length > 0 &&\n      !hasClientDedup &&\n      typeof rawStats?.critical_defect_count'
    ),
    'criticalCount must require reports.length > 0 before trusting rawStats.critical_defect_count'
  );
});

test('AdminDashboardClient proxy and page.tsx maintain expected exports and static metadata', () => {
  assert.ok(
    proxySource.includes("export { default } from '@/app/secret-admin-reports/AdminDashboardClient';"),
    'Proxy must re-export default AdminDashboardClient'
  );
  assert.ok(
    pageSource.includes("export const dynamic = 'force-static';") &&
      pageSource.includes('index: false'),
    'Admin reports page must remain force-static with robots noindex'
  );
});
