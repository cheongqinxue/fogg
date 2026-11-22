export type CaptureKind = 'page' | 'link' | 'image' | 'video' | 'place';

export interface IdeaCapture {
  capture_id: string;
  kind: CaptureKind;
  source_url: string;
  media_url?: string;
  page_url?: string;
  page_title?: string;
  metadata: Record<string, string>;
  page_context_html?: string;
}

export interface CaptureContext {
  pageUrl: string;
  pageTitle: string;
  mediaUrl?: string;
  linkUrl?: string;
  metadata: Record<string, string>;
  pageContextHtml: string;
}
