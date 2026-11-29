import type { PopupAction, AuthReply } from '../../../auth/messages.js';
import type { AuthorizationBrowser, CredentialStore } from '../../../platform/adapter.js';

export const authorizationBrowser: AuthorizationBrowser = {
  getRedirectUrl: () => chrome.identity.getRedirectURL('fogg-auth'),
  launchAuthorization: async (url) => {
    const authorizationUrl = new URL(url);
    const flowId = authorizationUrl.searchParams.get('flow_id');
    if (!flowId) throw new Error('Missing sign-in transaction.');
    const key = `fogg.auth.callback.${flowId}`;
    await chrome.storage.session.remove(key);
    const tab = await chrome.tabs.create({ url, active: true });
    const deadline = Date.now() + 5 * 60_000;
    try {
      while (Date.now() < deadline) {
        const result = await chrome.storage.session.get(key);
        const callback = result[key];
        if (typeof callback === 'string' && callback) return callback;
        await new Promise((resolve) => setTimeout(resolve, 300));
      }
      throw new Error('Sign-in timed out.');
    } finally {
      await chrome.storage.session.remove(key);
      if (typeof tab.id === 'number') await chrome.tabs.remove(tab.id).catch(() => undefined);
    }
  },
};

export function createCredentialStore(scope: string): CredentialStore {
  const key = `fogg.auth.${scope}`;
  const storage = chrome.storage.local;
  const restrictAccess = storage.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' });

  return {
    async read() {
      await restrictAccess;
      const credential: unknown = (await storage.get(key))[key];
      if (
        typeof credential === 'object' && credential !== null &&
        'token' in credential && typeof credential.token === 'string' && credential.token
      ) {
        const rotationPending = 'rotationPending' in credential && credential.rotationPending;
        return rotationPending ? { token: credential.token, rotationPending: true } :
          { token: credential.token };
      }
      return undefined;
    },
    async write(credential) {
      await restrictAccess;
      await storage.set({ [key]: credential });
    },
    async clear() {
      await restrictAccess;
      await storage.remove(key);
    },
  };
}

export function requestAuth(action: PopupAction): Promise<AuthReply> {
  return chrome.runtime.sendMessage(action);
}

export async function readFrameContext(tabId: number, frameId: number, mediaUrl?: string, linkUrl?: string) {
  const extract = async (targetFrame: number) => {
    const [{ result }] = await chrome.scripting.executeScript({
      target: { tabId, frameIds: [targetFrame] },
      func: extractFrameContext,
      args: [mediaUrl ?? null, linkUrl ?? null],
    });
    if (!result) throw new Error('No frame result');
    return result;
  };
  try {
    return await extract(frameId);
  } catch (error) {
    if (frameId !== 0) {
      try {
        return await extract(0);
      } catch (fallbackError) {
        console.warn('FOGG could not read capture context from the clicked or top frame.', safeBrowserError(fallbackError));
      }
    } else {
      console.warn('FOGG could not read capture context from the top frame.', safeBrowserError(error));
    }
    throw new Error('Could not read page context. The page may block extension access.');
  }
}

function safeBrowserError(error: unknown): string {
  if (!(error instanceof Error)) return 'Unknown browser error';
  return error.message.slice(0, 160).replace(/https?:\/\/\S+/g, '[URL]');
}

export function extractFrameContext(selectedMediaUrl?: string | null, selectedLinkUrl?: string | null) {
      const tidy = (value: string | null | undefined, max = 2000) => (value ?? '').replace(/\s+/g, ' ').trim().slice(0, max);
      const selected = selectedMediaUrl
        ? [...document.images, ...document.querySelectorAll('video')].find((node) => node instanceof HTMLImageElement ? node.currentSrc === selectedMediaUrl || node.src === selectedMediaUrl : node.currentSrc === selectedMediaUrl || node.src === selectedMediaUrl)
        : undefined;
      const clean = (node: Element) => {
        const clone = node.cloneNode(true) as HTMLElement;
        clone.querySelectorAll('script,style,noscript,iframe,form,input,button,select,textarea,[hidden],[aria-hidden="true"],[style*="display:none"],[style*="visibility:hidden"],nav,footer,aside').forEach((item) => item.remove());
        if (selected && clone.contains(selected)) {
          const selectedClone = clone.querySelector('img,video');
          if (selectedClone) {
            selectedClone.setAttribute('data-fogg-selected', 'true');
            if (selectedMediaUrl) selectedClone.setAttribute('src', selectedMediaUrl);
          }
        }
        return clone;
      };
      const root = selected
        ? selected.closest('figure') ?? selected.parentElement ?? selected
        : document.querySelector<HTMLElement>('main, article, [role="main"]') ?? document.body;
      const pieces: Element[] = [];
      if (selected) {
        pieces.push(root);
        let previous = root.previousElementSibling;
        let next = root.nextElementSibling;
        while ((previous || next) && pieces.length < 9) {
          if (previous) {
            pieces.push(previous);
            previous = previous.previousElementSibling;
          }
          if (next && pieces.length < 9) {
            pieces.push(next);
            next = next.nextElementSibling;
          }
        }
      } else {
        pieces.push(root);
      }
      const heading = document.querySelector('h1');
      const headingIsNearby = heading && (root.contains(heading) || root.parentElement?.contains(heading));
      if (headingIsNearby && !pieces.some((piece) => piece.contains(heading))) pieces.push(heading);
      let pageContextHtml = '';
      for (const piece of pieces) {
        const html = clean(piece).outerHTML;
        if (pageContextHtml.length + html.length > 30000) break;
        pageContextHtml += html;
      }
      const metadata: Record<string, string> = {};
      const alt = selected instanceof HTMLImageElement ? tidy(selected.alt) : '';
      const title = selected instanceof HTMLElement ? tidy(selected.title) : '';
      const description = tidy(document.querySelector<HTMLMetaElement>('meta[name="description"]')?.content);
      const caption = tidy(selected?.closest('figure')?.querySelector('figcaption')?.textContent);
      if (alt) metadata.alt = alt;
      if (title) metadata.title = title;
      if (description) metadata.description = description;
      if (caption) metadata.caption = caption;
      if (selectedLinkUrl) metadata.link_url = selectedLinkUrl;
      if (selected && !pageContextHtml.includes(selected.tagName.toLowerCase())) {
        pageContextHtml = clean(root).outerHTML.slice(0, 30000);
      }
      return { pageUrl: location.href, pageTitle: tidy(document.title, 500), mediaUrl: selectedMediaUrl ?? undefined, linkUrl: selectedLinkUrl ?? undefined, metadata, pageContextHtml };
}
