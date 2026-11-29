import type { CaptureKind } from './types.js';

/** Safe, public fields returned by the Ideas API for an extension acknowledgment. */
export interface SavedIdeaPreview {
  idea_id: string;
  kind: CaptureKind;
  source_url: string;
  media_url: string | null;
  page_url: string | null;
  page_title: string | null;
  enrichment: { caption: string | null; location_name: string | null };
}

export function isSavedIdeaPreview(value: unknown): value is SavedIdeaPreview {
  if (typeof value !== 'object' || value === null) return false;
  const row = value as Record<string, unknown>;
  const kind = row.kind;
  if (typeof row.idea_id !== 'string' || !row.idea_id ||
      (kind !== 'page' && kind !== 'link' && kind !== 'image' && kind !== 'video' && kind !== 'place') ||
      typeof row.source_url !== 'string' || !isHttpUrl(row.source_url) ||
      !isOptionalHttpUrl(row.media_url) || !isOptionalHttpUrl(row.page_url) ||
      !isOptionalString(row.page_title)) return false;

  const enrichment = row.enrichment;
  if (typeof enrichment !== 'object' || enrichment === null) return false;
  const fields = enrichment as Record<string, unknown>;
  return isOptionalString(fields.caption) && isOptionalString(fields.location_name);
}

export function isHttpUrl(value: string): boolean {
  try {
    const url = new URL(value);
    return url.protocol === 'http:' || url.protocol === 'https:';
  } catch {
    return false;
  }
}

function isOptionalString(value: unknown): value is string | null {
  return value === null || typeof value === 'string';
}

function isOptionalHttpUrl(value: unknown): value is string | null {
  return value === null || (typeof value === 'string' && isHttpUrl(value));
}
