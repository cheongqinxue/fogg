import { isCaptureCommand, shouldSubmitOnShortcut, toggledDialogueState } from '../../../ui/orb/dialogue.js';
import { splitFlapMarkup, splitFlapStyles, startSplitFlap } from '../../../ui/mascot-board/split-flap.js';
import type { ChatHistoryMessage, ChatHistoryPage } from '../../../api/client.js';
import type { AuthReply } from '../../../auth/messages.js';

const elementId = 'fogg-mechanical-orb';

if (!document.getElementById(elementId)) {
  const host = document.createElement('div');
  host.id = elementId;
  host.style.cssText = 'position:fixed;right:20px;bottom:20px;z-index:2147483647;width:min(240px,calc(100vw - 32px));aspect-ratio:482 / 280;display:block;';
  const shadow = host.attachShadow({ mode: 'closed' });
  shadow.innerHTML = `
    <style>
      :host { all: initial; }
      button.orb { display:block; width:100%; height:100%; padding:0; border:0; border-radius:5px; background:transparent; cursor:pointer; filter:drop-shadow(0 4px 9px #092d3540); transition:transform .18s ease,filter .18s ease; }
      button.orb:hover { transform:translateY(-2px); filter:drop-shadow(0 7px 12px #092d3550); }
      button.orb:focus-visible { outline:3px solid #d9a36b; outline-offset:3px; }
      @media (prefers-reduced-motion: reduce) { button { transition:none; } }
      ${splitFlapStyles}
      .dialogue { position:absolute; right:0; bottom:calc(100% + 12px); width:min(360px,calc(100vw - 24px)); height:min(480px,calc(100vh - 180px)); min-height:260px; box-sizing:border-box; overflow:hidden; border:1px solid #c6e2df; border-radius:14px; background:#f9fffe; color:#163b43; box-shadow:0 12px 35px #092d3540; font:14px/1.45 system-ui,sans-serif; display:flex; flex-direction:column; }
      .dialogue[hidden] { display:none; }
      .dialogue header { display:flex; flex:0 0 auto; justify-content:space-between; align-items:center; padding:12px 15px; border-bottom:1px solid #dce9e7; background:#fff; font-weight:700; }
      .auth-required { display:flex; flex:1; flex-direction:column; align-items:center; justify-content:center; gap:8px; color:#315c62; }
      .auth-required[hidden] { display:none; }
      .auth-required .sign-in-status { margin:0; color:#668087; font-size:12px; }
      .auth-required a { display:inline-block; padding:9px 18px; border:1px solid #8abbb7; border-radius:8px; color:#176e70; background:#edf7f5; font-weight:700; text-decoration:none; text-underline-offset:3px; }
      .auth-required a[aria-disabled="true"] { opacity:.6; pointer-events:none; }
      .chat-content { display:flex; flex:1; flex-direction:column; min-height:0; }
      .chat-content[hidden] { display:none; }
      .dialogue button { width:auto; height:auto; padding:7px 10px; border:1px solid #8abbb7; border-radius:7px; color:#174b50; background:#e9f7f5; filter:none; font:inherit; }
      .dialogue button:hover { transform:none; }
      .dialogue .close { padding:2px 7px; font-size:18px; }
      .messages { overflow:auto; flex:1; min-height:100px; padding:12px 14px; scroll-behavior:smooth; }
      .history-status { min-height:16px; margin:0 0 5px; color:#a33a32; font-size:11px; }
      .older { align-self:center; margin:2px 0 6px; font-size:11px !important; }
      .message { width:fit-content; max-width:86%; margin:0 0 10px; padding:9px 11px; border-radius:12px; white-space:pre-wrap; overflow-wrap:anywhere; }
      .message.user { margin-left:auto; border-bottom-right-radius:4px; color:#fff; background:#267b79; }
      .message.assistant { margin-right:auto; border:1px solid #dce9e7; border-bottom-left-radius:4px; color:#163b43; background:#fff; }
      .chat-content form { flex:0 0 auto; padding:11px 12px 12px; border-top:1px solid #dce9e7; background:#fff; }
      .dialogue textarea { display:block; width:100%; min-height:70px; max-height:130px; box-sizing:border-box; resize:vertical; border:1px solid #bdd1ce; border-radius:10px; padding:10px 11px; color:#163b43; background:#fff; font:inherit; }
      .shortcut { margin:5px 0 0; color:#668087; font-size:10px; }
      .capture-preview { margin:8px 0; padding:8px; border:1px solid #c6e2df; border-radius:8px; background:white; }
      .capture-preview[hidden] { display:none; }
      .capture-preview figcaption { margin-bottom:6px; color:#46646a; font-size:11px; }
      .capture-preview img { display:block; width:100%; max-height:180px; object-fit:contain; background:#eaf2f1; }
      .capture-preview button { margin-top:6px; }
      .actions { display:flex; justify-content:space-between; align-items:center; gap:8px; margin-top:8px; }
      .status { min-height:18px; margin:8px 0 0; color:#46646a; font-size:12px; }
      .status.error { color:#a33a32; }
    </style>
    <button class="orb" type="button" aria-label="FOGG assistant" title="FOGG assistant">${splitFlapMarkup}</button>
    <section class="dialogue" role="dialog" aria-label="Chat with FOGG" aria-modal="false" hidden>
      <header><span>Chat</span><button class="close" type="button" aria-label="Close chat">×</button></header>
      <section class="auth-required" hidden>
        <a class="sign-in-link" href="#">Sign In</a>
        <p class="sign-in-status" role="status"></p>
      </section>
      <div class="chat-content" hidden>
        <p class="history-status" role="status"></p>
        <button class="older" type="button" hidden>Load older messages</button>
        <div class="messages" role="log" aria-live="polite" aria-relevant="additions text"></div>
        <figure class="capture-preview" hidden><figcaption></figcaption><img alt="Local visible-tab screenshot preview"><button class="discard-capture" type="button">Discard preview</button></figure>
        <form><textarea aria-label="Message FOGG" placeholder="Message FOGG…"></textarea><p class="shortcut">Ctrl+Enter to send · Enter for a new line</p><div class="actions"><span class="status" role="status"></span><button class="capture-button" type="button">Capture</button><button type="submit">Send</button></div></form>
      </div>
    </section>
  `;
  document.documentElement.append(host);
  const orbButton = shadow.querySelector<HTMLButtonElement>('.orb')!;
  const board = shadow.querySelector<HTMLElement>('.split-flap-board')!;
  let stopBoardAnimation: () => void = () => {};
  let orbRemoved = false;
  orbButton.addEventListener('pointerenter', () => {
    if (!orbRemoved && board.dataset.animating !== 'true') {
      stopBoardAnimation = startSplitFlap(board);
    }
  });
  const dialogue = shadow.querySelector<HTMLElement>('.dialogue')!;
  const authRequired = shadow.querySelector<HTMLElement>('.auth-required')!;
  const signInLink = shadow.querySelector<HTMLAnchorElement>('.sign-in-link')!;
  const signInStatus = shadow.querySelector<HTMLElement>('.sign-in-status')!;
  const chatContent = shadow.querySelector<HTMLElement>('.chat-content')!;
  const messageBox = shadow.querySelector<HTMLTextAreaElement>('textarea')!;
  const messages = shadow.querySelector<HTMLElement>('.messages')!;
  const form = shadow.querySelector<HTMLFormElement>('form')!;
  const sendButton = shadow.querySelector<HTMLButtonElement>('form button')!;
  const captureButton = shadow.querySelector<HTMLButtonElement>('.capture-button')!;
  const capturePreview = shadow.querySelector<HTMLElement>('.capture-preview')!;
  const captureImage = shadow.querySelector<HTMLImageElement>('.capture-preview img')!;
  const captureCaption = shadow.querySelector<HTMLElement>('.capture-preview figcaption')!;
  const status = shadow.querySelector<HTMLElement>('.status')!;
  const historyStatus = shadow.querySelector<HTMLElement>('.history-status')!;
  const olderButton = shadow.querySelector<HTMLButtonElement>('.older')!;
  let dialogueOpen = false;
  let port: chrome.runtime.Port | undefined;
  let activeRequest: string | undefined;
  let historyPort: chrome.runtime.Port | undefined;
  let historyRequestId: string | undefined;
  let historyLoadId = 0;
  let olderCursor: string | undefined;
  let hasOlder = false;
  let captureInProgress = false;
  let authSignedIn: boolean | undefined;
  let authCheckId = 0;

  const setStatus = (text: string, error = false) => {
    status.textContent = text;
    status.classList.toggle('error', error);
  };
  const setAuthView = (signedIn: boolean) => {
    authSignedIn = signedIn;
    authRequired.hidden = signedIn;
    chatContent.hidden = !signedIn;
    if (!signedIn) {
      cancelStream();
      cancelHistory();
    }
  };
  const checkAuthView = async () => {
    const requestId = ++authCheckId;
    authRequired.hidden = false;
    chatContent.hidden = true;
    signInLink.hidden = true;
    signInStatus.textContent = '';
    try {
      const reply: AuthReply = await chrome.runtime.sendMessage('status');
      if (!dialogueOpen || requestId !== authCheckId) return;
      if ('error' in reply) throw new Error(reply.error);
      setAuthView(reply.status.signedIn);
      if (reply.status.signedIn) {
        messageBox.focus();
        void loadLatestHistory();
      } else {
        signInLink.hidden = false;
        signInStatus.textContent = '';
      }
    } catch {
      if (!dialogueOpen || requestId !== authCheckId) return;
      setAuthView(false);
      signInLink.hidden = false;
      signInStatus.textContent = 'Could not verify your session. You can still try signing in.';
    }
  };
  const closeDialogue = () => {
    if (!dialogueOpen) return;
    dialogueOpen = false;
    authCheckId += 1;
    dialogue.hidden = true;
    cancelStream();
    cancelHistory();
    orbButton.focus();
  };
  const toggleDialogue = () => {
    dialogueOpen = toggledDialogueState(dialogueOpen);
    dialogue.hidden = !dialogueOpen;
    if (dialogueOpen) {
      void checkAuthView();
    } else {
      authCheckId += 1;
      cancelStream();
      cancelHistory();
    }
  };
  function cancelStream() {
    const activePort = port;
    const requestId = activeRequest;
    port = undefined;
    activeRequest = undefined;
    sendButton.disabled = false;
    if (activePort && requestId) {
      try { activePort.postMessage({ type: 'cancel', request_id: requestId }); } catch { /* disconnected */ }
      activePort.disconnect();
    }
  }
  function appendMessage(role: 'user' | 'assistant'): HTMLElement {
    const node = document.createElement('p');
    node.className = `message ${role}`;
    node.setAttribute('aria-label', role === 'user' ? 'You' : 'FOGG');
    messages.append(node);
    messages.scrollTop = messages.scrollHeight;
    return node;
  }
  function makeHistoryMessage(item: ChatHistoryMessage): HTMLElement {
    const node = document.createElement('p');
    node.className = `message ${item.role}`;
    node.setAttribute('aria-label', item.role === 'user' ? 'You' : 'FOGG');
    node.textContent = item.text;
    node.title = item.timestamp;
    return node;
  }
  function cancelHistory() {
    historyLoadId++;
    const loadingPort = historyPort;
    historyPort = undefined;
    historyRequestId = undefined;
    if (loadingPort) loadingPort.disconnect();
  }
  function loadLatestHistory() {
    if (activeRequest) return;
    cancelHistory();
    olderCursor = undefined;
    hasOlder = false;
    olderButton.hidden = true;
    void requestHistory(undefined, false);
  }
  function loadOlderHistory() {
    if (!activeRequest && !historyRequestId && hasOlder && olderCursor) {
      void requestHistory(olderCursor, true);
    }
  }
  function requestHistory(cursor: string | undefined, prepend: boolean) {
    const requestId = crypto.randomUUID();
    const loadId = ++historyLoadId;
    historyRequestId = requestId;
    historyStatus.textContent = cursor ? 'Loading older messages…' : 'Loading saved conversation…';
    let currentPort: chrome.runtime.Port | undefined;
    try {
      currentPort = chrome.runtime.connect({ name: 'fogg-chat' });
      historyPort = currentPort;
      currentPort.onMessage.addListener((raw: unknown) => {
        if (!raw || typeof raw !== 'object' || !('request_id' in raw) || raw.request_id !== requestId || !('type' in raw)) return;
        const reply = raw as Record<string, unknown>;
        if (reply.type === 'working') return;
        if (reply.type === 'history' && isHistoryPage(reply.result)) {
          finishHistoryRequest();
          if (loadId !== historyLoadId || !dialogueOpen || activeRequest) return;
          renderHistory(reply.result, prepend);
          olderCursor = reply.result.next_cursor ?? undefined;
          hasOlder = reply.result.has_more && Boolean(olderCursor);
          olderButton.hidden = !hasOlder;
          historyStatus.textContent = '';
        } else if (reply.type === 'error') {
          finishHistoryRequest();
          if (loadId === historyLoadId && dialogueOpen) {
            historyStatus.textContent = reply.code === 'unauthorized'
              ? 'Sign in again from the toolbar to load saved chat.'
              : reply.code === 'network'
                ? 'Could not connect to load chat history.'
                : 'Could not load saved chat history.';
          }
        }
      });
      currentPort.onDisconnect.addListener(() => {
        if (historyRequestId !== requestId) return;
        finishHistoryRequest();
        if (loadId === historyLoadId && dialogueOpen) historyStatus.textContent = 'Chat history connection closed. Try again.';
      });
      currentPort.postMessage({ type: 'history', request_id: requestId, ...(cursor ? { cursor } : {}) });
    } catch {
      historyRequestId = undefined;
      historyPort = undefined;
      if (loadId === historyLoadId) historyStatus.textContent = 'Could not connect to load chat history.';
    }
    function finishHistoryRequest() {
      if (historyRequestId !== requestId) return;
      historyRequestId = undefined;
      historyPort = undefined;
      try { currentPortDisconnect(); } catch { /* already disconnected */ }
    }
    function currentPortDisconnect() { currentPort?.disconnect(); }
  }
  function renderHistory(page: ChatHistoryPage, prepend: boolean) {
    if (prepend) {
      const oldHeight = messages.scrollHeight;
      const oldTop = messages.scrollTop;
      const fragment = document.createDocumentFragment();
      for (const item of page.messages) fragment.append(makeHistoryMessage(item));
      messages.prepend(fragment);
      messages.scrollTop = oldTop + (messages.scrollHeight - oldHeight);
      return;
    }
    messages.replaceChildren();
    if (page.messages.length === 0) {
      const empty = document.createElement('p');
      empty.className = 'message assistant';
      empty.textContent = 'Hi! What would you like to know?';
      messages.append(empty);
      return;
    }
    const fragment = document.createDocumentFragment();
    for (const item of page.messages) fragment.append(makeHistoryMessage(item));
    messages.append(fragment);
    messages.scrollTop = messages.scrollHeight;
  }
  function isHistoryPage(value: unknown): value is ChatHistoryPage {
    if (typeof value !== 'object' || value === null || !('messages' in value) || !Array.isArray(value.messages) ||
        !('has_more' in value) || typeof value.has_more !== 'boolean' ||
        !('next_cursor' in value) || (typeof value.next_cursor !== 'string' && value.next_cursor !== null)) return false;
    return value.messages.every((item) => typeof item === 'object' && item !== null &&
      'id' in item && typeof item.id === 'string' && 'role' in item &&
      (item.role === 'user' || item.role === 'assistant') && 'text' in item && typeof item.text === 'string' &&
      'timestamp' in item && typeof item.timestamp === 'string');
  }
  async function handleCaptureCommand() {
    if (captureInProgress) return;
    captureInProgress = true;
    captureButton.disabled = true;
    setStatus('Capturing this tab locally…');
    host.style.visibility = 'hidden';
    try {
      await new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
      const result = await requestVisibleScreenshot();
      if (result.success) {
        setStatus(`Screenshot uploaded to FOGG (${result.captureId}).`);
        captureCaption.textContent = 'Local preview · uploaded to FOGG';
      } else {
        setStatus(captureUploadError(result.code), true);
        captureCaption.textContent = 'Local preview · upload did not complete';
      }
    } catch (error) {
      setStatus(captureErrorMessage(error instanceof Error ? error.message : 'capture'), true);
    } finally {
      host.style.visibility = '';
      captureButton.disabled = false;
      captureInProgress = false;
    }
  }
  function requestVisibleScreenshot(): Promise<{ success: boolean; captureId?: string; code?: string }> {
    return new Promise((resolve, reject) => {
      const requestId = crypto.randomUUID();
      let finished = false;
      let currentPort: chrome.runtime.Port | undefined;
      const timeout = setTimeout(() => finish(() => reject(new Error('timeout'))), 60_000);
      const finish = (action: () => void) => {
        if (finished) return;
        finished = true;
        clearTimeout(timeout);
        try { currentPort?.disconnect(); } catch { /* already disconnected */ }
        action();
      };
      try {
        currentPort = chrome.runtime.connect({ name: 'fogg-capture' });
        currentPort.onMessage.addListener((raw: unknown) => {
          if (!raw || typeof raw !== 'object' || !('request_id' in raw) || raw.request_id !== requestId || !('type' in raw)) return;
          const message = raw as Record<string, unknown>;
          if (message.type === 'capture_working') return;
          if (message.type === 'capture_preview' && typeof message.data_url === 'string' && message.data_url.startsWith('data:image/png;base64,')) {
            host.style.visibility = '';
            captureImage.src = message.data_url;
            capturePreview.hidden = false;
            captureCaption.textContent = 'Local screenshot preview · uploading to FOGG…';
            setStatus('Uploading screenshot to FOGG…');
          } else if (message.type === 'capture_result') {
            finish(() => resolve({ success: message.success === true,
              ...(typeof message.capture_id === 'string' ? { captureId: message.capture_id } : {}),
              ...(typeof message.code === 'string' ? { code: message.code } : {}),
            }));
          } else if (message.type === 'capture_error') {
            finish(() => reject(new Error(typeof message.code === 'string' ? message.code : 'capture')));
          }
        });
        currentPort.onDisconnect.addListener(() => {
          if (!finished) finish(() => reject(new Error('connection')));
        });
        currentPort.postMessage({ type: 'capture', request_id: requestId, page_url: location.href });
      } catch {
        finish(() => reject(new Error('connection')));
      }
    });
  }
  function captureUploadError(code: string | undefined): string {
    if (code === 'unauthorized') return 'Local preview ready, but sign in again to upload it.';
    if (code === 'network') return 'Local preview ready, but FOGG could not be reached.';
    if (code === 'too_large') return 'Local preview ready, but this PNG is over the 10 MiB upload limit.';
    return 'Local preview ready, but FOGG could not save the screenshot.';
  }
  function captureErrorMessage(code: string): string {
    if (code === 'permission') return 'Chrome requires a toolbar click or the FOGG keyboard shortcut on this page before screenshot capture. Then retry.';
    if (code === 'not_active') return 'This page is no longer the active tab. Return to it and retry.';
    if (code === 'race') return 'The active tab changed during capture. Retry on the intended page.';
    if (code === 'not_web_page') return 'Screenshots are available only on an active HTTP or HTTPS page.';
    if (code === 'unauthorized') return 'Sign in and enable the assistant before capturing.';
    if (code === 'network') return 'Could not prepare the screenshot upload. Check your connection.';
    if (code === 'timeout') return 'Screenshot capture took too long. Try again.';
    return 'Could not capture this tab. Check Chrome’s extension errors and retry.';
  }
  shadow.querySelector<HTMLButtonElement>('.discard-capture')?.addEventListener('click', () => {
    captureImage.removeAttribute('src');
    capturePreview.hidden = true;
    captureCaption.textContent = '';
  });
  signInLink.addEventListener('click', async (event) => {
    event.preventDefault();
    signInLink.setAttribute('aria-disabled', 'true');
    signInStatus.textContent = 'Opening FOGG sign-in…';
    try {
      const reply: AuthReply = await chrome.runtime.sendMessage('signIn');
      if ('error' in reply) throw new Error(reply.error);
      setAuthView(reply.status.signedIn);
      if (reply.status.signedIn) {
        signInStatus.textContent = '';
        messageBox.focus();
        void loadLatestHistory();
      } else {
        signInStatus.textContent = 'Sign-in did not complete. Follow the link to try again.';
      }
    } catch {
      setAuthView(false);
      signInStatus.textContent = 'Could not start sign-in. Try again or use the toolbar popup.';
    } finally {
      signInLink.removeAttribute('aria-disabled');
      signInLink.hidden = false;
    }
  });
  captureButton.addEventListener('click', () => { void handleCaptureCommand(); });
  olderButton.addEventListener('click', loadOlderHistory);
  orbButton.addEventListener('click', toggleDialogue);
  shadow.querySelector('.close')?.addEventListener('click', closeDialogue);
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const text = messageBox.value.trim();
    if (!text || activeRequest) {
      if (!text) setStatus('Type a message first.', true);
      return;
    }
    if (isCaptureCommand(text)) {
      messageBox.value = '';
      void handleCaptureCommand();
      return;
    }
    cancelHistory();
    historyStatus.textContent = '';
    const requestId = crypto.randomUUID();
    activeRequest = requestId;
    appendMessage('user').textContent = text;
    const answer = appendMessage('assistant');
    messageBox.value = '';
    sendButton.disabled = true;
    setStatus('Connecting to FOGG…');
    let currentPort: chrome.runtime.Port | undefined;
    try {
      currentPort = chrome.runtime.connect({ name: 'fogg-chat' });
      port = currentPort;
      currentPort.onMessage.addListener((raw: unknown) => {
        if (!raw || typeof raw !== 'object' || !('request_id' in raw) || raw.request_id !== requestId || !('type' in raw)) return;
        const reply = raw as Record<string, unknown>;
        if (reply.type === 'accepted') {
          setStatus('FOGG is thinking…');
        } else if (reply.type === 'working') {
          if (status.textContent === 'Connecting to FOGG…') setStatus('Waiting for FOGG…');
        } else if (reply.type === 'event' && reply.event && typeof reply.event === 'object' && 'type' in reply.event) {
          const chatEvent = reply.event as Record<string, unknown>;
          if (chatEvent.type === 'assistant_delta' && typeof chatEvent.delta === 'string') {
            answer.textContent += chatEvent.delta;
            messages.scrollTop = messages.scrollHeight;
            setStatus('');
          } else if (chatEvent.type === 'tool_call_start' && typeof chatEvent.name === 'string') {
            setStatus(`Working with ${chatEvent.name.replace(/[_-]+/g, ' ')}…`);
          } else if (chatEvent.type === 'evaluation_progress') {
            setStatus('Thinking through the options…');
          } else if (chatEvent.type === 'evaluation_comment' && typeof chatEvent.comment === 'string') {
            setStatus(chatEvent.comment.slice(0, 180));
          } else if (chatEvent.type === 'assistant_done') {
            setStatus('');
          }
          return;
        }
        if (reply.type === 'error') {
          const unauthorized = reply.code === 'unauthorized';
          setStatus(unauthorized
            ? 'Your FOGG sign-in needs refreshing. Open the toolbar popup and sign in again.'
            : reply.code === 'network'
              ? 'Could not connect. Check your connection and try again.'
              : 'FOGG could not finish this reply. Try again.', true);
          finishRequest();
        } else if (reply.type === 'done') {
          finishRequest();
        }
      });
      currentPort.onDisconnect.addListener(() => {
        if (activeRequest === requestId) {
          port = undefined;
          activeRequest = undefined;
          sendButton.disabled = false;
          if (dialogueOpen) setStatus('Connection closed before FOGG finished. Try again.', true);
        }
      });
      currentPort.postMessage({ type: 'start', request_id: requestId, message: text });
    } catch {
      finishRequest();
      setStatus('Could not connect to FOGG. Open the toolbar popup to check sign-in.', true);
    }
    function finishRequest() {
      if (activeRequest !== requestId) return;
      activeRequest = undefined;
      port = undefined;
      sendButton.disabled = false;
      try { currentPort?.disconnect(); } catch { /* already disconnected */ }
    }
  });
  messageBox.addEventListener('keydown', (event) => {
    if (shouldSubmitOnShortcut(event)) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  shadow.addEventListener('keydown', (rawEvent) => {
    const event = rawEvent as KeyboardEvent;
    if (event.key === 'Escape' && dialogueOpen) closeDialogue();
  });
  chrome.runtime.onMessage.addListener((message) => {
    if (typeof message === 'object' && message !== null && 'type' in message &&
        message.type === 'assistant:auth-state' && 'signedIn' in message && typeof message.signedIn === 'boolean') {
      const changed = authSignedIn !== message.signedIn;
      setAuthView(message.signedIn);
      if (changed && message.signedIn && dialogueOpen) {
        messageBox.focus();
        void loadLatestHistory();
      }
      return;
    }
    if (message === 'assistant:disable') {
      orbRemoved = true;
      authCheckId += 1;
      stopBoardAnimation();
      cancelStream();
      cancelHistory();
      host.remove();
    }
    if (message === 'assistant:toggle-dialogue') toggleDialogue();
  });
}
