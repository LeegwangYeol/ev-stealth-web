import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';

const require = createRequire(import.meta.url);
const ts = require('typescript');
const React = require('react');
const ReactDOMServer = require('react-dom/server');

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');

function loadTsxModule(relPath, extraRequires = {}) {
  const fullPath = path.join(PROJECT_ROOT, relPath);
  const source = fs.readFileSync(fullPath, 'utf-8');
  const jsCode = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.React,
      esModuleInterop: true,
    },
  }).outputText;

  const mod = { exports: {} };
  const customRequire = (specifier) => {
    if (specifier === 'react') return React;
    if (Object.prototype.hasOwnProperty.call(extraRequires, specifier)) {
      return extraRequires[specifier];
    }
    return require(specifier);
  };

  vm.runInNewContext(jsCode, {
    module: mod,
    exports: mod.exports,
    require: customRequire,
    console,
    process,
    URL,
    Intl,
  });
  return mod.exports;
}

test('ClientTimestamp.areTimestampPropsEqual handles mismatched option keys with undefined values', () => {
  const src = fs.readFileSync(
    path.join(PROJECT_ROOT, 'src/components/ClientTimestamp.tsx'),
    'utf-8'
  );
  const sf = ts.createSourceFile(
    'ClientTimestamp.tsx',
    src,
    ts.ScriptTarget.ESNext,
    true,
    ts.ScriptKind.TSX
  );
  let comparatorSource = '';
  for (const stmt of sf.statements) {
    if (ts.isFunctionDeclaration(stmt) && stmt.name?.text === 'areTimestampPropsEqual') {
      comparatorSource = src.slice(stmt.getStart(sf), stmt.getEnd());
      break;
    }
  }
  assert.ok(comparatorSource, 'areTimestampPropsEqual must exist');

  const jsCode = ts.transpileModule(`${comparatorSource}\nmodule.exports = { areTimestampPropsEqual };`, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;
  const mod = { exports: {} };
  vm.runInNewContext(jsCode, { module: mod, exports: mod.exports });
  const { areTimestampPropsEqual } = mod.exports;

  assert.equal(
    areTimestampPropsEqual(
      { isoString: '2026-12-01T00:00:00Z', options: { year: undefined } },
      { isoString: '2026-12-01T00:00:00Z', options: { month: 'numeric' } }
    ),
    false,
    'Disjoint option keys where prev key value is undefined must not compare equal'
  );

  assert.equal(
    areTimestampPropsEqual(
      { isoString: '2026-12-01T00:00:00Z', options: { year: 'numeric', month: 'numeric' } },
      { isoString: '2026-12-01T00:00:00Z', options: { month: 'numeric', year: 'numeric' } }
    ),
    true,
    'Equivalent option objects with different key order must compare equal'
  );
});

test('ClientTimestamp renders hydration-safe fallback SSR HTML without throwing on edge inputs', () => {
  const { ClientTimestamp } = loadTsxModule('src/components/ClientTimestamp.tsx');

  const validHtml = ReactDOMServer.renderToStaticMarkup(
    React.createElement(ClientTimestamp, { isoString: '2026-12-01T04:00:00Z' })
  );
  assert.ok(validHtml.includes('dateTime="2026-12-01T04:00:00.000Z"'));
  assert.ok(validHtml.includes('2026-12-01 04:00:00 (UTC)'));

  const nullHtml = ReactDOMServer.renderToStaticMarkup(
    React.createElement(ClientTimestamp, { isoString: null, fallback: '대기 중' })
  );
  assert.ok(nullHtml.includes('대기 중'));
  assert.ok(!nullHtml.includes('dateTime='));

  const invalidHtml = ReactDOMServer.renderToStaticMarkup(
    React.createElement(ClientTimestamp, { isoString: 'not-a-date' })
  );
  assert.ok(invalidHtml.includes('not-a-date'));
  assert.ok(!invalidHtml.includes('dateTime='));
});

test('JsonLd rejects empty/primitive values, omits empty id, avoids client hooks in RSC, and escapes XSS payloads', async () => {
  const jsonLdSource = fs.readFileSync(path.join(PROJECT_ROOT, 'src/components/JsonLd.tsx'), 'utf-8');
  assert.ok(!jsonLdSource.includes('useMemo'), 'JsonLd Server Component must not call useMemo');

  const sanitizeMod = await import(
    pathToFileURL(path.join(PROJECT_ROOT, 'src/lib/sanitizeUrl.ts')).href
  );
  const { JsonLd } = loadTsxModule('src/components/JsonLd.tsx', {
    '@/lib/sanitizeUrl': sanitizeMod,
  });

  for (const invalidData of [null, undefined, {}, [], 'string', 123, true, Number.NaN]) {
    const html = ReactDOMServer.renderToStaticMarkup(
      React.createElement(JsonLd, { data: invalidData })
    );
    assert.equal(html, '', `Expected empty render for non-JSON-LD data: ${String(invalidData)}`);
  }

  const xssHtml = ReactDOMServer.renderToStaticMarkup(
    React.createElement(JsonLd, {
      id: '',
      data: {
        '@context': 'https://schema.org',
        name: '</script><script>alert(1)</script><!-- & \u2028\u2029',
      },
    })
  );
  assert.ok(xssHtml.includes('type="application/ld+json"'));
  assert.ok(!xssHtml.includes('id=""'), 'Empty id attribute should be omitted');
  assert.ok(!xssHtml.includes('</script><script>'));
  assert.ok(xssHtml.includes('\\u003c/script\\u003e'));
  assert.ok(xssHtml.includes('\\u0026'));
});

test('robots.ts and sitemap.ts sanitize unsafe NEXT_PUBLIC_SITE_URL and VERCEL_URL env values', async () => {
  const prevSiteUrl = process.env.NEXT_PUBLIC_SITE_URL;
  const prevVercelUrl = process.env.VERCEL_URL;

  try {
    process.env.NEXT_PUBLIC_SITE_URL = 'javascript:alert(1)';
    process.env.VERCEL_URL = 'https://user:pass@evil.example';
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
  } finally {
    if (prevSiteUrl === undefined) delete process.env.NEXT_PUBLIC_SITE_URL;
    else process.env.NEXT_PUBLIC_SITE_URL = prevSiteUrl;

    if (prevVercelUrl === undefined) delete process.env.VERCEL_URL;
    else process.env.VERCEL_URL = prevVercelUrl;
  }
});

test('next.config.mjs header matchers compile cleanly and manifest.ts outputs valid PWA manifest', async () => {
  const { default: nextConfig } = await import(
    pathToFileURL(path.join(PROJECT_ROOT, 'next.config.mjs')).href
  );
  const { pathToRegexp } = await import(
    pathToFileURL(
      path.join(PROJECT_ROOT, 'node_modules/next/dist/compiled/path-to-regexp/index.js')
    ).href
  );

  const rules = await nextConfig.headers();
  for (const rule of rules) {
    const re = pathToRegexp(rule.source);
    assert.ok(re instanceof RegExp, `Header source must compile: ${rule.source}`);
  }

  const { default: manifest } = await import(
    pathToFileURL(path.join(PROJECT_ROOT, 'src/app/manifest.ts')).href
  );
  const m = manifest();
  assert.equal(m.start_url, '/');
  assert.equal(m.display, 'standalone');
  assert.ok(Array.isArray(m.icons) && m.icons.length > 0);
});
