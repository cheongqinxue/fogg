import assert from 'node:assert/strict';
import { test } from 'node:test';
import { registerContextMenus, setContextMenusEnabled } from '../src/platform/context-menus.js';

test('registers native capture preview options without handlers', (t) => {
  const registered = new Map<string, chrome.contextMenus.CreateProperties>();
  const updates: Array<{ id: string; enabled: boolean }> = [];
  const browser = {
    runtime: {},
    contextMenus: {
      removeAll(done: () => void) {
        registered.clear();
        done();
      },
      create(properties: chrome.contextMenus.CreateProperties, done: () => void) {
        assert.ok(properties.id);
        assert.ok(!registered.has(properties.id));
        assert.equal(properties.onclick, undefined);
        assert.equal(properties.parentId, undefined);
        registered.set(properties.id, properties);
        done();
      },
      update(id: string, properties: { enabled?: boolean }, done: () => void) {
        updates.push({ id, enabled: properties.enabled ?? false });
        done();
      },
    },
  };
  Object.defineProperty(globalThis, 'chrome', { value: browser, configurable: true });
  t.after(() => Reflect.deleteProperty(globalThis, 'chrome'));

  registerContextMenus();
  assert.ok([...registered.values()].every((menu) => menu.enabled === false));
  setContextMenusEnabled(true);
  assert.equal(updates.length, 6);
  assert.ok(updates.every((menu) => menu.enabled));
  registerContextMenus();

  assert.equal(registered.size, 6);
  assert.equal(registered.get('fogg-page')?.title, 'Save current page');
  assert.deepEqual(registered.get('fogg-page')?.documentUrlPatterns, ['*://*/*']);

  for (const context of ['image', 'link', 'video']) {
    assert.deepEqual(registered.get(`fogg-${context}`)?.contexts, [context]);
  }
  assert.ok(registered.get('fogg-youtube')?.documentUrlPatterns?.includes('*://*.youtube.com/watch?v=*'));
  assert.ok(registered.get('fogg-place')?.documentUrlPatterns?.includes('*://*.google.com/maps/place/*'));
});
