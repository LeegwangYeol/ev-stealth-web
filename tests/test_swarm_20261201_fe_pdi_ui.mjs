/**
 * tests/test_swarm_20261201_fe_pdi_ui.mjs
 * Targeted verification for PdiChecklistClient.tsx fixes:
 * 1. Legacy key migration avoids persisting all-unchecked defaults and falls through corrupted legacy keys.
 * 2. saveChecklistToStorage removes stale sessionStorage fallback when localStorage write succeeds.
 * 3. Keyboard handlers (PdiItemRow, handleTabKeyDown) respect OS/IME modifier keys (ctrlKey/metaKey/altKey).
 * 4. Accordion and row focus rings use ring-inset to avoid clipping by overflow-hidden fieldset.
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const webRoot = path.resolve(__dirname, '..');
const pdiClientPath = path.join(webRoot, 'src/app/pdi-checklist/PdiChecklistClient.tsx');
const sanitizeUrlPath = path.join(webRoot, 'src/lib/sanitizeUrl.ts');

const pdiSource = fs.readFileSync(pdiClientPath, 'utf-8');
const sanitizeSource = fs.readFileSync(sanitizeUrlPath, 'utf-8');

const require = createRequire(import.meta.url);
const ts = require('typescript');

function createStorageMock() {
  const store = new Map();
  return {
    getItem(k) {
      return store.has(k) ? store.get(k) : null;
    },
    setItem(k, v) {
      store.set(k, String(v));
    },
    removeItem(k) {
      store.delete(k);
    },
    clear() {
      store.clear();
    },
    _store: store,
  };
}

// Transpile sanitizeUrl.ts and PdiChecklistClient.tsx to run exported storage helpers in VM
const sanitizeJs = ts.transpileModule(sanitizeSource, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText;

const pdiJs = ts.transpileModule(pdiSource, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2020,
    jsx: ts.JsxEmit.React,
  },
}).outputText;

function loadModule(code, extraModules = {}) {
  const mod = { exports: {} };
  const fn = new Function('require', 'module', 'exports', 'window', 'document', code);
  const localRequire = (id) => {
    if (id in extraModules) return extraModules[id];
    if (id === 'react') {
      return {
        default: { memo: (c) => c, useRef: () => ({ current: null }) },
        useState: (v) => [v, () => {}],
        useEffect: () => {},
        useMemo: (f) => f(),
        useCallback: (f) => f,
        memo: (c) => c,
      };
    }
    if (id === 'next/link') return () => null;
    throw new Error(`Unexpected require: ${id}`);
  };
  fn(localRequire, mod, mod.exports, globalThis.window, globalThis.document);
  return mod.exports;
}

const localStorageMock = createStorageMock();
const sessionStorageMock = createStorageMock();
globalThis.window = { localStorage: localStorageMock, sessionStorage: sessionStorageMock };
globalThis.document = { getElementById: () => null };

const sanitizeMod = loadModule(sanitizeJs);
const pdiMod = loadModule(pdiJs, { '@/lib/sanitizeUrl': sanitizeMod });

const {
  INITIAL_PDI_ITEMS,
  STORAGE_KEY,
  LEGACY_STORAGE_KEYS,
  loadChecklistFromStorage,
  saveChecklistToStorage,
} = pdiMod;

// Test 1: Corrupted first legacy key does not write defaultItems to STORAGE_KEY and falls through to valid second legacy key
localStorageMock.clear();
sessionStorageMock.clear();
localStorageMock.setItem(LEGACY_STORAGE_KEYS[0], '{broken json');
localStorageMock.setItem(LEGACY_STORAGE_KEYS[1], JSON.stringify(['3', '8']));

const loadedFromLegacy = loadChecklistFromStorage(INITIAL_PDI_ITEMS);
assert.equal(loadedFromLegacy.find((i) => i.id === '3')?.checked, true, 'Second legacy key item 3 migrated');
assert.equal(loadedFromLegacy.find((i) => i.id === '8')?.checked, true, 'Second legacy key item 8 migrated');
assert.equal(localStorageMock.getItem(LEGACY_STORAGE_KEYS[0]), null, 'Corrupted first legacy key removed');
assert.equal(localStorageMock.getItem(LEGACY_STORAGE_KEYS[1]), null, 'Migrated second legacy key removed');
assert.ok(localStorageMock.getItem(STORAGE_KEY), 'Primary storage populated from valid legacy key');

// Test 2: Unchecked-only legacy key does not bloat STORAGE_KEY
localStorageMock.clear();
sessionStorageMock.clear();
localStorageMock.setItem(LEGACY_STORAGE_KEYS[0], JSON.stringify([]));
const loadedUncheckedLegacy = loadChecklistFromStorage(INITIAL_PDI_ITEMS);
assert.equal(loadedUncheckedLegacy.every((i) => !i.checked), true, 'Empty legacy array loads unchecked defaults');
assert.equal(localStorageMock.getItem(STORAGE_KEY), null, 'Does not write 6KB of unchecked defaults to STORAGE_KEY');
assert.equal(localStorageMock.getItem(LEGACY_STORAGE_KEYS[0]), null, 'Cleans up empty legacy key');

// Test 3: saveChecklistToStorage removes stale sessionStorage when localStorage succeeds
localStorageMock.clear();
sessionStorageMock.clear();
sessionStorageMock.setItem(STORAGE_KEY, JSON.stringify(['1']));
const updatedItems = INITIAL_PDI_ITEMS.map((item) =>
  item.id === '2' ? { ...item, checked: true } : item
);
const saved = saveChecklistToStorage(updatedItems);
assert.equal(saved, true, 'saveChecklistToStorage returns true on localStorage write');
assert.equal(sessionStorageMock.getItem(STORAGE_KEY), null, 'Stale sessionStorage cleared once localStorage write succeeds');

// Test 4: Static source checks for modifier-key guards and unclipped inset focus rings
assert.ok(
  pdiSource.includes('if (e.ctrlKey || e.metaKey || e.altKey) return;'),
  'Keyboard handlers ignore OS/IME modifier key combinations'
);
assert.ok(
  pdiSource.includes('focus-within:ring-inset'),
  'PdiItemRow label uses focus-within:ring-inset inside overflow-hidden fieldset'
);
assert.ok(
  pdiSource.includes('focus-visible:ring-inset'),
  'Category accordion button uses focus-visible:ring-inset inside overflow-hidden fieldset'
);

console.log('PASS: tests/test_swarm_20261201_fe_pdi_ui.mjs (all assertions passed)');
