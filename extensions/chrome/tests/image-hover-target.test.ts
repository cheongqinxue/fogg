import assert from 'node:assert/strict';
import { test } from 'node:test';
import { JSDOM } from 'jsdom';
import { resolveImageHoverTarget } from '../../capture/image-hover-target.js';

test('linked image and anchor resolve to the same stable link target', () => {
  const dom = new JSDOM('<a href="/dest"><img src="/cover.jpg" alt=""><span>caption</span></a>', {
    url: 'https://travel.example/story',
  });
  const anchor = dom.window.document.querySelector('a')!;
  const image = dom.window.document.querySelector('img')!;
  const caption = dom.window.document.querySelector('span')!;

  const fromImage = resolveImageHoverTarget(image);
  const fromAnchor = resolveImageHoverTarget(anchor);
  const fromCaption = resolveImageHoverTarget(caption);

  assert.equal(fromImage?.image, image);
  assert.equal(fromImage?.focus, anchor);
  assert.equal(fromImage?.link, anchor);
  assert.equal(fromAnchor?.focus, fromImage?.focus);
  assert.equal(fromCaption?.focus, fromImage?.focus);
});

test('standalone image focuses itself and unrelated links do not become image targets', () => {
  const dom = new JSDOM('<img src="https://cdn.example/cover.jpg"><a href="/other">Visit</a>');
  const image = dom.window.document.querySelector('img')!;
  const anchor = dom.window.document.querySelector('a')!;

  assert.equal(resolveImageHoverTarget(image)?.focus, image);
  assert.equal(resolveImageHoverTarget(anchor), undefined);
  assert.equal(resolveImageHoverTarget(null), undefined);
});
