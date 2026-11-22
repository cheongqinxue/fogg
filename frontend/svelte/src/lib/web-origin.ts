export function redirectToCanonicalWebOrigin(): boolean {
  if (typeof window === "undefined" || !__FOGG_WEB_ORIGIN__) return false;
  const canonicalOrigin = new URL(__FOGG_WEB_ORIGIN__).origin;
  if (window.location.origin === canonicalOrigin) return false;
  window.location.replace(
    `${canonicalOrigin}${window.location.pathname}${window.location.search}${window.location.hash}`,
  );
  return true;
}
