# Shared frontend presentation

`frontend/shared/` is the canonical home for presentation resources used by the
Travel Agent web app and browser extensions. Files are grouped by purpose and
must stay independent of Svelte, Chrome APIs, and backend data/auth behavior.

## Chat

`chat/presentation.css` defines shared message surface styles and the day
separator. Consumers use `.ta-message` with `.user`, `.assistant`, and optional
`.history` modifiers. Human notifications use `.ta-message.notification` and
`.ta-day-separator`. Hosts own placement, width, scrolling, and surrounding
layout. CSS custom properties allow a host to tune presentation while retaining
the shared visual language.

The Svelte app imports this stylesheet from `src/styles.css`. Extension builds
may load the same CSS as text and inject it into their shadow root.

`chat/idea-notification.js` exports `renderIdeaCaptureNotification(data)`
for passive `idea_ingestion` history rows. It renders an ID-free card with the
shared bookmark-plus icon, a safe HTTP(S) image thumbnail when available, or a
generic page preview with title and site. It derives a short fixed status from
the capture state and deliberately does not render the notification's message
text, which may contain internal identifiers. The renderer escapes text and
URL attributes; consumers pass only its `lc_data` payload and use the CSS from
`presentation.css`.

## Mascot

`mascot/split-flap.ts` exports `splitFlapMarkup`, `splitFlapStyles`, and
`startSplitFlap(board)`. The exports provide presentation markup, styles, and
animation without depending on a host framework. Web and extension consumers
should import this source rather than keeping separate mascot implementations.

## Ownership

`fogg-ui` owns shared chat, notification, and mascot presentation. Web and
extension owners maintain their platform adapters and behavior, and coordinate
changes to shared contracts directly. Keep shared modules presentation-only;
message parsing, API calls, authentication, and host-specific layout belong to
the consuming application.
