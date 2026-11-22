import { createSessionApi, submitIdea } from '../../../api/client.js';
import type { IdeaCapture } from '../../../capture/types.js';
import { buildCapture } from '../../../capture/build-capture.js';
import { authorize, signInError } from '../../../auth/authorization.js';
import { isAuthAction, type AuthAction } from '../../../auth/messages.js';
import { SessionManager } from '../../../auth/session.js';
import { authorizationBrowser, createCredentialStore, readFrameContext } from '../platform/browser.js';
import { onCaptureClick, registerContextMenus, setContextMenusEnabled } from '../platform/context-menus.js';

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
function updateMenus(enabled: boolean, force = false): void {
  if (!force && menusEnabled === enabled) return;
  menusEnabled = enabled;
  setContextMenusEnabled(enabled);
}

async function checkSession(): Promise<void> {
  try {
    const status = await session.status();
    updateMenus(status.signedIn);
  } catch {
    updateMenus(false);
  }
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
chrome.contextMenus.onClicked.addListener((info, tab) => {
  void handleCapture(info, tab);
});

async function handleCapture(info: chrome.contextMenus.OnClickData, tab?: chrome.tabs.Tab): Promise<void> {
  if (typeof info.menuItemId !== 'string' || !info.menuItemId.startsWith('fogg-')) return;
  const token = await session.getAccessToken().catch(() => undefined);
  if (!token) {
    updateMenus(false);
    showCaptureResult('SIGN IN', 'Sign in to FOGG before saving.');
    return;
  }
  const kind = info.menuItemId.slice('fogg-'.length);
  const tabId = tab?.id;
  if (typeof tabId !== 'number') {
    showCaptureResult('CTX', 'Could not access this tab.');
    return;
  }
  let context;
  try {
    context = await readFrameContext(tabId, info.frameId ?? 0, info.srcUrl, info.linkUrl);
  } catch {
    showCaptureResult('CTX', 'Could not read page context. Try saving from the page itself.');
    return;
  }
  try {
    const capture: IdeaCapture = buildCapture(kind, context, crypto.randomUUID(), info.srcUrl, info.linkUrl);
    await submitIdea(API_ORIGIN, token, capture);
    showCaptureResult('SAVED', 'Idea saved to FOGG.');
  } catch {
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
  if (
    !sender ||
    sender.id !== chrome.runtime.id ||
    sender.url !== chrome.runtime.getURL('popup/index.html') ||
    !isAuthAction(action)
  ) {
    return;
  }
  void session[action]().then(
    async (status) => {
      updateMenus(status.signedIn);
      const stored = await chrome.storage.local.get('fogg.capture.lastResult');
      const captureResult = stored['fogg.capture.lastResult'];
      respond({
        status,
        ...(typeof captureResult === 'object' && captureResult !== null &&
          'message' in captureResult && typeof captureResult.message === 'string' &&
          'at' in captureResult && typeof captureResult.at === 'number' &&
          Date.now() - captureResult.at < 10 * 60_000
          ? { captureMessage: captureResult.message }
          : {}),
      });
    },
    () => {
      updateMenus(false);
      respond({ error: errors[action] });
    },
  );
  return true;
});
