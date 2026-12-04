import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const layoutPath = path.resolve('src/app/layout.tsx');
const layoutCode = fs.readFileSync(layoutPath, 'utf8');

// 1. Verify decorative mobile drawer badges ('LIVE' and '신규') are aria-hidden="true"
assert.match(
  layoutCode,
  /<span[^>]*aria-hidden="true"[^>]*>\s*LIVE\s*<\/span>/,
  'Mobile nav drawer LIVE badge must carry aria-hidden="true" to satisfy WCAG 2.1 SC 2.5.3'
);
assert.match(
  layoutCode,
  /<span[^>]*aria-hidden="true"[^>]*>\s*신규\s*<\/span>/,
  'Mobile nav drawer 신규 badge must carry aria-hidden="true" to satisfy WCAG 2.1 SC 2.5.3'
);

// 2. Verify WCAG 2.1 SC 2.5.3 (Label in Name) across all desktop and mobile nav <Link> elements
function extractLinks(sectionSource) {
  const linkRegex = /<Link\b([\s\S]*?)>([\s\S]*?)<\/Link>/g;
  const results = [];
  let match;
  while ((match = linkRegex.exec(sectionSource)) !== null) {
    const attrs = match[1];
    const inner = match[2];
    const ariaLabelMatch = attrs.match(/aria-label="([^"]+)"/);
    const hrefMatch = attrs.match(/href="([^"]+)"/);
    if (!ariaLabelMatch) continue;

    // Strip aria-hidden="true" spans and tags to obtain visible accessible label text
    const withoutHiddenSpans = inner.replace(
      /<span\b[^>]*aria-hidden="true"[^>]*>[\s\S]*?<\/span>/g,
      ' '
    );
    const visibleText = withoutHiddenSpans
      .replace(/<[^>]+>/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();

    results.push({
      href: hrefMatch ? hrefMatch[1] : '(unknown)',
      ariaLabel: ariaLabelMatch[1],
      visibleText,
    });
  }
  return results;
}

const desktopNavMatch = layoutCode.match(/<nav\b[^>]*data-testid="desktop-nav"[\s\S]*?<\/nav>/);
const mobileNavMatch = layoutCode.match(/<nav\b[^>]*id="mobile-nav-panel"[\s\S]*?<\/nav>/);

assert.ok(desktopNavMatch, 'layout.tsx must contain desktop-nav');
assert.ok(mobileNavMatch, 'layout.tsx must contain mobile-nav-panel');

for (const [navName, navSource] of [
  ['desktop-nav', desktopNavMatch[0]],
  ['mobile-nav-panel', mobileNavMatch[0]],
]) {
  const links = extractLinks(navSource);
  assert.ok(links.length >= 10, `${navName} must contain at least 10 labeled links`);
  for (const link of links) {
    assert.ok(
      link.visibleText.length > 0,
      `${navName} link (${link.href}) must have non-empty visible text`
    );
    assert.ok(
      link.ariaLabel.includes(link.visibleText),
      `WCAG 2.5.3 mismatch in ${navName} (${link.href}): aria-label "${link.ariaLabel}" does not contain visible text "${link.visibleText}"`
    );
  }
}

console.log('ALL test_swarm_20261205_ui_subsidy CHECKS PASSED!');
