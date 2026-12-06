# FOGG browser extensions

This document describes the first browser extension workflow. Chrome is the initial implementation target. Firefox and Microsoft Edge are planned targets and should share the capture experience, FOGG API contract, types, and most UI code.

## Purpose

Ideation happens throughout a user's day while they encounter destinations and experiences in articles, videos, images, Google Maps, and other sites. The extension lets the user deliberately collect those references into FOGG, then organize them into possible trips. The extension complements conversation with the agent. It does not try to recreate the user's browsing or discover ideas on their behalf.

## Minimal user journey

1. **Sign in.** Sign in once per browser profile through the FOGG website. The web app and extension stay connected across restarts, with a shared server session and a 72-hour inactivity timeout. See the [sign-in plan](auth/README.md) for connection, renewal, and sign-out behavior.
2. **Capture deliberately.** From a context menu or toolbar action, save the item under the pointer or the current page. The context menu adapts to the clicked item:
   - On a link, offer the link URL and the current page URL.
   - On a YouTube page, offer a video capture with the canonical video URL and available video metadata.
   - On an image, offer image capture with its URL and available page context.
   - On Google Maps, offer a place capture when the page selection can be identified as a place.
   - On other page areas, offer the current page.
3. **Capture without a form.** Store the selected URL, media type, hosting page URL and title, capture time, and available context. For images and videos, capture the relevant surrounding HTML from the hosting page at the time the user selects Save. Preserve the source URL and enough provenance to revisit it. Collect page content only after an explicit capture action.
4. **Save first, enrich in the background.** FOGG saves the original capture to the Ideas inbox before generating a caption or resolving a location. The user can see the idea immediately. If enrichment fails, the saved idea remains available and enrichment can be retried.
5. **Organize ideas.** Each account has an **Ideas** collection. Ideas can remain unassigned or be organized into user-created folders and/or associated with a possible trip. Start by supporting an Ideas inbox and folders. Moving an idea into a trip is an explicit organization action; collecting an idea does not create an activity, reservation, or itinerary step.
6. **Use ideas in FOGG.** Ideas and preferences are related but distinct. Ideas are candidate destinations or experiences. Preferences describe the user's tastes and constraints. Store both in the same searchable index with distinct types and metadata. During relevant planning conversations, the agent can retrieve ideas live and suggest a visit, explaining the connection. Retrieval does not automatically add an idea to a trip.

## Data captured

An idea should have an account owner, stable ID, captured item type (`page`, `link`, `image`, `video`, or `place`), canonical URL when available, original URL, page URL and title, capture timestamp, media title or alt text where available, concise contextual text, user-created folder or trip association, and ingestion status. Place resolution, coordinates, generated caption, confidence, and provenance belong to derived fields and must remain distinguishable from user-provided or source-provided facts.

Keep image and video media as references in the first version. Do not copy third-party media into Postgres. Persist the URL and metadata needed to revisit and display it. Any later media mirroring requires a separate decision about licensing, storage, expiry, and source-site terms.

### Media context for captions

Send the media URL and the hosting page URL with a bounded, sanitized HTML excerpt around the selected media. Include the relevant figure or article section, nearby heading and paragraph, existing caption, alt text, or video title and description when available. Keep the excerpt tied to the hosting page or frame it came from. For an embedded video, preserve the embedding page URL and the video URL separately.

Strip scripts, forms, hidden content, and unrelated page sections before sending. Use the excerpt as source material for captioning and location hints. When browser permissions or the page prevent extraction, still save the reference and mark the page context as unavailable so enrichment can account for the missing evidence.

### Save contract

The extension sends a capture to `POST /v1/ideas` with its extension access token. The API derives the account from that token and rejects account IDs in the request body. Persist each capture immediately in the account's Ideas inbox with status `quarantined`; the API responds with the saved idea before any source checks or model calls. A new capture returns HTTP 201, while a retry with the same `capture_id` returns the original row with HTTP 200. A new deliberate save uses a new `capture_id`, even when its URL matches an earlier idea.

All captures include the hosting `page_url` and a bounded `page_context_html` excerpt captured from the live tab/frame at the save gesture. Include the relevant section, nearby heading and paragraph, caption, alt text, and useful metadata. Image and video captures also keep `media_url` separate from the hosting page. The server uses the submitted context and never fetches page HTML later. It downloads image data for the image availability check; video URLs remain references. Captures with missing context remain in the inbox and receive `fail_check` with a reason. Passed items move to background caption/location enrichment. The async Postgres queue adapter stores job mechanics in `idea_queue_jobs`; the durable `ideas` inbox table remains separate and queue-agnostic. Checking and enrichment logic remain independent of the queue adapter in `agent/src/backend/ideas/`; the queue adapter lives in `agent/src/backend/ideas/queue/`.

## Cross-browser implementation

All three targets use the shared source folders at the root of `extensions/`.

| Folder | Purpose |
|---|---|
| `api/` | FOGG requests and response handling for auth and idea capture. |
| `auth/` | Browser sign-in handoff, credential renewal, and session state. |
| `capture/` | Capture options, page metadata extraction, normalization, and idea types. |
| `platform/` | Interface for browser services used by shared code. |
| `ui/popup/` | Shared toolbar popup markup, behavior, and styling. |
| `chrome/` | Chrome manifest, background entry point, native API adapter, and target tests. |

Firefox and Edge will get target folders as they are implemented. Edge can reuse compatible Chromium adapter code. The target adapters handle auth callbacks, storage, tab and frame access, native menus, and browser-specific panels. Bundle the shared modules into each target package so installed extensions can load them from their own package.

Build and test separate distributable packages for Chrome, Firefox, and Edge. Keep browser manifest differences in small target-specific manifest files or build inputs. Prefer the common toolbar popup for the initial capture UI. Context-menu capabilities and supported APIs must be checked against each target browser. Add a persistent sidebar only if the workflow needs it, because Chrome and Firefox expose different sidebar APIs.

Minimum permission principle: request only context-menu, active-tab, and FOGG API access needed for explicit capture and authenticated submission. Avoid broad host permissions and background browsing-history collection. Website-specific metadata capture should happen only after the user chooses a capture action and should be disclosed clearly.

## Security and privacy

- Send session credentials only to the configured FOGG API over HTTPS in deployed environments.
- Scope every capture to the account resolved from the verified bearer token. Never accept an account ID supplied by extension request data as the authorization source.
- Do not put provider API keys in the extension. They remain server-side.
- Keep auth and captured content out of logs, analytics, and error messages.
- Explain before installation what page URL, title, and selected-item metadata are sent, when capture happens, how the data is used, and how the user can delete it.
- Provide a privacy policy and store disclosures for Chrome Web Store, Firefox Add-ons, and Microsoft Edge Add-ons.
- Keep capture, folder assignment, and deletion explicit user actions.

## Initial development sequence

1. Preview the right-click menu in an unpacked Chrome build, then implement and verify shared FOGG sign-in using the [sign-in plan](auth/README.md).
2. Define the Ideas API and build the Chrome platform adapter for explicit context-menu capture.
3. Implement page, link, image, video, and place capture with confirmation of successful save.
4. Add the Ideas inbox and folders in the FOGG web app or extension, using the same account-scoped API.
5. Add ingestion for canonicalization, place resolution, caption generation, and retry state.
6. Add Firefox and Edge build targets, then test and submit each package to its browser's extension store.
7. Add live idea retrieval to the agent's planning context and tools, preserving the distinction between saved ideas and preferences.

## Chrome preview

The first unpacked build shows the FOGG right-click menu. See the [Chrome setup and menu checks](chrome/README.md) to build and load it. The shared sign-in flow is a later delivery step.
