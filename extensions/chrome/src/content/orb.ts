import { isCaptureCommand, shouldSubmitOnShortcut, toggledDialogueState } from '../../../ui/orb/dialogue.js';
import { isFrontendOrigin } from '../../../assistant/state.js';
import { canPollHistory, historyAppendDelta, historyPagesOverlap, historyPrependDelta } from '../../../ui/orb/history-sync.js';
import { splitFlapMarkup, splitFlapStyles, startSplitFlap } from '../../../../frontend/shared/mascot/split-flap.js';
import { renderIdeaCaptureNotification } from '../../../../frontend/shared/chat/idea-notification.js';
import { chatNotificationIdeaId, isChatHistoryPage, isChatNotificationMessage, isRenderableChatMessage, type ChatHistoryMessage, type ChatHistoryPage } from '../../../api/client.js';
import type { AuthReply } from '../../../auth/messages.js';
import { isHttpUrl, isSavedIdeaPreview, type SavedIdeaPreview } from '../../../capture/saved-idea.js';
import { resolveImageHoverTarget, type ImageHoverTarget } from '../../../capture/image-hover-target.js';
import { ideaPromptPrefix, ideaTypeLabel } from '../../../ui/orb/idea-acknowledgement.js';

declare const CHAT_PRESENTATION_CSS: string;
declare const WEB_ORIGIN: string;

const elementId = 'fogg-mechanical-orb';
const HISTORY_POLL_INTERVAL_MS = 5_000;

if (!isFrontendOrigin(window.location.href, WEB_ORIGIN) && !document.getElementById(elementId)) {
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
      ${CHAT_PRESENTATION_CSS}
      .image-hover-frame { position:fixed; z-index:2147483647; box-sizing:border-box; border:2px solid #48b3a4; border-radius:5px; box-shadow:0 0 0 2px #fff9,0 3px 12px #092d3540; pointer-events:none; }
      .image-hover-frame[hidden] { display:none; }
      .image-hover-save { position:absolute; top:6px; right:6px; min-height:30px; padding:6px 10px; border:1px solid #fff9; border-radius:7px; color:#fff; background:#176e70; box-shadow:0 2px 8px #0005; font:600 12px/1 system-ui,sans-serif; white-space:nowrap; cursor:pointer; pointer-events:auto; }
      .image-hover-save:disabled { opacity:.78; cursor:wait; }
      .idea-ack { position:absolute; right:0; bottom:calc(100% + 10px); z-index:2; display:grid; grid-template-columns:minmax(0,1fr) 30px; width:min(320px,calc(100vw - 32px)); min-height:74px; overflow:hidden; border:1px solid #c6e2df; border-radius:12px; background:#fff; color:#163b43; box-shadow:0 10px 28px #092d3540; opacity:0; transform:translateY(14px) scale(.98); visibility:hidden; pointer-events:none; transition:opacity .24s ease,transform .28s cubic-bezier(.2,.75,.25,1),visibility .24s linear; font:13px/1.35 system-ui,sans-serif; }
      .idea-ack.open { opacity:1; transform:translateY(0) scale(1); visibility:visible; pointer-events:auto; }
      .idea-ack[hidden] { display:none; }
      .idea-ack-open { display:flex; align-items:center; gap:11px; min-width:0; padding:12px 4px 12px 12px; border:0; background:transparent; color:inherit; text-align:left; font:inherit; cursor:pointer; }
      .idea-ack-thumb { display:grid; flex:0 0 48px; place-items:center; width:48px; height:48px; overflow:hidden; border-radius:8px; background:#edf5f3; color:#507375; font-size:10px; text-transform:uppercase; }
      .idea-ack-thumb[hidden] { display:none; }
      .idea-ack-thumb img { width:100%; height:100%; object-fit:cover; }
      .idea-ack-thumb::after { content:attr(data-kind); }
      .idea-ack-thumb.has-image::after { display:none; }
      .idea-ack-copy { display:grid; min-width:0; gap:2px; }
      .idea-ack-label { color:#247b77; font-size:9px; font-weight:750; letter-spacing:.09em; }
      .idea-ack-title,.idea-ack-source { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
      .idea-ack-title { font-size:13px; font-weight:650; }
      .idea-ack-source { color:#668087; font-size:10px; }
      .idea-ack-dismiss { align-self:start; justify-self:center; width:28px; height:28px; margin:5px 4px 0 0; padding:0; border:0; border-radius:50%; background:transparent; color:#668087; font:18px/1 system-ui,sans-serif; cursor:pointer; }
      .dialogue { position:absolute; right:0; bottom:calc(100% + 12px); width:min(360px,calc(100vw - 24px)); height:min(480px,calc(100vh - 180px)); min-height:260px; box-sizing:border-box; overflow:hidden; border:1px solid #c6e2df; border-radius:14px; background:#f9fffe; color:#163b43; box-shadow:0 12px 35px #092d3540; font:14px/1.45 system-ui,sans-serif; display:flex; flex-direction:column; opacity:0; visibility:hidden; transform:translateY(8px); pointer-events:none; transition:opacity .22s ease,transform .22s ease,visibility .22s linear; }
      .dialogue.open { opacity:1; visibility:visible; transform:translateY(0); pointer-events:auto; }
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
      .messages > .ta-message { width:fit-content; max-width:86%; margin:0 0 10px; padding:9px 11px; }
      .messages > .ta-message.user { margin-left:auto; }
      .messages > .ta-message.assistant { margin-right:auto; }
      .messages > .ta-message.notification { width:auto; max-width:90%; margin:8px auto; padding:6px 11px; }
      .ta-idea-notification-local { cursor:pointer; }
      .ta-idea-notification-local:focus-visible { outline:2px solid #438b70; outline-offset:2px; }
      .chat-content form { flex:0 0 auto; padding:11px 12px 12px; border-top:1px solid #dce9e7; background:#fff; }
      .idea-reply-preview { display:grid; grid-template-columns:42px minmax(0,1fr) 28px; align-items:center; gap:9px; margin-bottom:9px; padding:7px; border-left:3px solid #267b79; border-radius:7px; background:#edf7f5; }
      .idea-reply-preview[hidden] { display:none; }
      .idea-reply-thumb { width:42px; height:42px; overflow:hidden; border-radius:5px; background:#dce9e7; }
      .idea-reply-thumb[hidden] { display:none; }
      .idea-reply-thumb img { width:100%; height:100%; object-fit:cover; }
      .idea-reply-thumb::after { content:attr(data-kind); display:grid; width:100%; height:100%; place-items:center; color:#507375; font-size:8px; text-transform:uppercase; }
      .idea-reply-thumb.has-image::after { display:none; }
      .idea-reply-copy { display:grid; min-width:0; gap:2px; }
      .idea-reply-copy small { color:#247b77; font-size:9px; font-weight:700; letter-spacing:.05em; text-transform:uppercase; }
      .idea-reply-copy strong,.idea-reply-copy span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
      .idea-reply-copy strong { font-size:11px; }
      .idea-reply-copy span { color:#668087; font-size:9px; }
      .idea-reply-clear { justify-self:end; padding:2px 6px !important; border:0 !important; background:transparent !important; font-size:16px !important; }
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
      @media (prefers-reduced-motion:reduce) { .dialogue { transition:none; } }
      @media (prefers-reduced-motion:reduce) { .idea-ack { transition:none; } }
    </style>
    <div class="idea-ack" role="status" aria-live="polite" hidden>
      <button class="idea-ack-open" type="button" aria-label="Open chat about this saved idea">
        <span class="idea-ack-thumb" hidden><img alt="" hidden></span>
        <span class="idea-ack-copy"><span class="idea-ack-label">NEW IDEA CAPTURED</span><strong class="idea-ack-title"></strong><span class="idea-ack-source"></span></span>
      </button>
      <button class="idea-ack-dismiss" type="button" aria-label="Dismiss idea notification">×</button>
    </div>
    <div class="image-hover-frame" hidden aria-hidden="true"><button class="image-hover-save" type="button">Save idea</button></div>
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
        <form><div class="idea-reply-preview" hidden><span class="idea-reply-thumb" hidden><img alt="" hidden></span><span class="idea-reply-copy"><small>Replying to saved idea</small><strong></strong><span></span></span><button class="idea-reply-clear" type="button" aria-label="Clear idea preview">×</button></div><textarea aria-label="Message Travel Agent" placeholder="Message…"></textarea><p class="shortcut">Ctrl+Enter to send · Enter for a new line</p><div class="actions"><span class="status" role="status"></span><button class="capture-button" type="button">Capture</button><button type="submit">Send</button></div></form>
      </div>
    </section>
  `;
  document.documentElement.append(host);
  const ideaAck = shadow.querySelector<HTMLElement>('.idea-ack')!;
  const ideaAckOpen = shadow.querySelector<HTMLButtonElement>('.idea-ack-open')!;
  const ideaAckDismiss = shadow.querySelector<HTMLButtonElement>('.idea-ack-dismiss')!;
  const ideaAckThumb = shadow.querySelector<HTMLElement>('.idea-ack-thumb')!;
  const ideaAckImage = shadow.querySelector<HTMLImageElement>('.idea-ack-thumb img')!;
  const ideaAckTitle = shadow.querySelector<HTMLElement>('.idea-ack-title')!;
  const ideaAckSource = shadow.querySelector<HTMLElement>('.idea-ack-source')!;
  const localIdeaCards = new Map<string, HTMLElement>();
  const imageHoverFrame = shadow.querySelector<HTMLElement>('.image-hover-frame')!;
  const imageHoverSave = shadow.querySelector<HTMLButtonElement>('.image-hover-save')!;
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
  const sendButton = shadow.querySelector<HTMLButtonElement>('form button[type="submit"]')!;
  const captureButton = shadow.querySelector<HTMLButtonElement>('.capture-button')!;
  const capturePreview = shadow.querySelector<HTMLElement>('.capture-preview')!;
  const captureImage = shadow.querySelector<HTMLImageElement>('.capture-preview img')!;
  const captureCaption = shadow.querySelector<HTMLElement>('.capture-preview figcaption')!;
  const ideaReplyPreview = shadow.querySelector<HTMLElement>('.idea-reply-preview')!;
  const ideaReplyThumb = shadow.querySelector<HTMLElement>('.idea-reply-thumb')!;
  const ideaReplyImage = shadow.querySelector<HTMLImageElement>('.idea-reply-thumb img')!;
  const ideaReplyTitle = shadow.querySelector<HTMLElement>('.idea-reply-copy strong')!;
  const ideaReplySource = shadow.querySelector<HTMLElement>('.idea-reply-copy span')!;
  const status = shadow.querySelector<HTMLElement>('.status')!;
  const historyStatus = shadow.querySelector<HTMLElement>('.history-status')!;
  const olderButton = shadow.querySelector<HTMLButtonElement>('.older')!;
  let dialogueOpen = false;
  let dialogueFocused = false;
  let acknowledgedIdea: SavedIdeaPreview | undefined;
  let hoveredImage: HTMLImageElement | undefined;
  let hoveredImageFocus: HTMLElement | undefined;
  let hoveredLinkUrl: string | undefined;
  let imageSaveBusy = false;
  let hideIdeaAcknowledgementTimer: ReturnType<typeof setTimeout> | undefined;
  let ideaAcknowledgementAnimation = 0;
  let inactivityTimer: ReturnType<typeof setTimeout> | undefined;
  let hideDialogueTimer: ReturnType<typeof setTimeout> | undefined;
  let port: chrome.runtime.Port | undefined;
  let activeRequest: string | undefined;
  let historyPort: chrome.runtime.Port | undefined;
  let historyRequestId: string | undefined;
  let historyLoadId = 0;
  let historyInProgress = false;
  let historyPollTimer: ReturnType<typeof setTimeout> | undefined;
  let rejectHistoryRequest: (() => void) | undefined;
  let knownHistoryIds = new Set<string>();
  let completedLocalTurnIds = new Set<string>();
  let historyHasLoaded = false;
  let olderCursor: string | undefined;
  let hasOlder = false;
  let captureInProgress = false;
  let authSignedIn: boolean | undefined;
  let authAccountId: string | undefined;
  let authCheckId = 0;

  const setStatus = (text: string, error = false) => {
    status.textContent = text;
    status.classList.toggle('error', error);
  };
  const ideaTitle = (idea: SavedIdeaPreview) =>
    idea.enrichment.location_name || idea.page_title || new URL(idea.source_url).hostname;
  const ideaSourceLabel = (idea: SavedIdeaPreview) => {
    const url = new URL(idea.page_url || idea.source_url);
    return `${url.hostname}${url.pathname === '/' ? '' : url.pathname}`;
  };
  const setIdeaThumbnail = (container: HTMLElement, image: HTMLImageElement, idea: SavedIdeaPreview) => {
    container.dataset.kind = ideaTypeLabel(idea.kind);
    container.hidden = false;
    const imageUrl = idea.kind === 'image' && idea.media_url && isHttpUrl(idea.media_url)
      ? idea.media_url
      : undefined;
    image.hidden = !imageUrl;
    container.classList.toggle('has-image', Boolean(imageUrl));
    if (imageUrl) {
      image.alt = ideaTitle(idea);
      image.referrerPolicy = 'no-referrer';
      image.src = imageUrl;
    } else {
      image.removeAttribute('src');
    }
  };
  const hideIdeaAcknowledgement = () => {
    acknowledgedIdea = undefined;
    const animation = ++ideaAcknowledgementAnimation;
    ideaAck.classList.remove('open');
    if (hideIdeaAcknowledgementTimer) clearTimeout(hideIdeaAcknowledgementTimer);
    hideIdeaAcknowledgementTimer = setTimeout(() => {
      if (animation === ideaAcknowledgementAnimation && !ideaAck.classList.contains('open')) ideaAck.hidden = true;
      hideIdeaAcknowledgementTimer = undefined;
    }, 300);
  };
  const presentIdeaAcknowledgement = (idea: SavedIdeaPreview) => {
    const animation = ++ideaAcknowledgementAnimation;
    acknowledgedIdea = idea;
    ideaAckTitle.textContent = ideaTitle(idea);
    ideaAckSource.textContent = ideaSourceLabel(idea);
    setIdeaThumbnail(ideaAckThumb, ideaAckImage, idea);
    ideaAck.hidden = false;
    if (hideIdeaAcknowledgementTimer) clearTimeout(hideIdeaAcknowledgementTimer);
    hideIdeaAcknowledgementTimer = undefined;
    requestAnimationFrame(() => {
      if (animation === ideaAcknowledgementAnimation) ideaAck.classList.add('open');
    });
  };
  const setIdeaReplyPreview = (idea: SavedIdeaPreview | undefined) => {
    if (!idea) {
      delete dialogue.dataset.ideaId;
      delete ideaReplyPreview.dataset.ideaId;
      ideaReplyPreview.hidden = true;
      ideaReplyThumb.hidden = true;
      ideaReplyImage.removeAttribute('src');
      return;
    }
    dialogue.dataset.ideaId = idea.idea_id;
    ideaReplyPreview.dataset.ideaId = idea.idea_id;
    ideaReplyTitle.textContent = ideaTitle(idea);
    ideaReplySource.textContent = ideaSourceLabel(idea);
    setIdeaThumbnail(ideaReplyThumb, ideaReplyImage, idea);
    ideaReplyPreview.hidden = false;
  };
  const hideImageHover = () => {
    hoveredImage = undefined;
    hoveredImageFocus = undefined;
    hoveredLinkUrl = undefined;
    imageHoverFrame.hidden = true;
    imageHoverSave.disabled = false;
    imageHoverSave.textContent = 'Save idea';
    imageSaveBusy = false;
  };
  const positionImageHover = () => {
    if (!hoveredImage?.isConnected || !hoveredImageFocus?.isConnected) {
      hideImageHover();
      return;
    }
    const rect = hoveredImageFocus.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1 || rect.right <= 0 || rect.bottom <= 0 ||
        rect.left >= window.innerWidth || rect.top >= window.innerHeight) {
      imageHoverFrame.hidden = true;
      return;
    }
    const left = Math.max(0, rect.left);
    const top = Math.max(0, rect.top);
    imageHoverFrame.style.left = `${left}px`;
    imageHoverFrame.style.top = `${top}px`;
    imageHoverFrame.style.width = `${Math.max(1, Math.min(window.innerWidth, rect.right) - left)}px`;
    imageHoverFrame.style.height = `${Math.max(1, Math.min(window.innerHeight, rect.bottom) - top)}px`;
    imageHoverFrame.hidden = false;
  };
  const showImageHover = (target: ImageHoverTarget) => {
    const { image, focus, link } = target;
    if (authSignedIn !== true || image.closest('a[href^="javascript:"]')) return hideImageHover();
    const mediaUrl = image.currentSrc || image.src;
    const rect = image.getBoundingClientRect();
    if (!isHttpUrl(mediaUrl) || image.naturalWidth < 48 || rect.width < 80 || rect.height < 48) {
      hideImageHover();
      return;
    }
    if (hoveredImageFocus !== focus) {
      hoveredImage = image;
      hoveredImageFocus = focus;
      imageSaveBusy = false;
      imageHoverSave.disabled = false;
      imageHoverSave.textContent = 'Save idea';
      const href = link?.href;
      hoveredLinkUrl = href && isHttpUrl(href) ? href : undefined;
    } else {
      hoveredImage = image;
    }
    positionImageHover();
  };
  const handleDocumentPointerOver = (event: PointerEvent) => {
    const path = event.composedPath();
    // Closed shadow DOM retargets events from the Save button to `host` for
    // document listeners; treating that as a page leave makes the overlay blink.
    if (event.target === host || path.includes(imageHoverFrame)) return;
    const target = resolveImageHoverTarget(event.target);
    if (target) {
      showImageHover(target);
      return;
    }
    hideImageHover();
  };
  const handleImageHoverSave = async (event: MouseEvent) => {
    event.preventDefault();
    event.stopPropagation();
    if (imageSaveBusy || !hoveredImage) return;
    const mediaUrl = hoveredImage.currentSrc || hoveredImage.src;
    if (!isHttpUrl(mediaUrl)) return;
    imageSaveBusy = true;
    imageHoverSave.disabled = true;
    imageHoverSave.textContent = 'Saving…';
    try {
      const result: unknown = await chrome.runtime.sendMessage({
        type: 'assistant:save-hover-item',
        kind: hoveredLinkUrl ? 'link' : 'image',
        media_url: mediaUrl,
        ...(hoveredLinkUrl ? { link_url: hoveredLinkUrl } : {}),
      });
      const saved = typeof result === 'object' && result !== null && 'success' in result && result.success === true;
      imageHoverSave.textContent = saved ? 'Idea saved ✓' : 'Could not save';
      if (saved) window.setTimeout(hideImageHover, 900);
      else window.setTimeout(() => {
        if (hoveredImage) {
          imageSaveBusy = false;
          imageHoverSave.disabled = false;
          imageHoverSave.textContent = 'Save idea';
        }
      }, 1200);
    } catch {
      imageHoverSave.textContent = 'Could not save';
      window.setTimeout(() => {
        if (hoveredImage) {
          imageSaveBusy = false;
          imageHoverSave.disabled = false;
          imageHoverSave.textContent = 'Save idea';
        }
      }, 1200);
    }
  };
  document.addEventListener('pointerover', handleDocumentPointerOver, true);
  window.addEventListener('scroll', positionImageHover, true);
  window.addEventListener('resize', positionImageHover);
  window.addEventListener('blur', hideImageHover);
  imageHoverSave.addEventListener('click', (event) => { void handleImageHoverSave(event); });
  imageHoverSave.addEventListener('pointerdown', (event) => {
    event.preventDefault();
    event.stopPropagation();
  });
  const setAuthView = (signedIn: boolean, accountId?: string) => {
    const accountChanged = signedIn && authAccountId !== undefined && accountId !== undefined && authAccountId !== accountId;
    authSignedIn = signedIn;
    authAccountId = signedIn ? accountId : undefined;
    authRequired.hidden = signedIn;
    chatContent.hidden = !signedIn;
    if (accountChanged || !signedIn) {
      resetHistorySession();
      cancelStream();
    }
    if (!signedIn) {
      hideImageHover();
    } else {
      updateHistoryPolling();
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
      setAuthView(reply.status.signedIn, reply.status.signedIn ? reply.status.accountId : undefined);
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
  const resetInactivityTimer = () => {
    if (inactivityTimer) clearTimeout(inactivityTimer);
    if (!dialogueOpen) return;
    inactivityTimer = setTimeout(() => {
      if (activeRequest || historyInProgress) {
        resetInactivityTimer();
        return;
      }
      closeDialogue(false);
    }, 30_000);
  };
  const closeDialogue = (restoreFocus = true) => {
    if (!dialogueOpen) return;
    dialogueOpen = false;
    dialogueFocused = false;
    if (inactivityTimer) clearTimeout(inactivityTimer);
    inactivityTimer = undefined;
    stopHistoryPolling();
    authCheckId += 1;
    dialogue.classList.remove('open');
    if (hideDialogueTimer) clearTimeout(hideDialogueTimer);
    hideDialogueTimer = setTimeout(() => {
      if (!dialogueOpen) dialogue.hidden = true;
      hideDialogueTimer = undefined;
    }, 230);
    cancelStream();
    cancelHistory();
    if (restoreFocus) orbButton.focus();
  };
  const openDialogue = () => {
    if (dialogueOpen) return;
    dialogueOpen = true;
    if (hideDialogueTimer) clearTimeout(hideDialogueTimer);
    hideDialogueTimer = undefined;
    dialogue.hidden = false;
    requestAnimationFrame(() => {
      if (dialogueOpen) dialogue.classList.add('open');
    });
    resetInactivityTimer();
    void checkAuthView();
    updateHistoryPolling();
  };
  const toggleDialogue = () => {
    if (toggledDialogueState(dialogueOpen)) openDialogue();
    else closeDialogue();
  };
  const openIdeaConversation = (idea: SavedIdeaPreview) => {
    hideIdeaAcknowledgement();
    recordIdeaInHistory(idea);
    setIdeaReplyPreview(idea);
    messageBox.value = ideaPromptPrefix(idea.kind);
    if (dialogueOpen) {
      resetInactivityTimer();
      messageBox.focus();
      messageBox.setSelectionRange(messageBox.value.length, messageBox.value.length);
    } else {
      openDialogue();
    }
  };
  for (const eventName of ['pointerdown', 'pointermove', 'keydown', 'input', 'scroll']) {
    dialogue.addEventListener(eventName, resetInactivityTimer, { passive: true });
  }
  const handleDialogueFocusIn = () => {
    resetInactivityTimer();
    if (!dialogueFocused) {
      dialogueFocused = true;
      updateHistoryPolling(true);
    }
  };
  const handleDialogueFocusOut = (event: FocusEvent) => {
    if (!(event.relatedTarget instanceof Node) || !dialogue.contains(event.relatedTarget)) dialogueFocused = false;
  };
  const handleWindowFocus = () => {
    if (dialogueOpen && dialogue.contains(document.activeElement)) updateHistoryPolling(true);
  };
  dialogue.addEventListener('focusin', handleDialogueFocusIn);
  dialogue.addEventListener('focusout', handleDialogueFocusOut);
  window.addEventListener('focus', handleWindowFocus);
  const handleDocumentPointerDown = (event: PointerEvent) => {
    if (dialogueOpen && !host.contains(event.target as Node)) closeDialogue(false);
  };
  document.addEventListener('pointerdown', handleDocumentPointerDown);
  document.addEventListener('visibilitychange', handleVisibilityChange);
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
  function appendMessage(role: 'user' | 'assistant', localTurnId?: string): HTMLElement {
    const node = document.createElement('p');
    node.className = `ta-message ${role}`;
    if (localTurnId) node.dataset.localTurnId = localTurnId;
    node.setAttribute('aria-label', role === 'user' ? 'You' : 'FOGG');
    messages.append(node);
    messages.scrollTop = messages.scrollHeight;
    return node;
  }
  function makeHistoryMessage(item: ChatHistoryMessage): HTMLElement {
    const notification = isChatNotificationMessage(item);
    if (notification) {
      const additionalKwargs = item.message.data.additional_kwargs;
      if (typeof additionalKwargs === 'object' && additionalKwargs !== null &&
          'lc_source' in additionalKwargs && additionalKwargs.lc_source === 'idea_ingestion' &&
          'lc_data' in additionalKwargs) {
        const template = document.createElement('template');
        template.innerHTML = renderIdeaCaptureNotification(additionalKwargs.lc_data);
        const ideaNotification = template.content.firstElementChild as HTMLElement | null;
        if (ideaNotification) {
          ideaNotification.dataset.historyId = item.id;
          ideaNotification.title = item.timestamp;
          return ideaNotification;
        }
      }
    }
    const node = document.createElement(notification ? 'div' : 'p');
    node.className = notification ? 'ta-message notification' : `ta-message ${item.role} history`;
    node.dataset.historyId = item.id;
    node.setAttribute('aria-label', notification ? 'Notification' : item.role === 'user' ? 'You' : 'FOGG');
    node.textContent = item.text;
    node.title = item.timestamp;
    return node;
  }
  function cancelHistory() {
    historyLoadId++;
    const loadingPort = historyPort;
    const rejectPending = rejectHistoryRequest;
    historyPort = undefined;
    historyRequestId = undefined;
    rejectHistoryRequest = undefined;
    historyInProgress = false;
    rejectPending?.();
    if (loadingPort) loadingPort.disconnect();
  }
  function resetHistorySession() {
    stopHistoryPolling();
    cancelHistory();
    knownHistoryIds = new Set();
    completedLocalTurnIds = new Set();
    localIdeaCards.clear();
    historyHasLoaded = false;
    olderCursor = undefined;
    hasOlder = false;
    olderButton.hidden = true;
    historyStatus.textContent = '';
    messages.replaceChildren();
  }

  function historyPollingAllowed() {
    return canPollHistory({
      dialogueOpen,
      pageVisible: document.visibilityState === 'visible',
      signedIn: authSignedIn === true,
      assistantEnabled: !orbRemoved,
      tornDown: orbRemoved,
    });
  }

  function stopHistoryPolling() {
    if (historyPollTimer) clearTimeout(historyPollTimer);
    historyPollTimer = undefined;
  }

  function scheduleHistoryPoll() {
    stopHistoryPolling();
    if (!historyPollingAllowed()) return;
    historyPollTimer = setTimeout(() => {
      historyPollTimer = undefined;
      void refreshHistory();
    }, HISTORY_POLL_INTERVAL_MS);
  }

  function updateHistoryPolling(refreshNow = false) {
    stopHistoryPolling();
    if (!historyPollingAllowed()) return;
    if (refreshNow) void refreshHistory();
    else scheduleHistoryPoll();
  }

  function handleVisibilityChange() {
    if (document.visibilityState === 'hidden') {
      stopHistoryPolling();
      if (historyInProgress) cancelHistory();
      return;
    }
    if (dialogueOpen && authSignedIn === true) updateHistoryPolling(true);
  }

  async function loadLatestHistory() {
    updateHistoryPolling(true);
  }

  async function loadOlderHistory() {
    if (activeRequest || historyInProgress || !hasOlder || !olderCursor || !historyPollingAllowed()) return;
    const generation = historyLoadId;
    const cursor = olderCursor;
    historyInProgress = true;
    olderButton.disabled = true;
    historyStatus.textContent = 'Loading older messages…';
    try {
      const page = await requestHistoryPage(cursor, generation);
      if (generation !== historyLoadId || !historyPollingAllowed()) return;
      const newMessages = historyPrependDelta(page, knownHistoryIds);
      for (const item of page.messages) knownHistoryIds.add(item.id);
      prependHistoryMessages(newMessages);
      olderCursor = page.next_cursor ?? undefined;
      hasOlder = page.has_more && Boolean(olderCursor);
      olderButton.hidden = !hasOlder;
      historyStatus.textContent = '';
    } catch (error) {
      if (generation === historyLoadId && historyPollingAllowed()) {
        historyStatus.textContent = error instanceof Error && error.message === 'unauthorized'
          ? 'Sign in again from the toolbar to load saved chat.'
          : 'Could not load older chat history.';
      }
    } finally {
      if (generation === historyLoadId) {
        historyInProgress = false;
        olderButton.disabled = false;
        scheduleHistoryPoll();
      }
    }
  }

  async function refreshHistory() {
    if (!historyPollingAllowed()) return;
    if (historyInProgress) return;
    if (activeRequest) {
      scheduleHistoryPoll();
      return;
    }
    const generation = historyLoadId;
    const firstLoad = !historyHasLoaded;
    historyInProgress = true;
    if (firstLoad) historyStatus.textContent = 'Loading saved conversation…';
    try {
      const pages = [];
      let page = await requestHistoryPage(undefined, generation);
      pages.push(page);
      // Walk back through cursor pages if more than the latest page arrived
      // since our last refresh, including hidden system/tool transcript rows.
      while (historyHasLoaded && knownHistoryIds.size > 0 &&
          !historyPagesOverlap(pages, knownHistoryIds) && page.has_more && page.next_cursor) {
        page = await requestHistoryPage(page.next_cursor, generation);
        pages.push(page);
      }
      if (generation !== historyLoadId || !historyPollingAllowed()) return;
      const newestPage = pages[0]!;
      reconcileCompletedLocalTurns();
      if (firstLoad) {
        appendHistoryMessages(newestPage.messages);
        if (newestPage.messages.length === 0 && !messages.querySelector('[data-history-greeting]')) {
          const greeting = document.createElement('p');
          greeting.className = 'ta-message assistant';
          greeting.dataset.historyGreeting = 'true';
          greeting.textContent = 'Hi! What would you like to know?';
          messages.prepend(greeting);
        }
      } else {
        appendHistoryMessages(historyAppendDelta(pages, knownHistoryIds));
      }
      if (firstLoad) {
        olderCursor = newestPage.next_cursor ?? undefined;
        hasOlder = newestPage.has_more && Boolean(olderCursor);
        olderButton.hidden = !hasOlder;
      }
      historyHasLoaded = true;
      historyStatus.textContent = '';
    } catch (error) {
      if (generation === historyLoadId && historyPollingAllowed()) {
        historyStatus.textContent = error instanceof Error && error.message === 'unauthorized'
          ? 'Sign in again from the toolbar to load saved chat.'
          : error instanceof Error && error.message === 'network'
            ? 'Could not connect to load chat history.'
            : 'Could not load saved chat history.';
      }
    } finally {
      if (generation === historyLoadId) {
        historyInProgress = false;
        scheduleHistoryPoll();
      }
    }
  }

  function requestHistoryPage(cursor: string | undefined, generation: number): Promise<ChatHistoryPage> {
    const requestId = crypto.randomUUID();
    historyRequestId = requestId;
    let currentPort: chrome.runtime.Port | undefined;
    return new Promise<ChatHistoryPage>((resolve, reject) => {
      let settled = false;
      const timeout = setTimeout(() => finish(undefined, new Error('network')), 25_000);
      const finish = (page?: ChatHistoryPage, error?: Error) => {
        if (settled) return;
        settled = true;
        clearTimeout(timeout);
        if (historyRequestId === requestId) {
          historyRequestId = undefined;
          historyPort = undefined;
          rejectHistoryRequest = undefined;
        }
        try { currentPort?.disconnect(); } catch { /* already disconnected */ }
        resetInactivityTimer();
        if (generation !== historyLoadId) reject(new Error('cancelled'));
        else if (error) reject(error);
        else if (page) resolve(page);
        else reject(new Error('history'));
      };
      rejectHistoryRequest = () => finish(undefined, new Error('cancelled'));
      try {
        currentPort = chrome.runtime.connect({ name: 'fogg-chat' });
        historyPort = currentPort;
        currentPort.onMessage.addListener((raw: unknown) => {
          if (!raw || typeof raw !== 'object' || !('request_id' in raw) || raw.request_id !== requestId || !('type' in raw)) return;
          const reply = raw as Record<string, unknown>;
          if (reply.type === 'working') return;
          if (reply.type === 'history' && isChatHistoryPage(reply.result)) finish(reply.result);
          else if (reply.type === 'error') finish(undefined, new Error(typeof reply.code === 'string' ? reply.code : 'history'));
        });
        currentPort.onDisconnect.addListener(() => finish(undefined, new Error('network')));
        currentPort.postMessage({ type: 'history', request_id: requestId, ...(cursor ? { cursor } : {}) });
      } catch {
        finish(undefined, new Error('network'));
      }
    });
  }

  function appendHistoryMessages(items: ChatHistoryMessage[]) {
    const wasAtBottom = messages.scrollHeight - messages.clientHeight - messages.scrollTop < 32;
    const fragment = document.createDocumentFragment();
    for (const item of items) {
      knownHistoryIds.add(item.id);
      const ideaId = chatNotificationIdeaId(item);
      if (ideaId) {
        localIdeaCards.get(ideaId)?.remove();
        localIdeaCards.delete(ideaId);
      }
      if (!isRenderableChatMessage(item)) continue;
      fragment.append(makeHistoryMessage(item));
    }
    if (fragment.childNodes.length) messages.append(fragment);
    if (wasAtBottom) messages.scrollTop = messages.scrollHeight;
  }

  function reconcileCompletedLocalTurns() {
    if (!completedLocalTurnIds.size) return;
    for (const node of messages.querySelectorAll<HTMLElement>('[data-local-turn-id]')) {
      if (node.dataset.localTurnId && completedLocalTurnIds.has(node.dataset.localTurnId)) node.remove();
    }
    completedLocalTurnIds.clear();
  }

  function recordIdeaInHistory(idea: SavedIdeaPreview) {
    const existing = localIdeaCards.get(idea.idea_id);
    if (existing?.isConnected) return;
    const template = document.createElement('template');
    template.innerHTML = renderIdeaCaptureNotification({
      kind: idea.kind,
      status: 'local',
      source_url: idea.source_url,
      page_url: idea.page_url,
      media_url: idea.media_url,
      page_title: idea.page_title,
    });
    const item = template.content.firstElementChild as HTMLElement | null;
    if (!item) return;
    item.classList.add('ta-idea-notification-local');
    const status = item.querySelector<HTMLElement>('.ta-idea-notification-status');
    if (status) status.textContent = 'This tab only · waiting for history sync';
    item.setAttribute('role', 'button');
    item.setAttribute('aria-label', `Open chat about saved idea: ${ideaTitle(idea)}. This tab only until history sync.`);
    item.tabIndex = 0;
    const activate = () => openIdeaConversation(idea);
    item.addEventListener('click', activate);
    item.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      event.preventDefault();
      activate();
    });
    localIdeaCards.set(idea.idea_id, item);
    messages.append(item);
    messages.scrollTop = messages.scrollHeight;
  }

  function prependHistoryMessages(items: ChatHistoryMessage[]) {
    const oldHeight = messages.scrollHeight;
    const oldTop = messages.scrollTop;
    const fragment = document.createDocumentFragment();
    for (const item of items) {
      knownHistoryIds.add(item.id);
      if (isRenderableChatMessage(item)) fragment.append(makeHistoryMessage(item));
    }
    messages.prepend(fragment);
    messages.scrollTop = oldTop + (messages.scrollHeight - oldHeight);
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
  ideaAckOpen.addEventListener('click', () => {
    if (acknowledgedIdea) openIdeaConversation(acknowledgedIdea);
  });
  ideaAckDismiss.addEventListener('click', hideIdeaAcknowledgement);
  shadow.querySelector<HTMLButtonElement>('.idea-reply-clear')?.addEventListener('click', () => {
    setIdeaReplyPreview(undefined);
  });
  for (const image of [ideaAckImage, ideaReplyImage]) {
    image.addEventListener('error', () => {
      image.hidden = true;
      image.parentElement?.classList.remove('has-image');
    });
  }
  signInLink.addEventListener('click', async (event) => {
    event.preventDefault();
    signInLink.setAttribute('aria-disabled', 'true');
    signInStatus.textContent = 'Opening FOGG sign-in…';
    try {
      const reply: AuthReply = await chrome.runtime.sendMessage('signIn');
      if ('error' in reply) throw new Error(reply.error);
      setAuthView(reply.status.signedIn, reply.status.signedIn ? reply.status.accountId : undefined);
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
  shadow.querySelector('.close')?.addEventListener('click', () => closeDialogue());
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
    const localTurnId = crypto.randomUUID();
    const userMessage = appendMessage('user', localTurnId);
    userMessage.textContent = text;
    const ideaId = dialogue.dataset.ideaId;
    if (ideaId) userMessage.dataset.ideaId = ideaId;
    if (ideaId) setIdeaReplyPreview(undefined);
    const answer = appendMessage('assistant', localTurnId);
    messageBox.value = '';
    sendButton.disabled = true;
    setStatus('Connecting to FOGG…');
    let assistantDone = false;
    let currentPort: chrome.runtime.Port | undefined;
    try {
      currentPort = chrome.runtime.connect({ name: 'fogg-chat' });
      port = currentPort;
      currentPort.onMessage.addListener((raw: unknown) => {
        if (activeRequest !== requestId || !raw || typeof raw !== 'object' || !('request_id' in raw) || raw.request_id !== requestId || !('type' in raw)) return;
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
            assistantDone = true;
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
          if (assistantDone) {
            completedLocalTurnIds.add(localTurnId);
            updateHistoryPolling(true);
          }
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
      resetInactivityTimer();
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
    if (typeof message === 'object' && message !== null && 'type' in message && 'idea' in message &&
        isSavedIdeaPreview(message.idea)) {
      if (message.type === 'assistant:idea-captured') {
        presentIdeaAcknowledgement(message.idea);
        return;
      }
      // Future chat event cards can send the same action to reuse this handoff.
      if (message.type === 'assistant:open-idea') {
        openIdeaConversation(message.idea);
        return;
      }
    }
    if (typeof message === 'object' && message !== null && 'type' in message &&
        message.type === 'assistant:auth-state' && 'signedIn' in message && typeof message.signedIn === 'boolean') {
      authCheckId += 1;
      const changed = authSignedIn !== message.signedIn;
      const nextAccountId = 'accountId' in message && typeof message.accountId === 'string' ? message.accountId : undefined;
      const accountChanged = message.signedIn && authAccountId !== undefined && nextAccountId !== undefined && authAccountId !== nextAccountId;
      setAuthView(message.signedIn, nextAccountId);
      if (changed && message.signedIn && dialogueOpen) {
        messageBox.focus();
        void loadLatestHistory();
      } else if (accountChanged && dialogueOpen) {
        messageBox.focus();
        void loadLatestHistory();
      }
      return;
    }
    if (message === 'assistant:disable') {
      orbRemoved = true;
      if (inactivityTimer) clearTimeout(inactivityTimer);
      stopHistoryPolling();
      if (hideDialogueTimer) clearTimeout(hideDialogueTimer);
      if (hideIdeaAcknowledgementTimer) clearTimeout(hideIdeaAcknowledgementTimer);
      document.removeEventListener('pointerdown', handleDocumentPointerDown);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      dialogue.removeEventListener('focusin', handleDialogueFocusIn);
      dialogue.removeEventListener('focusout', handleDialogueFocusOut);
      window.removeEventListener('focus', handleWindowFocus);
      document.removeEventListener('pointerover', handleDocumentPointerOver, true);
      window.removeEventListener('scroll', positionImageHover, true);
      window.removeEventListener('resize', positionImageHover);
      window.removeEventListener('blur', hideImageHover);
      authCheckId += 1;
      stopBoardAnimation();
      cancelStream();
      cancelHistory();
      host.remove();
    }
    if (message === 'assistant:toggle-dialogue') toggleDialogue();
  });
}
