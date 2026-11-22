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

Load `extensions/chrome/dist-auth` as an unpacked extension. This build opens the FOGG web authorization page in a regular browser tab from the toolbar popup. This keeps the website's HttpOnly session cookie in the normal browser profile; the page returns the one-use authorization code to the extension through origin-restricted external messaging. Its context menu entries stay disabled until session renewal succeeds. Sign-in and sign-out in the popup update the menu state. It does not yet save ideas when a menu item is selected.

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
