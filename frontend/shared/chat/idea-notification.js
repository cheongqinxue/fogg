/** @typedef {{kind?: unknown, status?: unknown, source_url?: unknown, page_url?: unknown, media_url?: unknown, page_title?: unknown}} IdeaNotificationData */

const bookmarkPlusIcon = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/><path d="M12 7v6M9 10h6"/></svg>`;
const pageIcon = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h8"/></svg>`;

/** @param {string} value */
function escapeHtml(value) {
  return value.replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character] ?? character);
}

/** @param {unknown} value @returns {URL | undefined} */
function safeHttpUrl(value) {
  if (typeof value !== "string") return undefined;
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:" ? url : undefined;
  } catch {
    return undefined;
  }
}

/**
 * Render a passive, ID-free preview for a persisted idea-capture notification.
 * All text and attributes are escaped; only HTTP(S) image URLs are accepted.
 */
/**
 * @param {unknown} data
 * @returns {string}
 */
export function renderIdeaCaptureNotification(data) {
  /** @type {IdeaNotificationData} */
  const row = data && typeof data === "object" ? data : {};
  const pageUrl = safeHttpUrl(row.page_url) ?? safeHttpUrl(row.source_url);
  const mediaUrl = safeHttpUrl(row.media_url);
  const title = typeof row.page_title === "string" && row.page_title.trim()
    ? row.page_title.trim()
    : pageUrl?.hostname ?? "Saved idea";
  const source = pageUrl?.hostname.replace(/^www\./i, "") ?? "Saved page";
  const preview = mediaUrl
    ? `<img class="ta-idea-notification-image" src="${escapeHtml(mediaUrl.href)}" alt="" loading="lazy" decoding="async">`
    : `<span class="ta-idea-notification-page" aria-hidden="true">${pageIcon}</span>`;
  const status = row.status === "quarantined" || row.status === "checking" || row.status === "pending_enrichment"
    ? "Saved · background checks pending"
    : row.status === "ready" ? "Saved and ready" : "Saved";

  return `<div class="ta-message notification ta-idea-notification" role="note" aria-label="Idea captured">
    <span class="ta-idea-notification-icon">${bookmarkPlusIcon}</span>
    <span class="ta-idea-notification-copy">
      <span class="ta-idea-notification-kicker">Idea captured</span>
      <strong class="ta-idea-notification-title">${escapeHtml(title)}</strong>
      <span class="ta-idea-notification-source">${escapeHtml(source)}</span>
      <span class="ta-idea-notification-status">${status}</span>
    </span>
    <span class="ta-idea-notification-preview">${preview}</span>
  </div>`;
}
