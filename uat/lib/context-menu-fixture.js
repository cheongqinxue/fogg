// Expose native menu selection to Playwright in the isolated extension build.
// The selected item still runs through the extension's registered listener.
(() => {
  const event = chrome.contextMenus.onClicked;
  const addListener = event.addListener.bind(event);
  const listeners = [];
  event.addListener = (listener) => {
    listeners.push(listener);
    addListener(listener);
  };
  globalThis.uatSelectCaptureMenu = async (pageUrl, menuItemId, linkUrl) => {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab?.url !== pageUrl || !listeners.length) throw new Error("Capture menu fixture is not ready");
    for (const listener of listeners) {
      listener({ menuItemId, pageUrl, linkUrl, frameId: 0, editable: false }, tab);
    }
  };
})();
