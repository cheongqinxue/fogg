# FOGG browser frontend (Svelte)

This is FOGG's browser frontend, built with SvelteKit as a static SPA.

Shared chat and mascot presentation sources live in [`frontend/shared`](../shared/README.md); the web app imports these canonical resources.

Requires Node.js 20+ and npm.

Chat streams can include `evaluation_progress` events with a wave ID, phase and status, and `evaluation_comment` events with a wave ID and display-safe comment. Progress appears alongside tool activity; comments appear above the composer for two seconds. Internal evaluation details and failures are not displayed.

The clear button and `/clear` open a confirmation slider. Completing it deletes the user's conversation via `DELETE /v1/users/{account_id}/messages`; the saved map layout is retained. Map movement is persisted through the layout sync API.

## Run locally

```bash
cd frontend/svelte
npm install
npm run dev
```

The default development port is `8081`. Browser requests use the same-origin `/api` path. Vite proxies `/api/*` to `AGENT_API_BASE_URL` from the repo root `.env` (default `http://127.0.0.1:18080`) and strips the `/api` prefix. `npm run preview` uses the same proxy.

Sign in or create an account to access the app. The browser stores no bearer token: login sets a host-only HttpOnly session cookie, and reload restores the account through `GET /api/v1/auth/session`. Protected API requests send that same-origin cookie; a 401 clears the in-memory account and returns the UI to sign-in. Sign-out revokes the session and clears the cookie. Google sign-in is not yet available.

While signed in, message history refreshes from the existing history endpoint every five seconds. Polling pauses while the page is hidden and refreshes immediately when it becomes visible. It merges by stable message ID and follows older cursors until it overlaps known history, so hidden archive rows do not truncate catch-up. After a successful streamed turn, an immediate refresh replaces that turn’s temporary local bubbles with the committed archive rows; partial or failed local output remains visible.

For deployment, configure the web origin to reverse-proxy `/api/*` to the agent's `/v1/*` routes, removing the `/api` prefix. This keeps the session cookie first-party and avoids credentialed cross-origin requests. The agent validates the configured web `Origin` on cookie-authenticated writes; deployed sites must use HTTPS. For phone testing over LAN, open the Svelte dev server at the development computer's LAN address; the browser still calls that same origin's `/api` proxy, so no separate API URL or CORS allowance is needed.

The `/auth/extension` route preserves the extension's `client_id`, registered `redirect_uri`, `state`, and PKCE challenge while the user signs in. It follows only the `redirect_url` returned by the backend authorization endpoint; it never trusts a redirect URL from the browser query.

## Build

```bash
npm run check
npm run build
npm run preview
```

This is a SvelteKit static SPA (`ssr = false`) with no server-side rendering. Static builds include an `index.html` fallback for client-side routing. The map uses Leaflet with OSM tiles; route and place overlays can be added through layers without coupling them to chat updates.

Type `/tools` in the composer to inspect tool status, enable or disable configured tools, and provide provider credentials. Tools are grouped by credential pathway: Google Maps, Web Search (`web_search` and `web_extract`), and Local tools. Each group can be toggled together, with individual tool controls inside the group. Credential fields show whether a key is configured but never return its saved value. Provider credentials can be shared by several tools.
