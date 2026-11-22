import { captureOptions, pageContexts, webPages } from '../../../capture/context-menu.js';

function reportError(): boolean {
  const error = chrome.runtime.lastError;
  if (!error) return false;
  console.error('Could not register FOGG context menus.', error.message);
  return true;
}

export function registerContextMenus(enabled = false): void {
  const menus = chrome.contextMenus;
  menus.removeAll(() => {
    if (reportError()) return;
    for (const option of captureOptions) {
      menus.create({
        id: `fogg-${option.id}`,
        title: option.title,
        contexts: [...(option.contexts ?? pageContexts)],
        documentUrlPatterns: [...(option.documentUrlPatterns ?? webPages)],
        enabled,
      }, reportError);
    }
  });
}

export function setContextMenusEnabled(enabled: boolean): void {
  for (const option of captureOptions) {
    chrome.contextMenus.update(`fogg-${option.id}`, { enabled }, () => {
      reportError();
    });
  }
}

export function onCaptureClick(listener: (info: chrome.contextMenus.OnClickData, tab?: chrome.tabs.Tab) => void): void {
  chrome.contextMenus.onClicked.addListener(listener);
}
