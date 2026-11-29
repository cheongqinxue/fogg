import type { IssuedSession, SessionApi } from '../auth/session.js';
import type { IdeaCapture } from '../capture/types.js';

const apiError = 'Could not connect to FOGG. Try again.';

function readSession(data: unknown): IssuedSession {
  if (typeof data !== 'object' || data === null) throw new Error(apiError);
  const { account_id, access_token, refresh_token, expires_at } = data as Record<string, unknown>;
  const expiresAt = typeof expires_at === 'string' ? Date.parse(expires_at) : NaN;
  if (
    typeof account_id !== 'string' || !account_id ||
    typeof access_token !== 'string' || !access_token ||
    typeof refresh_token !== 'string' || !refresh_token ||
    !Number.isFinite(expiresAt) || expiresAt <= Date.now()
  ) {
    throw new Error(apiError);
  }
  return { accountId: account_id, accessToken: access_token, refreshToken: refresh_token, expiresAt };
}

export function createSessionApi(apiOrigin: string, clientId: string): SessionApi {
  async function post(path: string, body: Record<string, string>): Promise<Response> {
    try {
      return await fetch(new URL(path, apiOrigin), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_id: clientId, ...body }),
        cache: 'no-store',
        credentials: 'omit',
        redirect: 'error',
        signal: AbortSignal.timeout(15_000),
      });
    } catch {
      throw new Error(apiError);
    }
  }

  async function token(body: Record<string, string>): Promise<IssuedSession | undefined> {
    const response = await post('/v1/auth/extension/token', body);
    if (response.status !== 200 && response.status !== 400) throw new Error(apiError);

    let data: unknown;
    try {
      data = await response.json();
    } catch {
      throw new Error(apiError);
    }
    if (response.status === 400) {
      if (typeof data === 'object' && data !== null &&
          'error' in data && data.error === 'invalid_grant') {
        return undefined;
      }
      throw new Error(apiError);
    }
    return readSession(data);
  }

  return {
    async exchange({ code, codeVerifier, redirectUri }) {
      const session = await token({
        grant_type: 'authorization_code',
        code,
        code_verifier: codeVerifier,
        redirect_uri: redirectUri,
      });
      if (!session) throw new Error('FOGG sign-in expired. Try signing in again.');
      return session;
    },
    refresh: (refreshToken) => token({ grant_type: 'refresh_token', refresh_token: refreshToken }),
    async logout(refreshToken) {
      const response = await post('/v1/auth/extension/logout', { refresh_token: refreshToken });
      if (response.status !== 204) throw new Error(apiError);
    },
  };
}

export async function submitIdea(apiOrigin: string, accessToken: string, capture: IdeaCapture): Promise<void> {
  let response: Response;
  try {
    response = await fetch(new URL('/v1/ideas', apiOrigin), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${accessToken}` },
      body: JSON.stringify(capture),
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
      signal: AbortSignal.timeout(15_000),
    });
  } catch {
    throw new Error('Could not save this idea. Check your connection and try again.');
  }
  if (response.status !== 200 && response.status !== 201) {
    throw new Error(response.status === 401
      ? 'Your FOGG session expired. Sign in again.'
      : 'Could not save this idea. Try again.');
  }
}

export type ChatEvent = Record<string, unknown> & { type: string };
export type ChatStreamFailure = 'unauthorized' | 'network' | 'stream';
export class ChatStreamError extends Error {
  constructor(readonly reason: ChatStreamFailure) { super(reason); }
}

export interface ChatHistoryMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  timestamp: string;
}
export interface ChatHistoryPage {
  messages: ChatHistoryMessage[];
  has_more: boolean;
  next_cursor: string | null;
}
export type ChatHistoryFailure = 'unauthorized' | 'network' | 'history';
export class ChatHistoryError extends Error {
  constructor(readonly reason: ChatHistoryFailure) { super(reason); }
}

export type ExtensionCaptureFailure = 'unauthorized' | 'network' | 'too_large' | 'upload';
export class ExtensionCaptureError extends Error {
  constructor(readonly reason: ExtensionCaptureFailure) { super(reason); }
}

/** Upload an explicitly captured visible-tab PNG; the token stays in the worker. */
export async function uploadExtensionCapture(
  apiOrigin: string,
  accessToken: string,
  png: Uint8Array,
  signal?: AbortSignal,
): Promise<string> {
  if (png.byteLength > 10 * 1024 * 1024) throw new ExtensionCaptureError('too_large');
  let response: Response;
  const body = new Blob([png.slice().buffer as ArrayBuffer], { type: 'image/png' });
  const controller = new AbortController();
  const abortRequest = () => controller.abort();
  if (signal?.aborted) controller.abort();
  signal?.addEventListener('abort', abortRequest, { once: true });
  const timeout = setTimeout(() => controller.abort(), 30_000);
  try {
    response = await fetch(new URL('/v1/extension/captures', apiOrigin), {
      method: 'POST',
      headers: { 'Content-Type': 'image/png', Authorization: `Bearer ${accessToken}`, Accept: 'application/json' },
      body,
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
      signal: controller.signal,
    });
  } catch {
    throw new ExtensionCaptureError('network');
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener('abort', abortRequest);
  }
  if (response.status === 401) throw new ExtensionCaptureError('unauthorized');
  if (response.status === 413) throw new ExtensionCaptureError('too_large');
  if (response.status !== 201) throw new ExtensionCaptureError('upload');
  let result: unknown;
  try { result = await response.json(); } catch { throw new ExtensionCaptureError('upload'); }
  if (typeof result !== 'object' || result === null || !('capture_id' in result) ||
      typeof result.capture_id !== 'string' || !result.capture_id.trim() || result.capture_id.length > 200) {
    throw new ExtensionCaptureError('upload');
  }
  return result.capture_id;
}

/** Fetch one page of account-scoped conversation history through the worker. */
export async function getChatHistory(
  apiOrigin: string,
  accessToken: string,
  cursor: string | undefined,
  signal: AbortSignal,
): Promise<ChatHistoryPage> {
  const url = new URL('/v1/extension/chat/messages', apiOrigin);
  if (cursor) url.searchParams.set('cursor', cursor);
  const controller = new AbortController();
  const abortRequest = () => controller.abort();
  signal.addEventListener('abort', abortRequest, { once: true });
  const timer = setTimeout(() => controller.abort(), 20_000);
  let response: Response;
  try {
    response = await fetch(url, {
      method: 'GET',
      headers: { Accept: 'application/json', Authorization: `Bearer ${accessToken}` },
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
      signal: controller.signal,
    });
  } catch {
    signal.removeEventListener('abort', abortRequest);
    if (signal.aborted) throw new ChatHistoryError('network');
    throw new ChatHistoryError('network');
  } finally {
    clearTimeout(timer);
  }
  signal.removeEventListener('abort', abortRequest);
  if (response.status === 401) throw new ChatHistoryError('unauthorized');
  if (!response.ok) throw new ChatHistoryError('history');
  let value: unknown;
  try { value = await response.json(); } catch { throw new ChatHistoryError('history'); }
  if (typeof value !== 'object' || value === null || !('messages' in value) || !Array.isArray(value.messages) ||
      !('has_more' in value) || typeof value.has_more !== 'boolean' ||
      !('next_cursor' in value) || (typeof value.next_cursor !== 'string' && value.next_cursor !== null) ||
      (value.has_more && (typeof value.next_cursor !== 'string' || !value.next_cursor))) {
    throw new ChatHistoryError('history');
  }
  const messages: ChatHistoryMessage[] = [];
  for (const row of value.messages) {
    if (typeof row !== 'object' || row === null || !('id' in row) || typeof row.id !== 'string' || !row.id ||
        !('role' in row) || (row.role !== 'user' && row.role !== 'assistant') ||
        !('text' in row) || typeof row.text !== 'string' ||
        !('timestamp' in row) || typeof row.timestamp !== 'string') throw new ChatHistoryError('history');
    messages.push({ id: row.id, role: row.role, text: row.text, timestamp: row.timestamp });
  }
  return { messages, has_more: value.has_more, next_cursor: value.next_cursor };
}

/** Stream a chat turn without exposing the bearer token to page content. */
export async function streamChat(
  apiOrigin: string,
  accessToken: string,
  message: string,
  signal: AbortSignal,
  onEvent: (event: ChatEvent) => void,
  onConnected: () => void = () => undefined,
): Promise<void> {
  if (signal.aborted) return;
  const controller = new AbortController();
  const abortRequest = () => controller.abort();
  signal.addEventListener('abort', abortRequest, { once: true });
  let timedOut = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let response: Response;
  try {
    timer = setTimeout(() => { timedOut = true; controller.abort(); }, 45_000);
    response = await fetch(new URL('/v1/extension/chat/stream', apiOrigin), {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        Authorization: `Bearer ${accessToken}`,
      },
      body: JSON.stringify({ message, client_context: null }),
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
      signal: controller.signal,
    });
  } catch {
    signal.removeEventListener('abort', abortRequest);
    if (signal.aborted) return;
    throw new ChatStreamError(timedOut ? 'stream' : 'network');
  } finally {
    if (timer) clearTimeout(timer);
    timer = undefined;
  }
  if (response.status === 401) {
    signal.removeEventListener('abort', abortRequest);
    throw new ChatStreamError('unauthorized');
  }
  if (!response.ok || !response.body) {
    signal.removeEventListener('abort', abortRequest);
    throw new ChatStreamError('stream');
  }
  onConnected();

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let sawAssistantDone = false;
  const consume = (frame: string) => {
    const data = frame.split(/\r?\n/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).replace(/^ /, ''))
      .join('\n');
    if (!data || data === '[DONE]') return;
    let event: unknown;
    try { event = JSON.parse(data); } catch { throw new ChatStreamError('stream'); }
    if (typeof event !== 'object' || event === null ||
        !('type' in event) || typeof event.type !== 'string') throw new ChatStreamError('stream');
    if (event.type === 'assistant_done') sawAssistantDone = true;
    onEvent(event as ChatEvent);
  };
  try {
    while (!signal.aborted && !controller.signal.aborted) {
      timer = setTimeout(() => { timedOut = true; controller.abort(); }, 120_000);
      let read: ReadableStreamReadResult<Uint8Array>;
      try { read = await reader.read(); }
      finally {
        if (timer) clearTimeout(timer);
        timer = undefined;
      }
      const { value, done } = read;
      buffer += decoder.decode(value, { stream: !done });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? '';
      for (const frame of frames) consume(frame);
      if (done) {
        if (buffer.trim()) consume(buffer);
        if (!sawAssistantDone) throw new ChatStreamError('stream');
        return;
      }
    }
    if (timedOut) throw new ChatStreamError('stream');
  } catch (error) {
    if (signal.aborted) return;
    if (timedOut) throw new ChatStreamError('stream');
    if (error instanceof ChatStreamError) throw error;
    throw new ChatStreamError('network');
  } finally {
    if (timer) clearTimeout(timer);
    signal.removeEventListener('abort', abortRequest);
    if (signal.aborted || controller.signal.aborted) void reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
