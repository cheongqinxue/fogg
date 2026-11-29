/** @typedef {import('./types').ChatMessage} ChatMessage */

/**
 * Merge newly archived rows by stable server ID, replacing only local messages
 * whose successful turns are known to have been committed.
 * @param {ChatMessage[]} existing
 * @param {ChatMessage[]} fresh
 * @param {ReadonlySet<string>} committedLocalIds
 * @returns {ChatMessage[]}
 */
export function mergePolledHistory(existing, fresh, committedLocalIds) {
  const archived = existing.filter((message) => message.source !== "current");
  const current = existing.filter(
    (message) => message.source === "current" && !committedLocalIds.has(message.id),
  );
  const knownIds = new Set(archived.map((message) => message.id));
  const appended = fresh.filter((message) => {
    if (knownIds.has(message.id)) return false;
    knownIds.add(message.id);
    return true;
  });
  if (
    appended.length === 0 &&
    current.length === existing.filter((message) => message.source === "current").length
  ) return existing;
  return [...archived, ...appended, ...current];
}
