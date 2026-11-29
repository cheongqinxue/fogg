# FOGG for Chrome

## Standalone menu preview

This offline build previews the FOGG right-click menu. Selecting a menu item has no effect.

From the repository root, with Node.js 20 or newer:

```sh
npm --prefix extensions ci
npm --prefix extensions run build
```

Load `extensions/chrome/dist` from `chrome://extensions` with Developer mode enabled.

## Auth-enabled local build

Configure the first-party web origin, API origin, and public extension client ID as needed:

```sh
FOGG_WEB_ORIGIN=http://127.0.0.1:8081 \
FOGG_API_ORIGIN=http://127.0.0.1:18080 \
FOGG_EXTENSION_CLIENT_ID=fogg-chrome \
npm --prefix extensions run build:auth
```

Load `extensions/chrome/dist-auth` as an unpacked extension. This build opens the FOGG web authorization page in a regular browser tab from the toolbar popup. This keeps the website's HttpOnly session cookie in the normal browser profile; the page returns the one-use authorization code to the extension through origin-restricted external messaging. Its context menu entries stay disabled until session renewal succeeds. Sign-in and sign-out in the popup update the menu state. Context-menu saves submit the selected item and its current page context to `POST /v1/ideas`.

The auth build requests access to all HTTP and HTTPS pages so the in-page orb can appear on any site. The orb is visible by default regardless of sign-in; **Show FOGG assistant on web pages** in the popup can hide or show it at any time. Clicking it while signed out opens a dialogue with a sign-in link that launches the FOGG authorization flow. Signing out leaves the orb visible and changes the dialogue back to its sign-in prompt. The standalone preview keeps its narrower permissions.

The auth build draws the split-flap mascot directly in extension-owned HTML and CSS from the shared `frontend/shared/mascot/split-flap.ts` module. Chat bubbles and notification rows use the canonical `frontend/shared/chat/presentation.css` stylesheet, injected into the extension's shadow root at build time. These shared files are bundled into `dist-auth`; the extension does not load them from the web app at runtime. The mascot uses no remote assets, image requests, or animation runtime. Each tile cycles through letters and digits toward its fixed label on hover; the second row starts shortly after the first row begins, and the orange indicator pulses while the assistant is visible. The board occupies about 240 × 139 CSS pixels in the lower-right corner; clicking it still opens the existing dialogue.

To adjust the shared mascot, edit the board markup, dimensions, tile styling, or flip timing in `frontend/shared/mascot/split-flap.ts`. To adjust shared bubble and notification presentation, edit `frontend/shared/chat/presentation.css`. Then rebuild the auth extension:

```sh
npm --prefix extensions run build:auth
```

Click the orb or press **Ctrl+Shift+.** on Windows/Linux or **Command+Shift+.** on macOS to open or close its dialogue. It loads saved conversation history from `GET /v1/extension/chat/messages`, refreshes it every five seconds while the signed-in dialogue is open on a visible page, and streams new messages from `POST /v1/extension/chat/stream`. Polling pauses when the dialogue closes, the page is hidden, the user signs out, or the assistant is disabled; it refreshes immediately when the page becomes visible again. The service worker attaches the extension access token and relays events to the page UI. **Ctrl+Enter** sends, while Enter inserts a new line. Closing the dialogue cancels the active stream. A 401 prompts you to sign in again from the toolbar popup. Chrome may reserve shortcuts for browser or operating-system actions; customize the binding at `chrome://extensions/shortcuts` if it conflicts.

Use the dialogue’s **Capture** button or enter exactly `/capture` to take a visible-tab screenshot. The extension hides its orb, verifies that the originating HTTP(S) tab is still active in the same window, previews the PNG locally, and uploads its raw bytes to `POST /v1/extension/captures`. The PNG is limited to 10 MiB. Chrome’s `captureVisibleTab` requires `<all_urls>` or an active `activeTab` grant; this build does not add `<all_urls>` or another permission. Click the FOGG toolbar action on the target page or open the dialogue with the FOGG extension keyboard shortcut before capturing. Clicking the in-page orb by itself does not grant `activeTab`; if needed, the dialogue reports this and asks you to invoke FOGG from the browser.

Chrome generates the OAuth callback from the unpacked extension ID. With the default local extension ID, it is:

`https://<extension-id>.chromiumapp.org/fogg-auth`

Read the concrete ID from `chrome://extensions`, then register that exact callback URL for client `fogg-chrome` in the backend. To keep the ID stable across rebuilds, use Chrome's **Pack extension** once to create a private key, keep that key private, and load the generated `.crx` or unpacked directory with the corresponding stable ID. The callback is bound to that ID.

Default local origins are `http://127.0.0.1:8081` for the web authorization page and `http://127.0.0.1:18080` for the API. Use HTTPS origins for deployed builds.

## Menu behavior

| Where you right-click | Menu entries |
|---|---|
| Ordinary page | Save current page |
| Link, image, or HTML video | Save current page and the corresponding clicked-item option |
| YouTube watch, Shorts, live, or embed page | Save YouTube video in addition to applicable options |
| Google Maps place details on `google.com` or `google.com.sg`, with `/maps/place/` in the URL | Save Google Maps place in addition to applicable options |

Chrome automatically groups multiple entries from one extension under a parent item. On sites with a custom context menu, right-click elsewhere on the page to open Chrome's native menu.

Before sharing a build, run `npm --prefix extensions run check` and `npm --prefix extensions test`. See [menu test cases](tests/README.md).
