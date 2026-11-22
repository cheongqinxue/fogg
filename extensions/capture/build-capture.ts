import type { CaptureContext, CaptureKind, IdeaCapture } from './types.js';

export function buildCapture(
  id: string,
  context: CaptureContext,
  captureId: string,
  frameMediaUrl?: string,
  frameLinkUrl?: string,
): IdeaCapture {
  const kind: CaptureKind = id === 'youtube' || id === 'video' ? 'video' :
    id === 'place' ? 'place' : id === 'link' || id === 'image' ? id : 'page';
  const isMedia = kind === 'image' || kind === 'video';
  const mediaUrl = kind === 'video' && id === 'youtube'
    ? youtubeMediaUrl(context.pageUrl)
    : isMedia ? frameMediaUrl ?? context.mediaUrl : undefined;
  const linkUrl = frameLinkUrl ?? context.linkUrl;
  return {
    capture_id: captureId,
    kind,
    source_url: mediaUrl ?? linkUrl ?? context.pageUrl,
    page_url: context.pageUrl,
    ...(isMedia ? { media_url: mediaUrl } : {}),
    page_title: context.pageTitle,
    metadata: context.metadata,
    page_context_html: context.pageContextHtml,
  };
}

function youtubeMediaUrl(pageUrl: string): string {
  const url = new URL(pageUrl);
  const segments = url.pathname.split('/');
  const videoId = url.pathname.startsWith('/embed/') || url.pathname.startsWith('/shorts/') || url.pathname.startsWith('/live/')
    ? segments[2]
    : url.searchParams.get('v');
  return videoId ? `https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}` : pageUrl;
}
