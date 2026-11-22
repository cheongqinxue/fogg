import assert from 'node:assert/strict';
import { JSDOM } from 'jsdom';
import { test } from 'node:test';
import { extractFrameContext, readFrameContext } from '../src/platform/browser.js';

test('keeps a below-the-fold image, caption, and nearby text within the context bound', () => {
  const longArticle = Array.from({ length: 100 }, (_, i) => `<p>Earlier article text ${i} ${'detail '.repeat(50)}</p>`).join('');
  const dom = new JSDOM(`<!doctype html><title>Journey</title><meta name="description" content="Travel notes"><article><h1>Journey</h1>${longArticle}<p>Before the photograph</p><figure><img src="https://cdn.test/hidden.jpg" alt="Alpine lake"><figcaption>Blue lake beneath the peaks</figcaption></figure><p>After the photograph</p></article>`, { url: 'https://travel.test/story' });
  const previous = {
    document: globalThis.document,
    location: globalThis.location,
    HTMLImageElement: globalThis.HTMLImageElement,
    HTMLElement: globalThis.HTMLElement,
  };
  Object.assign(globalThis, {
    document: dom.window.document,
    location: dom.window.location,
    HTMLImageElement: dom.window.HTMLImageElement,
    HTMLElement: dom.window.HTMLElement,
  });
  try {
    const capture = extractFrameContext('https://cdn.test/hidden.jpg');
    assert.ok(capture.pageContextHtml.length <= 30_000);
    assert.match(capture.pageContextHtml, /Alpine lake/);
    assert.match(capture.pageContextHtml, /Blue lake beneath the peaks/);
    assert.match(capture.pageContextHtml, /Before the photograph/);
    assert.match(capture.pageContextHtml, /After the photograph/);
    assert.equal(capture.pageUrl, 'https://travel.test/story');
  } finally {
    Object.assign(globalThis, previous);
    dom.window.close();
  }
});

test('reports frame extraction failure instead of returning an empty capture', async (t) => {
  Object.defineProperty(globalThis, 'chrome', {
    configurable: true,
    value: { scripting: { executeScript: async () => { throw new Error('restricted frame'); } } },
  });
  t.after(() => Reflect.deleteProperty(globalThis, 'chrome'));
  await assert.rejects(readFrameContext(1, 2), /Could not read page context/);
});

test('passes serializable null arguments when the menu context has no media or link URL', async (t) => {
  let injection: { args?: unknown[] } | undefined;
  Object.defineProperty(globalThis, 'chrome', {
    configurable: true,
    value: { scripting: { executeScript: async (value: { args?: unknown[] }) => {
      injection = value;
      return [{ result: { pageUrl: 'https://travel.test/', pageTitle: 'Trip', metadata: {}, pageContextHtml: '<main>Trip</main>' } }];
    } } },
  });
  t.after(() => Reflect.deleteProperty(globalThis, 'chrome'));
  await readFrameContext(7, 0);
  assert.deepEqual(injection?.args, [null, null]);
});
