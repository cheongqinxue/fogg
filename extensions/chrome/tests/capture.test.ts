import assert from 'node:assert/strict';
import { test } from 'node:test';
import { buildCapture } from '../../capture/build-capture.js';
import type { CaptureContext } from '../../capture/types.js';

const fixtures: Record<string, CaptureContext> = {
  page: { pageUrl: 'https://travel.test/article', pageTitle: 'Trip', metadata: {}, pageContextHtml: '<article><h1>Trip</h1></article>' },
  link: { pageUrl: 'https://travel.test/article', pageTitle: 'Trip', linkUrl: 'https://place.test/', metadata: {}, pageContextHtml: '<article><h1>Trip</h1><a href="https://place.test/">Place</a></article>' },
  image: { pageUrl: 'https://travel.test/photo', pageTitle: 'Photo', mediaUrl: 'https://cdn.test/photo.jpg', metadata: { alt: 'Mountain' }, pageContextHtml: '<figure><img alt="Mountain"><figcaption>Valley</figcaption></figure>' },
  video: { pageUrl: 'https://travel.test/video', pageTitle: 'Video', mediaUrl: 'https://cdn.test/video.mp4', metadata: { title: 'Train ride' }, pageContextHtml: '<figure><video></video><figcaption>Train ride</figcaption></figure>' },
  place: { pageUrl: 'https://maps.google.com/maps/place/Valley', pageTitle: 'Valley', metadata: {}, pageContextHtml: '<main><h1>Valley</h1><p>Scenic destination</p></main>' },
  embed: { pageUrl: 'https://www.youtube-nocookie.com/embed/abc123', pageTitle: 'Embedded video', metadata: {}, pageContextHtml: '<article><iframe src="https://www.youtube-nocookie.com/embed/abc123"></iframe><p>Video in article</p></article>' },
};

test('builds live-context captures for every menu kind', () => {
  const page = buildCapture('page', fixtures.page, 'page-id');
  assert.equal(page.page_context_html, fixtures.page.pageContextHtml);
  assert.equal(page.page_url, fixtures.page.pageUrl);

  const link = buildCapture('link', fixtures.link, 'link-id', undefined, 'https://place.test/');
  assert.equal(link.source_url, 'https://place.test/');
  assert.equal(link.page_url, fixtures.link.pageUrl);
  assert.equal(link.page_context_html, fixtures.link.pageContextHtml);

  const image = buildCapture('image', fixtures.image, 'image-id', 'https://cdn.test/photo.jpg');
  assert.equal(image.media_url, 'https://cdn.test/photo.jpg');
  assert.equal(image.page_url, fixtures.image.pageUrl);
  assert.equal(image.page_context_html, fixtures.image.pageContextHtml);

  const video = buildCapture('video', fixtures.video, 'video-id', 'https://cdn.test/video.mp4');
  assert.equal(video.media_url, 'https://cdn.test/video.mp4');
  assert.equal(video.page_url, fixtures.video.pageUrl);
  assert.equal(video.page_context_html, fixtures.video.pageContextHtml);

  const place = buildCapture('place', fixtures.place, 'place-id');
  assert.equal(place.source_url, fixtures.place.pageUrl);
  assert.equal(place.page_url, fixtures.place.pageUrl);
  assert.equal(place.page_context_html, fixtures.place.pageContextHtml);

  const embed = buildCapture('youtube', fixtures.embed, 'embed-id');
  assert.equal(embed.media_url, 'https://www.youtube.com/watch?v=abc123');
  assert.equal(embed.page_url, fixtures.embed.pageUrl);
  assert.equal(embed.page_context_html, fixtures.embed.pageContextHtml);
});
