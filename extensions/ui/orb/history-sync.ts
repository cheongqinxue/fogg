import type { ChatHistoryMessage, ChatHistoryPage } from '../../api/client.js';

/** Pages are requested newest-first, but each page is ordered oldest-first. */
export function historyPagesOverlap(pages: readonly ChatHistoryPage[], knownIds: ReadonlySet<string>): boolean {
  return pages.some((page) => page.messages.some((message) => knownIds.has(message.id)));
}

/** Return unseen messages after the most recent known message, in timeline order. */
export function historyAppendDelta(
  newestFirstPages: readonly ChatHistoryPage[],
  knownIds: ReadonlySet<string>,
): ChatHistoryMessage[] {
  const chronological: ChatHistoryMessage[] = [];
  const included = new Set<string>();
  for (const page of [...newestFirstPages].reverse()) {
    for (const message of page.messages) {
      if (included.has(message.id)) continue;
      included.add(message.id);
      chronological.push(message);
    }
  }
  let lastKnownIndex = -1;
  for (let index = 0; index < chronological.length; index++) {
    if (knownIds.has(chronological[index]!.id)) lastKnownIndex = index;
  }
  return chronological.slice(lastKnownIndex + 1);
}

/** Filter old-page results against every history row, including hidden tool rows. */
export function historyPrependDelta(page: ChatHistoryPage, knownIds: ReadonlySet<string>): ChatHistoryMessage[] {
  return page.messages.filter((message) => !knownIds.has(message.id));
}

export function canPollHistory(state: {
  dialogueOpen: boolean;
  pageVisible: boolean;
  signedIn: boolean;
  assistantEnabled: boolean;
  tornDown: boolean;
}): boolean {
  return state.dialogueOpen && state.pageVisible && state.signedIn && state.assistantEnabled && !state.tornDown;
}
