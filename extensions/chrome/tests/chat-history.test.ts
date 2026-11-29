import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  chatNotificationIdeaId,
  isChatHistoryPage,
  isChatNotificationMessage,
  isRenderableChatMessage,
  type ChatHistoryMessage,
} from '../../api/client.js';

function message(
  role: ChatHistoryMessage['role'],
  type: string,
  content: string,
  data: Record<string, unknown> = {},
): ChatHistoryMessage {
  return {
    id: `${role}-${type}`,
    role,
    text: content,
    timestamp: '2026-11-29T12:00:00Z',
    message: { type, data: { content, ...data } },
  };
}

test('history page validates and preserves full LangChain payloads and all supported roles', () => {
  const notification = message('user', 'human', 'Saved idea event', {
    id: 'langchain-id',
    additional_kwargs: { lc_source: 'idea_acknowledgement', lc_data: { idea_id: 'idea-123' } },
    response_metadata: { source: 'extension' },
  });
  const toolRequest = message('assistant', 'ai', '', {
    id: 'assistant-id',
    additional_kwargs: {},
    tool_calls: [{ name: 'search', args: { q: 'travel' } }],
  });
  const page = {
    messages: [
      message('user', 'human', 'Find me a quiet beach'),
      message('assistant', 'ai', 'I can help with that.'),
      notification,
      toolRequest,
      message('system', 'system', 'Internal instructions'),
      message('tool', 'tool', 'Internal tool result'),
      message('function', 'function', 'Internal function result'),
      message('chat', 'chat', 'Internal chat row'),
    ],
    has_more: true,
    next_cursor: 'opaque-cursor',
  };

  assert.equal(isChatHistoryPage(page), true);
  assert.deepEqual(page.messages[2].message, notification.message);
  assert.deepEqual(page.messages[3].message.data.tool_calls, toolRequest.message.data.tool_calls);
  assert.deepEqual(page.messages.map((item) => item.role), [
    'user', 'assistant', 'user', 'assistant', 'system', 'tool', 'function', 'chat',
  ]);
});

test('renders ordinary chat and neutral notifications, but hides tool and internal rows', () => {
  const ordinaryUser = message('user', 'human', 'A place I like');
  const ordinaryAssistant = message('assistant', 'ai', 'Tell me what caught your eye.');
  const notification = message('user', 'human', 'Saved an idea', {
    additional_kwargs: { lc_source: 'idea_acknowledgement', lc_data: { idea_id: 'idea-123' } },
  });
  const sourceOnlyNotification = message('user', 'human', 'Internal notification metadata', {
    additional_kwargs: { lc_source: 'agent_notification' },
  });
  const toolRequest = message('assistant', 'ai', 'Searching…', {
    tool_calls: [{ name: 'web_search', args: {} }],
  });

  assert.equal(isRenderableChatMessage(ordinaryUser), true);
  assert.equal(isRenderableChatMessage(ordinaryAssistant), true);
  assert.equal(isChatNotificationMessage(notification), true);
  assert.equal(chatNotificationIdeaId(notification), 'idea-123');
  assert.equal(isRenderableChatMessage(notification), true);
  assert.equal(isChatNotificationMessage(sourceOnlyNotification), true);
  assert.equal(chatNotificationIdeaId(sourceOnlyNotification), undefined);
  assert.equal(isRenderableChatMessage(sourceOnlyNotification), true);
  assert.equal(isRenderableChatMessage(toolRequest), false);
  for (const role of ['system', 'tool', 'function', 'chat'] as const) {
    assert.equal(isRenderableChatMessage(message(role, role, 'internal')), false);
  }
  assert.equal(isRenderableChatMessage(message('assistant', 'ai', '  ')), false);
});

test('history validation requires a serialized message payload and valid expanded role', () => {
  const valid = message('user', 'human', 'Hello');
  assert.equal(isChatHistoryPage({ messages: [valid], has_more: false, next_cursor: null }), true);
  assert.equal(isChatHistoryPage({
    messages: [{ id: '1', role: 'user', text: 'Hello', timestamp: 'now' }],
    has_more: false,
    next_cursor: null,
  }), false);
  assert.equal(isChatHistoryPage({
    messages: [{ ...valid, role: 'developer', message: { type: 'human', data: { content: 'x' } } }],
    has_more: false,
    next_cursor: null,
  }), false);
  assert.equal(isChatHistoryPage({
    messages: [{ ...valid, message: { type: 'human', data: {} } }],
    has_more: false,
    next_cursor: null,
  }), false);
});
