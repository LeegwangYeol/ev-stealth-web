import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');

function relativeLuminance([r, g, b]) {
  const [rs, gs, bs] = [r, g, b].map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * rs + 0.7152 * gs + 0.0722 * bs;
}

function contrastRatio(rgb1, rgb2) {
  const l1 = relativeLuminance(rgb1);
  const l2 = relativeLuminance(rgb2);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

test('BrandComparisonNav UI controls meet WCAG 2.1 SC 1.4.11 >= 3.0:1 border contrast', () => {
  const SLATE_500 = [100, 116, 139]; // #64748b
  const SLATE_100 = [241, 245, 249]; // #f1f5f9
  const SLATE_50 = [248, 250, 252];  // #f8fafc
  const WHITE = [255, 255, 255];     // #ffffff
  const BLUE_600 = [37, 99, 235];    // #2563eb

  assert.ok(contrastRatio(SLATE_500, SLATE_100) >= 3.0, 'border-slate-500 on bg-slate-100 >= 3:1');
  assert.ok(contrastRatio(SLATE_500, SLATE_50) >= 3.0, 'border-slate-500 on bg-slate-50 >= 3:1');
  assert.ok(contrastRatio(SLATE_500, WHITE) >= 3.0, 'border-slate-500 on bg-white >= 3:1');
  assert.ok(contrastRatio(BLUE_600, WHITE) >= 3.0, 'hover:border-blue-600 on bg-white >= 3:1');

  const src = fs.readFileSync(
    path.join(PROJECT_ROOT, 'src/components/BrandComparisonNav.tsx'),
    'utf-8'
  );

  assert.ok(!src.includes('border-slate-200/80'), 'BrandComparisonNav must not use low-contrast border-slate-200/80');
  assert.ok(!src.includes('hover:border-blue-400'), 'OtherBrandsCrossNav must not use low-contrast hover:border-blue-400');

  const backHomeTag = src.match(
    /<Link\s+href="\/"\s+prefetch=\{false\}\s+className="([^"]+)"\s+aria-label="전체 가이드 홈으로 돌아가기"/
  );
  assert.ok(backHomeTag && backHomeTag[1].includes('border-slate-500'), 'Back home button must use border-slate-500');

  const navSwitcherMatch = src.match(/aria-label="제조사별 결함 가이드 빠른 전환"\s+className="([^"]+)"/);
  assert.ok(navSwitcherMatch && navSwitcherMatch[1].includes('border-slate-500'), 'Brand switcher nav container must use border-slate-500');

  assert.ok(
    src.includes(": 'bg-white text-slate-700 hover:bg-slate-50 hover:text-blue-700 border border-slate-500 focus-visible:ring-blue-600'"),
    'Inactive brand tabs must use border-slate-500'
  );

  const crossNavLinkMatch = src.match(/aria-label=\{`\$\{brand\.label\}[\s\S]*?className="([^"]+)"/);
  assert.ok(crossNavLinkMatch, 'OtherBrandsCrossNav card Link must exist');
  assert.ok(crossNavLinkMatch[1].includes('border-slate-500'), 'OtherBrandsCrossNav card must use border-slate-500');
  assert.ok(crossNavLinkMatch[1].includes('hover:border-blue-600'), 'OtherBrandsCrossNav card must use hover:border-blue-600');
});

test('layout.tsx mobile drawer panel (#mobile-nav-panel) meets WCAG 2.1 SC 1.4.11 >= 3.0:1 border contrast', () => {
  const SLATE_500 = [100, 116, 139]; // #64748b
  const SLATE_900 = [15, 23, 42];    // #0f172a
  assert.ok(contrastRatio(SLATE_500, SLATE_900) >= 3.0, 'border-slate-500 on bg-slate-900 >= 3:1');

  const layoutSrc = fs.readFileSync(path.join(PROJECT_ROOT, 'src/app/layout.tsx'), 'utf-8');
  const panelMatch = layoutSrc.match(/<nav\s+id="mobile-nav-panel"[\s\S]*?className="([^"]+)"/);
  assert.ok(panelMatch, '#mobile-nav-panel must exist in layout.tsx');
  assert.ok(panelMatch[1].includes('border-slate-500'), '#mobile-nav-panel must use border-slate-500');
  assert.ok(!panelMatch[1].includes('border-slate-700'), '#mobile-nav-panel must not use low-contrast border-slate-700');
});

test('robots.ts and sitemap.ts align origin resolution with layout.tsx/page.tsx (do not diverge via VERCEL_URL)', async () => {
  const prevSiteUrl = process.env.NEXT_PUBLIC_SITE_URL;
  const prevVercelUrl = process.env.VERCEL_URL;

  try {
    delete process.env.NEXT_PUBLIC_SITE_URL;
    process.env.VERCEL_URL = 'ev-stealth-web-preview-123.vercel.app';

    const { default: robots } = await import(
      pathToFileURL(path.join(PROJECT_ROOT, 'src/app/robots.ts')).href
    );
    const { default: sitemap } = await import(
      pathToFileURL(path.join(PROJECT_ROOT, 'src/app/sitemap.ts')).href
    );

    const robotsOut = robots();
    assert.equal(robotsOut.sitemap, 'https://ev-stealth-web.vercel.app/sitemap.xml');
    assert.equal(robotsOut.host, 'ev-stealth-web.vercel.app');

    const sitemapOut = sitemap();
    assert.equal(sitemapOut.length, 11);
    assert.equal(sitemapOut[0].url, 'https://ev-stealth-web.vercel.app');

    // Valid NEXT_PUBLIC_SITE_URL overrides the default primary domain
    process.env.NEXT_PUBLIC_SITE_URL = '  https://custom-ev.example.com/subpath/  ';
    const robotsCustom = robots();
    assert.equal(robotsCustom.sitemap, 'https://custom-ev.example.com/sitemap.xml');
    assert.equal(robotsCustom.host, 'custom-ev.example.com');

    const sitemapCustom = sitemap();
    assert.equal(sitemapCustom[0].url, 'https://custom-ev.example.com');
  } finally {
    if (prevSiteUrl === undefined) delete process.env.NEXT_PUBLIC_SITE_URL;
    else process.env.NEXT_PUBLIC_SITE_URL = prevSiteUrl;

    if (prevVercelUrl === undefined) delete process.env.VERCEL_URL;
    else process.env.VERCEL_URL = prevVercelUrl;
  }
});
