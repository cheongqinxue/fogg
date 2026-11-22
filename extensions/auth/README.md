# Shared sign-in plan

## User experience

Sign in once per browser profile. If the website already has an active FOGG session, connecting the extension reuses it without asking for credentials. If the user starts in the extension, **Sign in to FOGG** opens the FOGG website in the browser's authorization flow. Signing in there also signs in the web app in that profile. Verify access to the first-party cookie in both directions on each target. Each browser profile establishes its own session.

An active session survives closing and reopening the browser. After 72 hours without meaningful activity in either client, the next action requires sign-in. Signing out from either client revokes both credentials for that session. The other client reflects sign-out on its next request.

## Server and web app

1. Extend the existing Postgres session store to track a shared session, its last meaningful activity, and revocation. Associate extension credentials with that session. Store hashes of opaque credentials and authorization codes. Develop the schema in `agent/src/backend/migrations/0001_baseline.sql`.
2. Replace the web client's `sessionStorage` bearer with a persistent first-party `HttpOnly` cookie. Use `Secure` in deployed environments and protect cookie-authenticated writes against CSRF. Serve the auth flow on the same first-party origin as the web app so it can establish and reuse the cookie.
3. Add an authorization and code exchange flow for the extension. Allowlist exact callback URLs per browser and build, bind each short-lived, single-use code to its client, redirect, and PKCE challenge, and require the original verifier to redeem it. Keep extension API scopes limited to the Ideas operations it needs.
4. Enforce the idle deadline at authorization, API access, and renewal. Renew the web cookie as needed to keep it compatible with the rolling deadline. Explicit web use and extension actions such as saving an idea advance activity. Startup probes, background polling, and credential refresh do not extend it.
5. Issue short-lived extension access tokens and rotate the refresh credential on renewal. Make rotation atomic and revoke the affected credential family on confirmed reuse. Define concurrent refresh and retry behavior before implementation so a lost response or a popup opening alongside the background worker has predictable recovery.

## Extension

The shared authorization module creates and checks request state, prepares PKCE, and exchanges the code through the FOGG API client. The Chrome adapter opens the authorization route in a regular browser tab so the web cookie is stored in the same profile as ordinary FOGG tabs. The page returns the one-use callback through origin-restricted external messaging; it must not use `chrome.identity.launchWebAuthFlow`, whose webview storage partition is separate from normal tab cookies. The shared session module keeps access tokens in memory and stores refresh credentials through the adapter in persistent storage limited to trusted extension contexts. Coordinate renewal in the background entry point so the popup and capture handlers use one refresh at a time.

## Delivery and acceptance

1. Update server sessions and the web client together. Verify normal web sign-in, browser restart, inactivity expiry, and sign-out.
2. Wire the shared auth modules to Chrome. Test web-first and extension-first sign-in, a returning user, sign-out in both directions, idle expiry, and parallel credential renewal. Include callback rejection for mismatched state, redirect or PKCE, and reuse of a redeemed code.
3. Add Firefox and Edge target adapters and register their callback URLs. Run the same sign-in checks in each browser before packaging.
