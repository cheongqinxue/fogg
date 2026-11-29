import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ChatHistoryError, ChatStreamError, ExtensionCaptureError, getChatHistory, streamChat, uploadExtensionCapture } from '../../api/client.js';

test('extension chat sends bearer auth and incrementally parses FOGG SSE events', async () => {
  const originalFetch = globalThis.fetch;
  const frames = [
    'data: {"type":"assistant_delta","delta":"Hello "}\r\n\r\n',
    'data: {"type":"assistant_delta","delta":"traveller"}\r\n\r\n',
    'data: {"type":"assistant_done","layout_revision":1}\r\n\r\n',
  ];
  let request: Request | undefined;
  let connected = false;
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    request = new Request(input, init);
    let index = 0;
    const body = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (index >= frames.length) { controller.close(); return; }
        controller.enqueue(new TextEncoder().encode(frames[index++]));
      },
    });
    return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
  }) as typeof fetch;
  try {
    const events: string[] = [];
    await streamChat('http://127.0.0.1:18080', 'secret-token', 'Plan a trip', new AbortController().signal, (event) => {
      events.push(event.type);
    }, () => { connected = true; });
    assert.equal(connected, true);
    assert.deepEqual(events, ['assistant_delta', 'assistant_delta', 'assistant_done']);
    assert.equal(request?.url, 'http://127.0.0.1:18080/v1/extension/chat/stream');
    assert.equal(request?.headers.get('authorization'), 'Bearer secret-token');
    assert.deepEqual(await request?.json(), { message: 'Plan a trip', client_context: null });
    assert.equal(request?.credentials, 'omit');
  } finally { globalThis.fetch = originalFetch; }
});

test('extension chat history preserves serialized messages and uses cursor pagination', async () => {
  const originalFetch = globalThis.fetch;
  let request: Request | undefined;
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    request = new Request(input, init);
    return Response.json({
      messages: [
        {
          id: 'm1', role: 'user', text: 'Hello', timestamp: '2026-11-24T01:00:00Z',
          message: { type: 'human', data: { content: 'Hello', id: 'lc-1', additional_kwargs: {}, response_metadata: {} } },
        },
        {
          id: 'm2', role: 'assistant', text: 'Hi', timestamp: '2026-11-24T01:00:01Z',
          message: { type: 'ai', data: { content: 'Hi', id: 'lc-2', additional_kwargs: {}, tool_calls: [] } },
        },
      ],
      has_more: true,
      next_cursor: 'opaque-next-page',
    });
  }) as typeof fetch;
  try {
    const page = await getChatHistory('http://127.0.0.1:18080', 'secret-token', 'older-cursor', new AbortController().signal);
    assert.deepEqual(page.messages.map((item) => item.id), ['m1', 'm2']);
    assert.deepEqual(page.messages[0].message.data, { content: 'Hello', id: 'lc-1', additional_kwargs: {}, response_metadata: {} });
    assert.equal(page.has_more, true);
    assert.equal(page.next_cursor, 'opaque-next-page');
    assert.equal(request?.url, 'http://127.0.0.1:18080/v1/extension/chat/messages?cursor=older-cursor');
    assert.equal(request?.headers.get('authorization'), 'Bearer secret-token');
    assert.equal(request?.credentials, 'omit');
  } finally { globalThis.fetch = originalFetch; }
});

test('history 401 is reported as an authentication failure', async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async () => new Response(null, { status: 401 })) as typeof fetch;
  try {
    await assert.rejects(
      getChatHistory('http://127.0.0.1:18080', 'token', undefined, new AbortController().signal),
      (error: unknown) => error instanceof ChatHistoryError && error.reason === 'unauthorized',
    );
  } finally { globalThis.fetch = originalFetch; }
});

test('visible screenshot upload sends only raw PNG bytes with extension bearer auth', async () => {
  const originalFetch = globalThis.fetch;
  let request: Request | undefined;
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    request = new Request(input, init);
    return Response.json({ capture_id: 'capture-123' }, { status: 201 });
  }) as typeof fetch;
  const png = new Uint8Array([137, 80, 78, 71, 0, 1, 2, 3]);
  try {
    assert.equal(await uploadExtensionCapture('http://127.0.0.1:18080', 'secret-token', png), 'capture-123');
    assert.equal(request?.url, 'http://127.0.0.1:18080/v1/extension/captures');
    assert.equal(request?.method, 'POST');
    assert.equal(request?.headers.get('content-type'), 'image/png');
    assert.equal(request?.headers.get('authorization'), 'Bearer secret-token');
    assert.deepEqual(new Uint8Array(await request!.arrayBuffer()), png);
  } finally { globalThis.fetch = originalFetch; }
});

test('visible screenshot upload enforces the 10 MiB request limit', async () => {
  await assert.rejects(
    uploadExtensionCapture('http://127.0.0.1:18080', 'token', new Uint8Array(10 * 1024 * 1024 + 1)),
    (error: unknown) => error instanceof ExtensionCaptureError && error.reason === 'too_large',
  );
});

test('extension chat identifies unauthorized responses for reconnect guidance', async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async () => new Response(null, { status: 401 })) as typeof fetch;
  try {
    await assert.rejects(
      streamChat('http://127.0.0.1:18080', 'token', 'Hello', new AbortController().signal, () => undefined),
      (error: unknown) => error instanceof ChatStreamError && error.reason === 'unauthorized',
    );
  } finally { globalThis.fetch = originalFetch; }
});

test('malformed SSE event is rejected as a stream failure', async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async () => new Response('data: not-json\n\n', { status: 200 })) as typeof fetch;
  try {
    await assert.rejects(
      streamChat('http://127.0.0.1:18080', 'token', 'Hello', new AbortController().signal, () => undefined),
      (error: unknown) => error instanceof ChatStreamError && error.reason === 'stream',
    );
  } finally { globalThis.fetch = originalFetch; }
});

test('chat stream EOF without assistant_done is surfaced as incomplete', async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async () => new Response('data: {"type":"assistant_delta","delta":"partial"}\n\n', { status: 200 })) as typeof fetch;
  try {
    await assert.rejects(
      streamChat('http://127.0.0.1:18080', 'token', 'Hello', new AbortController().signal, () => undefined),
      (error: unknown) => error instanceof ChatStreamError && error.reason === 'stream',
    );
  } finally { globalThis.fetch = originalFetch; }
});
