import type { CaptureContext } from './types.js';

export function extractPageContext(mediaUrl?: string, linkUrl?: string): CaptureContext {
  const tidy = (value: string | null | undefined, max = 2000) =>
    (value ?? '').replace(/\s+/g, ' ').trim().slice(0, max);
  const selected = mediaUrl
    ? [...document.images, ...document.querySelectorAll('video')].find((node) =>
        node instanceof HTMLImageElement ? node.currentSrc === mediaUrl || node.src === mediaUrl :
          node.currentSrc === mediaUrl || node.src === mediaUrl,
      )
    : undefined;
  const container = selected?.closest('figure, article, section, [role="main"]') ?? selected?.parentElement ?? document.body;
  const clone = container.cloneNode(true) as HTMLElement;
  clone.querySelectorAll('script,style,noscript,iframe,form,input,button,select,textarea,[hidden],[aria-hidden="true"],[style*="display:none"],[style*="visibility:hidden"]').forEach((node) => node.remove());
  for (const node of [...clone.querySelectorAll('article,section')]) {
    if (!node.contains(clone.querySelector('img,video'))) node.remove();
  }
  const html = clone.outerHTML.slice(0, 30_000);
  const metadata: Record<string, string> = {};
  const alt = selected instanceof HTMLImageElement ? tidy(selected.alt) : '';
  const title = selected instanceof HTMLElement ? tidy(selected.title) : '';
  const description = tidy(document.querySelector<HTMLMetaElement>('meta[name="description"]')?.content);
  const caption = tidy(selected?.closest('figure')?.querySelector('figcaption')?.textContent);
  if (alt) metadata.alt = alt;
  if (title) metadata.title = title;
  if (description) metadata.description = description;
  if (caption) metadata.caption = caption;
  if (linkUrl) metadata.link_url = linkUrl;
  return {
    pageUrl: location.href,
    pageTitle: tidy(document.title, 500),
    mediaUrl,
    linkUrl,
    metadata,
    pageContextHtml: html,
  };
}
