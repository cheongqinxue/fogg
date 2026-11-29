import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { ChatHistoryMessage, ChatHistoryPage } from '../../api/client.js';
import { canPollHistory, historyAppendDelta, historyPagesOverlap, historyPrependDelta } from '../../ui/orb/history-sync.js';

function message(id: string, text = id, role: ChatHistoryMessage['role'] = 'user'): ChatHistoryMessage {
  return {
    id,
    role,
    text,
    timestamp: '2026-11-29T12:00:00Z',
    message: { type: role === 'assistant' ? 'ai' : 'human', data: { content: text } },
  };
}

function page(items: ChatHistoryMessage[], cursor: string | null, hasMore: boolean): ChatHistoryPage {
  return { messages: items, next_cursor: cursor, has_more: hasMore };
}

test('poll catch-up stitches cursor pages through hidden rows and appends after the last stable ID', () => {
  const old = [message('old-user'), message('old-tool', 'hidden tool result', 'tool')];
  const middle = [message('new-user-1'), message('new-tool', 'hidden tool result', 'tool')];
  const newest = [message('new-user-2')];
  const pagesNewestFirst = [
    page(newest, 'cursor-middle', true),
    page(middle, 'cursor-old', true),
    page(old, null, false),
  ];
  const knownIds = new Set(old.map((item) => item.id));

  assert.equal(historyPagesOverlap(pagesNewestFirst.slice(0, 1), knownIds), false);
  assert.equal(historyPagesOverlap(pagesNewestFirst, knownIds), true);
  assert.deepEqual(historyAppendDelta(pagesNewestFirst, knownIds).map((item) => item.id), [
    'new-user-1', 'new-tool', 'new-user-2',
  ]);
});

test('stable IDs keep repeated identical user text as distinct turns', () => {
  const firstTurn = message('turn-1', 'Same question');
  const secondTurn = message('turn-2', 'Same question');
  const delta = historyAppendDelta([page([firstTurn, secondTurn], null, false)], new Set([firstTurn.id]));
  assert.deepEqual(delta.map((item) => item.id), ['turn-2']);
});

test('older-page merge filters known IDs while retaining hidden rows in the cursor history', () => {
  const visible = message('visible');
  const hidden = message('hidden-tool', 'hidden', 'tool');
  const alreadySeen = message('seen');
  assert.deepEqual(
    historyPrependDelta(page([visible, hidden, alreadySeen], null, false), new Set([alreadySeen.id])).map((item) => item.id),
    ['visible', 'hidden-tool'],
  );
});

test('history polling is allowed only for visible, open, signed-in assistant sessions', () => {
  const allowed = { dialogueOpen: true, pageVisible: true, signedIn: true, assistantEnabled: true, tornDown: false };
  assert.equal(canPollHistory(allowed), true);
  assert.equal(canPollHistory({ ...allowed, pageVisible: false }), false);
  assert.equal(canPollHistory({ ...allowed, dialogueOpen: false }), false);
  assert.equal(canPollHistory({ ...allowed, signedIn: false }), false);
  assert.equal(canPollHistory({ ...allowed, assistantEnabled: false }), false);
  assert.equal(canPollHistory({ ...allowed, tornDown: true }), false);
});
