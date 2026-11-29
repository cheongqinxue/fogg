import { createSessionApi, getChatHistory, streamChat, submitIdea, uploadExtensionCapture, ChatHistoryError, ChatStreamError, ExtensionCaptureError } from '../../../api/client.js';
import type { IdeaCapture } from '../../../capture/types.js';
import { buildCapture } from '../../../capture/build-capture.js';
import { authorize, signInError } from '../../../auth/authorization.js';
import { isAuthAction, isPopupAction, type AuthAction } from '../../../auth/messages.js';
import { SessionManager } from '../../../auth/session.js';
import { authorizationBrowser, createCredentialStore, readFrameContext } from '../platform/browser.js';
import { onCaptureClick, registerContextMenus, setContextMenusEnabled } from '../platform/context-menus.js';
import { assistantEnabledKey, isFrontendOrigin, shouldShowOrb } from '../../../assistant/state.js';
import { messageForCommand } from '../../../ui/orb/dialogue.js';
import { isHttpUrl } from '../../../capture/saved-idea.js';

declare const WEB_ORIGIN: string;
declare const API_ORIGIN: string;
declare const CLIENT_ID: string;

const session = new SessionManager(
  createCredentialStore(JSON.stringify([WEB_ORIGIN, API_ORIGIN, CLIENT_ID])),
  createSessionApi(API_ORIGIN, CLIENT_ID),
  () => authorize(authorizationBrowser, WEB_ORIGIN, CLIENT_ID),
);

// The authorization page runs in a normal browser tab so its HttpOnly web
// session cookie is shared with the website. It returns the one-use callback
// through externally_connectable messaging instead of navigating to the
// chromiumapp.org URL inside Chrome's isolated identity webview.
chrome.runtime.onMessageExternal.addListener((message: unknown, sender, respond) => {
  const origin = (() => {
    try { return sender.url ? new URL(sender.url).origin : ''; }
    catch { return ''; }
  })();
  if (origin !== WEB_ORIGIN || !message || typeof message !== 'object') return;
  const row = message as Record<string, unknown>;
  if (row.type !== 'fogg.authorization_callback' ||
      typeof row.flow_id !== 'string' || !/^[A-Za-z0-9_-]{43}$/.test(row.flow_id) ||
      typeof row.callback_url !== 'string') return;
  try {
    const expected = new URL(authorizationBrowser.getRedirectUrl());
    const callback = new URL(row.callback_url);
    if (callback.origin !== expected.origin || callback.pathname !== expected.pathname ||
        callback.username || callback.password || callback.hash ||
        callback.searchParams.getAll('state').length !== 1 ||
        callback.searchParams.getAll('code').length !== 1) return;
  } catch { return; }

  const key = `fogg.auth.callback.${row.flow_id}`;
  void chrome.storage.session.set({ [key]: row.callback_url }).then(() => {
    respond({ accepted: true });
    if (typeof sender.tab?.id === 'number') void chrome.tabs.remove(sender.tab.id).catch(() => undefined);
  }).catch(() => respond({ accepted: false }));
  return true;
});

let menusEnabled: boolean | undefined;
let signedIn = false;
let accountId: string | undefined;
function updateMenus(enabled: boolean, force = false): void {
  if (!force && menusEnabled === enabled) return;
  menusEnabled = enabled;
  setContextMenusEnabled(enabled);
}

async function checkSession(): Promise<void> {
  try {
    const status = await session.status();
    signedIn = status.signedIn;
    accountId = status.signedIn ? status.accountId : undefined;
    updateMenus(status.signedIn);
    await syncOrbVisibility();
  } catch {
    signedIn = false;
    accountId = undefined;
    updateMenus(false);
    await syncOrbVisibility();
  }
}

async function syncOrbVisibility(): Promise<void> {
  const enabled = await getAssistantEnabled();
  const show = shouldShowOrb(enabled);
  const tabs = await chrome.tabs.query({ url: ['http://*/*', 'https://*/*'] });
  await Promise.all(tabs.flatMap((tab) => {
    if (typeof tab.id !== 'number') return [];
    const tabId = tab.id;
    if (!show || (tab.url && isFrontendOrigin(tab.url, WEB_ORIGIN))) {
      return [chrome.tabs.sendMessage(tabId, 'assistant:disable').catch(() => undefined)];
    }
    return [(async () => {
      await chrome.scripting.executeScript({ target: { tabId }, files: ['content/orb.js'] }).catch(() => undefined);
      await chrome.tabs.sendMessage(tabId, { type: 'assistant:auth-state', signedIn, ...(accountId ? { accountId } : {}) }).catch(() => undefined);
    })()];
  }));
}

async function getAssistantEnabled(): Promise<boolean> {
  const values = await chrome.storage.local.get(assistantEnabledKey);
  const preference = values[assistantEnabledKey];
  if (typeof preference === 'boolean') return preference;
  // Show the mascot by default, including before the first sign-in.
  await chrome.storage.local.set({ [assistantEnabledKey]: true });
  return true;
}

chrome.runtime.onInstalled.addListener(() => {
  registerContextMenus(false);
  menusEnabled = undefined;
  void checkSession();
});
chrome.runtime.onStartup.addListener(() => {
  registerContextMenus(false);
  menusEnabled = undefined;
  void checkSession();
});
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === 'complete' && tab.url?.startsWith('http')) void syncOrbVisibility();
});
chrome.commands.onCommand.addListener((command) => {
  const message = messageForCommand(command);
  if (message) void toggleDialogueOnActiveTab(message);
});

async function toggleDialogueOnActiveTab(message: string): Promise<void> {
  try {
    const token = await session.getAccessToken();
    const values = await chrome.storage.local.get(assistantEnabledKey);
    if (!token || values[assistantEnabledKey] !== true) return;
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (typeof tab?.id !== 'number' || !tab.url?.startsWith('http')) return;
    if (isFrontendOrigin(tab.url, WEB_ORIGIN)) return;
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['content/orb.js'] });
    await chrome.tabs.sendMessage(tab.id, message);
  } catch {
    // Browser-restricted pages do not accept extension UI injection.
  }
}
chrome.contextMenus.onClicked.addListener((info, tab) => {
  void handleCapture(info, tab);
});

chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== 'fogg-capture') return;
  if (!isPagePort(port)) { port.disconnect(); return; }
  let active: AbortController | undefined;
  port.onMessage.addListener((raw: unknown) => {
    if (!raw || typeof raw !== 'object' || !('type' in raw)) return;
    const message = raw as Record<string, unknown>;
    if (message.type !== 'capture' || active || typeof message.request_id !== 'string' ||
        !/^[A-Za-z0-9_-]{1,80}$/.test(message.request_id) || typeof message.page_url !== 'string') return;
    active = new AbortController();
    const controller = active;
    void handleVisibleCapture(port, message.request_id, message.page_url, controller.signal).finally(() => {
      if (active === controller) active = undefined;
    });
  });
  port.onDisconnect.addListener(() => active?.abort());
});

const chatControllers = new Map<chrome.runtime.Port, AbortController>();
chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== 'fogg-chat') return;
  if (!isPagePort(port)) { port.disconnect(); return; }
  let active: AbortController | undefined;
  port.onMessage.addListener((raw: unknown) => {
    if (!raw || typeof raw !== 'object' || !('type' in raw)) return;
    const message = raw as Record<string, unknown>;
    if (message.type === 'cancel') {
      active?.abort();
      return;
    }
    if (message.type === 'history') {
      if (typeof message.request_id !== 'string' || !/^[A-Za-z0-9_-]{1,80}$/.test(message.request_id) ||
          (message.cursor !== undefined && (typeof message.cursor !== 'string' || message.cursor.length > 4096)) || active) return;
      active = new AbortController();
      chatControllers.set(port, active);
      const controller = active;
      void startHistory(port, message.request_id, message.cursor as string | undefined, controller).finally(() => {
        if (active === controller) active = undefined;
        if (chatControllers.get(port) === controller) chatControllers.delete(port);
      });
      return;
    }
    if (message.type !== 'start' || typeof message.request_id !== 'string' ||
        !/^[A-Za-z0-9_-]{1,80}$/.test(message.request_id) ||
        typeof message.message !== 'string' || !message.message.trim() ||
        message.message.length > 20_000 || active) return;
    active = new AbortController();
    chatControllers.set(port, active);
    const controller = active;
    void startChat(port, message.request_id, message.message.trim(), controller).finally(() => {
      if (active === controller) active = undefined;
      if (chatControllers.get(port) === controller) chatControllers.delete(port);
    });
  });
  port.onDisconnect.addListener(() => {
    active?.abort();
    chatControllers.get(port)?.abort();
    chatControllers.delete(port);
  });
});

function isPagePort(port: chrome.runtime.Port): boolean {
  if (port.sender?.id !== chrome.runtime.id || typeof port.sender.tab?.id !== 'number' ||
      typeof port.sender.url !== 'string') return false;
  try {
    const url = new URL(port.sender.url);
    return url.protocol === 'http:' || url.protocol === 'https:';
  } catch { return false; }
}

async function handleVisibleCapture(port: chrome.runtime.Port, requestId: string, requestedPageUrl: string, signal: AbortSignal): Promise<void> {
  const keepAlive = setInterval(() => {
    try { port.postMessage({ request_id: requestId, type: 'capture_working' }); } catch { /* tab was closed */ }
  }, 10_000);
  try { await performVisibleCapture(port, requestId, requestedPageUrl, signal); }
  finally { clearInterval(keepAlive); }
}

async function performVisibleCapture(port: chrome.runtime.Port, requestId: string, requestedPageUrl: string, signal: AbortSignal): Promise<void> {
  const reply = (payload: Record<string, unknown>) => {
    try { port.postMessage({ request_id: requestId, ...payload }); } catch { /* tab was closed */ }
  };
  const sender = port.sender;
  const tabId = sender?.tab?.id;
  const windowId = sender?.tab?.windowId;
  const senderUrl = safeWebUrl(sender?.url);
  const pageUrl = safeWebUrl(requestedPageUrl);
  if (typeof tabId !== 'number' || typeof windowId !== 'number' || !senderUrl || !pageUrl || senderUrl.origin !== pageUrl.origin) {
    reply({ type: 'capture_error', code: 'not_web_page' });
    return;
  }

  const values = await chrome.storage.local.get(assistantEnabledKey).catch((): Record<string, unknown> => ({}));
  if (values[assistantEnabledKey] !== true) {
    reply({ type: 'capture_error', code: 'unauthorized' });
    return;
  }
  let token: string | undefined;
  try { token = await session.getAccessToken(); }
  catch {
    reply({ type: 'capture_error', code: 'network' });
    return;
  }
  if (!token) {
    reply({ type: 'capture_error', code: 'unauthorized' });
    return;
  }

  try {
    const before = await chrome.tabs.get(tabId);
    const [activeBefore] = await chrome.tabs.query({ active: true, windowId });
    if (before.windowId !== windowId || normalizedWebUrl(before.url) !== normalizedWebUrl(pageUrl.href) || activeBefore?.id !== tabId) {
      reply({ type: 'capture_error', code: 'not_active' });
      return;
    }
  } catch {
    reply({ type: 'capture_error', code: 'not_active' });
    return;
  }

  let dataUrl: string;
  try {
    dataUrl = await chrome.tabs.captureVisibleTab(windowId, { format: 'png' });
  } catch (error) {
    reply({ type: 'capture_error', code: isCapturePermissionError(error) ? 'permission' : 'capture' });
    return;
  }

  try {
    const after = await chrome.tabs.get(tabId);
    const [activeAfter] = await chrome.tabs.query({ active: true, windowId });
    if (after.windowId !== windowId || normalizedWebUrl(after.url) !== normalizedWebUrl(pageUrl.href) || activeAfter?.id !== tabId) {
      reply({ type: 'capture_error', code: 'race' });
      return;
    }
  } catch {
    reply({ type: 'capture_error', code: 'race' });
    return;
  }
  if (signal.aborted) return;

  let png: Uint8Array;
  try { png = decodePngDataUrl(dataUrl); }
  catch (error) {
    if (error instanceof ExtensionCaptureError && error.reason === 'too_large') {
      reply({ type: 'capture_preview', data_url: dataUrl });
      reply({ type: 'capture_result', success: false, code: 'too_large' });
    } else {
      reply({ type: 'capture_error', code: 'capture' });
    }
    return;
  }
  reply({ type: 'capture_preview', data_url: dataUrl });
  try {
    const captureId = await uploadExtensionCapture(API_ORIGIN, token, png, signal);
    reply({ type: 'capture_result', success: true, capture_id: captureId });
  } catch (error) {
    if (!signal.aborted) reply({ type: 'capture_result', success: false,
      code: error instanceof ExtensionCaptureError ? error.reason : 'upload' });
  }
}

function safeWebUrl(value: string | undefined): URL | undefined {
  if (typeof value !== 'string') return undefined;
  try {
    const url = new URL(value);
    return url.protocol === 'http:' || url.protocol === 'https:' ? url : undefined;
  } catch { return undefined; }
}

function normalizedWebUrl(value: string | undefined): string | undefined {
  const url = safeWebUrl(value);
  if (!url) return undefined;
  url.hash = '';
  return url.href;
}

function isCapturePermissionError(error: unknown): boolean {
  return error instanceof Error && /<all_urls>|activeTab|permission/i.test(error.message);
}

function decodePngDataUrl(value: string): Uint8Array {
  const match = /^data:image\/png;base64,([A-Za-z0-9+/]+={0,2})$/.exec(value);
  if (!match) throw new Error('Invalid PNG capture');
  const encoded = match[1];
  const length = Math.floor(encoded.length * 3 / 4) - (encoded.endsWith('==') ? 2 : encoded.endsWith('=') ? 1 : 0);
  if (length > 10 * 1024 * 1024) throw new ExtensionCaptureError('too_large');
  const raw = atob(encoded);
  const bytes = new Uint8Array(raw.length);
  for (let index = 0; index < raw.length; index++) bytes[index] = raw.charCodeAt(index);
  return bytes;
}

async function startChat(port: chrome.runtime.Port, requestId: string, message: string, controller: AbortController): Promise<void> {
  const reply = (payload: Record<string, unknown>) => {
    try { port.postMessage({ request_id: requestId, ...payload }); } catch { /* tab was closed */ }
  };
  const keepAlive = setInterval(() => reply({ type: 'working' }), 10_000);
  try {
    const values = await chrome.storage.local.get(assistantEnabledKey);
    if (controller.signal.aborted) return;
    if (values[assistantEnabledKey] !== true) {
      reply({ type: 'error', code: 'unauthorized' });
      return;
    }
    let token: string | undefined;
    try { token = await session.getAccessToken(); }
    catch {
      reply({ type: 'error', code: 'network' });
      return;
    }
    if (!token) {
      reply({ type: 'error', code: 'unauthorized' });
      return;
    }
    await streamChat(
      API_ORIGIN,
      token,
      message,
      controller.signal,
      (event) => reply({ type: 'event', event }),
      () => reply({ type: 'accepted' }),
    );
    if (!controller.signal.aborted) reply({ type: 'done' });
  } catch (error) {
    if (!controller.signal.aborted) {
      reply({ type: 'error', code: error instanceof ChatStreamError ? error.reason : 'stream' });
    }
  } finally { clearInterval(keepAlive); }
}

async function startHistory(port: chrome.runtime.Port, requestId: string, cursor: string | undefined, controller: AbortController): Promise<void> {
  const reply = (payload: Record<string, unknown>) => {
    try { port.postMessage({ request_id: requestId, ...payload }); } catch { /* tab was closed */ }
  };
  const keepAlive = setInterval(() => reply({ type: 'working' }), 10_000);
  try {
    const values = await chrome.storage.local.get(assistantEnabledKey);
    if (controller.signal.aborted) return;
    if (values[assistantEnabledKey] !== true) {
      reply({ type: 'error', code: 'unauthorized' });
      return;
    }
    let token: string | undefined;
    try { token = await session.getAccessToken(); }
    catch {
      reply({ type: 'error', code: 'network' });
      return;
    }
    if (!token) {
      reply({ type: 'error', code: 'unauthorized' });
      return;
    }
    const result = await getChatHistory(API_ORIGIN, token, cursor, controller.signal);
    if (!controller.signal.aborted) reply({ type: 'history', result });
  } catch (error) {
    if (!controller.signal.aborted) {
      reply({ type: 'error', code: error instanceof ChatHistoryError ? error.reason : 'history' });
    }
  } finally { clearInterval(keepAlive); }
}

async function handleCapture(info: chrome.contextMenus.OnClickData, tab?: chrome.tabs.Tab): Promise<void> {
  if (typeof info.menuItemId !== 'string' || !info.menuItemId.startsWith('fogg-')) return;
  const kind = info.menuItemId.slice('fogg-'.length);
  const tabId = tab?.id;
  if (typeof tabId !== 'number') {
    showCaptureResult('CTX', 'Could not access this tab.');
    return;
  }
  try {
    await saveIdeaFromFrame(tabId, info.frameId ?? 0, kind, info.srcUrl, info.linkUrl);
  } catch (error) {
    showIdeaSaveFailure(error);
  }
}

async function saveIdeaFromFrame(
  tabId: number,
  frameId: number,
  kind: string,
  mediaUrl?: string,
  linkUrl?: string,
): Promise<void> {
  const token = await session.getAccessToken().catch(() => undefined);
  if (!token) {
    updateMenus(false);
    throw new IdeaSaveError('unauthorized');
  }
  let context;
  try {
    context = await readFrameContext(tabId, frameId, mediaUrl, linkUrl);
  } catch {
    throw new IdeaSaveError('context');
  }
  try {
    const capture: IdeaCapture = buildCapture(kind, context, crypto.randomUUID(), mediaUrl, linkUrl);
    const idea = await submitIdea(API_ORIGIN, token, capture);
    await chrome.tabs.sendMessage(tabId, { type: 'assistant:idea-captured', idea }).catch(() => undefined);
    showCaptureResult('SAVED', 'Idea saved to FOGG.');
  } catch {
    throw new IdeaSaveError('save');
  }
}

class IdeaSaveError extends Error {
  constructor(readonly code: 'unauthorized' | 'context' | 'save') { super(code); }
}

function showIdeaSaveFailure(error: unknown): void {
  if (error instanceof IdeaSaveError && error.code === 'unauthorized') {
    showCaptureResult('SIGN IN', 'Sign in to FOGG before saving.');
  } else if (error instanceof IdeaSaveError && error.code === 'context') {
    showCaptureResult('CTX', 'Could not read page context. Try saving from the page itself.');
  } else {
    showCaptureResult('SAVE', 'FOGG could not save this idea. Check your connection or sign in again.');
  }
}

function showCaptureResult(badge: string, message: string): void {
  console.info(`FOGG capture: ${message}`);
  void chrome.storage.local.set({
    'fogg.capture.lastResult': { badge, message, at: Date.now() },
  });
  chrome.action.setBadgeText({ text: badge });
  chrome.action.setBadgeBackgroundColor({ color: badge === 'SAVED' ? '#24734f' : '#a33a32' });
  chrome.action.setTitle({ title: `FOGG — ${message}` });
}

const errors: Record<AuthAction, string> = {
  status: 'Could not check your FOGG session. Try again.',
  signIn: signInError,
  signOut: 'Could not sign out of FOGG. Try again.',
};

chrome.runtime.onMessage.addListener((action: unknown, sender, respond) => {
  const isPopup = sender?.id === chrome.runtime.id &&
    sender.url === chrome.runtime.getURL('popup/index.html') && isPopupAction(action);
  const isOrb = isWebPageSender(sender) && (action === 'status' || action === 'signIn');
  const row = typeof action === 'object' && action !== null ? action as Record<string, unknown> : undefined;
  const isHoverSave = isWebPageSender(sender) && row?.type === 'assistant:save-hover-item';
  if (!isPopup && !isOrb && !isHoverSave) return;

  if (isHoverSave) {
    const mediaUrl = row?.media_url;
    const linkUrl = row?.link_url;
    const kind = row?.kind;
    if (typeof mediaUrl !== 'string' || !isHttpUrl(mediaUrl) ||
        (kind !== 'image' && kind !== 'link') ||
        (linkUrl !== undefined && (typeof linkUrl !== 'string' || !isHttpUrl(linkUrl))) ||
        (kind === 'link' && (typeof linkUrl !== 'string' || !isHttpUrl(linkUrl)))) {
      respond({ success: false, code: 'invalid_image' });
      return;
    }
    const tabId = sender.tab?.id;
    if (typeof tabId !== 'number') {
      respond({ success: false, code: 'unavailable' });
      return;
    }
    void (async () => {
      try {
        if (!(await getAssistantEnabled())) {
          respond({ success: false, code: 'disabled' });
          return;
        }
        await saveIdeaFromFrame(tabId, sender.frameId ?? 0, kind, mediaUrl, typeof linkUrl === 'string' ? linkUrl : undefined);
        respond({ success: true });
      } catch (error) {
        showIdeaSaveFailure(error);
        respond({ success: false, code: error instanceof IdeaSaveError ? error.code : 'save' });
      }
    })();
    return true;
  }

  if (isPopup && typeof action === 'object') {
    void setAssistantEnabled(action.enabled).then(async () => {
      const status = await session.status().catch(() => ({ signedIn: false as const }));
      respond({ status, assistantEnabled: await getAssistantEnabled() });
    }, () => respond({ error: 'Could not update assistant setting.' }));
    return true;
  }
  const authAction = action as AuthAction;
  void session[authAction]().then(
    async (status) => {
      signedIn = status.signedIn;
      accountId = status.signedIn ? status.accountId : undefined;
      updateMenus(status.signedIn);
      await syncOrbVisibility();
      if (isOrb) {
        respond({ status, assistantEnabled: await getAssistantEnabled() });
        return;
      }
      const stored = await chrome.storage.local.get('fogg.capture.lastResult');
      const captureResult = stored['fogg.capture.lastResult'];
      respond({
        status,
        assistantEnabled: await getAssistantEnabled(),
        ...(typeof captureResult === 'object' && captureResult !== null &&
          'message' in captureResult && typeof captureResult.message === 'string' &&
          'at' in captureResult && typeof captureResult.at === 'number' &&
          Date.now() - captureResult.at < 10 * 60_000
          ? { captureMessage: captureResult.message }
          : {}),
      });
    },
    () => {
      signedIn = false;
      accountId = undefined;
      updateMenus(false);
      void syncOrbVisibility();
      respond({ error: errors[authAction] });
    },
  );
  return true;
});

async function setAssistantEnabled(enabled: boolean): Promise<void> {
  await chrome.storage.local.set({ [assistantEnabledKey]: enabled });
  await syncOrbVisibility();
}

function isWebPageSender(sender: chrome.runtime.MessageSender): boolean {
  if (sender.id !== chrome.runtime.id || sender.frameId !== 0 || typeof sender.tab?.id !== 'number' ||
      typeof sender.url !== 'string') return false;
  try {
    const url = new URL(sender.url);
    return url.protocol === 'http:' || url.protocol === 'https:';
  } catch { return false; }
}
