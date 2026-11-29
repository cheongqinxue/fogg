# FOGG interactive mascot — design and build plan

**Status:** planning scaffold. No visual direction or mascot design has been approved.

This plan starts with the mascot's job in FOGG and the product's visual identity, then turns an agreed concept into a Rive asset and integrates it with the existing browser extension orb. The mascot should support the product experience; it should not invent a new product personality or take over the interface.

## Step 1 — Agree on the mascot's role

Before drawing, describe what the mascot is for and where it appears.

- **Primary job:** What should the mascot help the user understand or feel?
- **Audience and moments:** Who sees it, and in which states (idle, asking, working, responding, error)?
- **Product relationship:** Is it a companion, guide, travel helper, or simply an expressive icon?
- **Boundaries:** How prominent should it be? When should it stay still, disappear, or defer to the dialogue?

**Working context:** The current Chrome extension has a floating orb that opens the assistant dialogue. Keep that interaction and existing sign-in, enable/disable, chat, and capture behavior intact while replacing or enhancing the orb's appearance.

**Interaction intent captured:** The split-flap motion should occasionally catch the user's eye and signal that the assistant is active. Treat it as a low-key presence cue, not constant motion. It does not signal a new reply or chat activity. Cadence and pause conditions remain to be decided.

**Dialogue behavior is separate:** Keep the chat window open while the assistant is responding. After the complete response appears, the chat window may remain visible for about 30 seconds and then fade away. This timer belongs to the dialogue UI; it must not trigger, control, or redefine the mascot's active-state flip.

**Form selected for exploration:** Replace the glass orb with a compact split-flap board. The current rough Rive concept shows the `TRAVEL AGENT` flap tiles on a transparent artboard, with one larger orange indicator to their left, vertically centered on the top row. The light gently pulses to signal that the assistant is active. The larger glyphs sit close to the panel edges; muted layered faces, shallow bevels, and small scuffs explore a matte, slightly worn look. The title and palette are placeholders for visual discussion, not final brand decisions. The Rive scaffold reuses one small tile artboard 20 times in two 10-panel rows; each tile receives one character through a view model. Both words start at the left edge, with the remaining panels blank for future messages. The image is a still preview of the current animation state; split-flap motion remains a separate next iteration.

![Still concept: a compact FOGG split-flap board reading “Travel Agent”](../extensions/ui/mascot-rive/previews/travel-agent-board.png)

## Step 2 — Define how it belongs to FOGG

Gather the existing product cues before choosing a character style.

- Review FOGG's current logo, colors, typography, interface shapes, and tone of voice.
- Collect a small set of references showing the desired qualities and examples to avoid.
- Decide whether the mascot should inherit FOGG's visual language directly or add a deliberate accent.
- Set practical constraints: recognizability at small sizes, contrast on varied webpages, low visual distraction, and motion that remains comfortable when repeated.

**Decisions to record:**

- Desired qualities: `________________________________________`
- Must feel consistent with: `__________________________________`
- Avoid: `___________________________________________________`
- Small-size / contrast constraints: `___________________________`

**Current exploration cue:** The user does not want to build the mascot around the temporary plane logo. Explore the visual language of the old airport split-flap departure boards: rows of hinged letter/number panels that flip to reveal changing information. Treat this as inspiration, not a decision to make the mascot a literal board. Consider what can translate to a small, expressive extension companion while still fitting FOGG's charcoal-and-mint interface.

## Step 3 — Explore concepts before committing

Write three short concept directions, then compare them against the role and product fit above. Include a split-flap inspired direction, and compare it with alternatives that use the same feeling without copying a whole airport sign. Use rough silhouettes, sketches, or simple static mockups first; do not start detailed rigging yet.

For each direction, note:

1. The core shape or character idea.
2. What makes it feel like FOGG.
3. How it reads at toolbar/orb size and at dialogue size.
4. How it can express the occasional split-flap attention cue and required states without relying on tiny details.
5. Any risks: too generic, too cute, too busy, too close to another brand, or hard to animate.

Choose one direction only after reviewing the tradeoffs. Keep the rejected sketches as reference; do not silently turn them into scope.

## Step 4 — Approve a visual brief

Turn the selected direction into a compact brief before materializing it:

- Name / shorthand for the concept.
- Silhouette, proportions, palette, materials, and expression.
- Relationship to FOGG's existing logo and interface.
- A static small-size rendering target.
- Motion principles (for example: calm idle, clear acknowledgement, restrained response).
- Required states and reduced-motion / static fallback behavior.
- Explicit exclusions and unresolved choices.

**Approval checkpoint:** the visual brief and static mockup are the reviewable point to agree on before detailed Rive construction.

## Step 5 — Build the artwork

Use simple editable vector shapes where possible; import a prepared SVG if it is a better fit. Keep the art readable at the actual extension size, with separate parts only where animation needs them. Avoid paid generation or external asset services unless separately requested. Keep source artwork and the editable Rive project in the repository; do not push or publish to a Rive account as part of local iteration.

## Step 6 — Make it interactive in Rive

Create one focused artboard for the extension orb and a state machine that owns its visual transitions. Agree on stable input names before wiring the extension. Initial candidate inputs:

| Input | Meaning |
|---|---|
| `uiState` | `idle`, `hover`, `open`, `working`, `responding`, or `error` |
| `reducedMotion` | Use restrained or static transitions when motion should be reduced |

Keep account authorization and assistant enablement in extension code. They decide whether the orb is injected; they are not animation states. The Rive state machine handles visual feedback only. Avoid adding conversational or network logic inside the Rive asset.

## Step 7 — Check the asset before integration

- Run `rive <project-dir>` for the live local preview.
- Run `rive <project-dir> --verify` for build/type errors and `rive inspect <project-dir>` for structure and wiring issues.
- Render screenshots at the intended small size and inspect every state and transition.
- Save the editable `.rev` source and build the runtime `.riv` locally.
- Confirm the animation remains legible, lightweight, and non-blocking at the orb's real size.

These checks complement each other: a clean build does not prove that the icon looks right, so visual review is required.

## Step 8 — Integrate with the extension

**Current POC:** the Chrome auth build replaces the orb SVG with the Rive `FOGG Board` artboard. The existing button opens and closes the dialogue. It packages the `.riv`, `@rive-app/canvas` runtime, and its WebAssembly locally; the mascot does not fetch these assets from a CDN. The board is displayed at about 240 × 139 CSS pixels and its orange indicator pulses while the assistant is enabled. Sign-in, assistant preference, context menus, chat streaming, and capture remain in their existing extension modules.

The current free Rive export includes a short Rive splash before the artboard appears. The browser check used Chrome 155 with the production content bundle and local assets; the browser showed the board, the animation changed across frames, the click opened the existing dialogue, and no runtime network requests were made. This was a local page fixture with mocked Chrome messaging, not a full sign-in test in the unpacked extension.

After editing the source scene, export the `.riv` with the CLI and copy it into `extensions/ui/mascot-rive/assets/travel-agent-board.riv` before rebuilding the Chrome auth package. The next visual integration pass should test reduced-motion behavior and the mascot over pages with both light and dark backgrounds.

## Step 9 — Review in real pages and refine

Test against light and dark pages, varied page content, small and high-DPI displays, and the existing dialogue flow. Check focus visibility, accessible labeling, reduced motion, startup after sign-in, and hiding after sign-out or disabling the assistant. Refine only after comparing the result to the agreed brief.

## Step 10 — Record the handoff

Record the selected concept, approved brief, Rive source/project paths, `.riv` build path, input contract, extension integration point, tested states, and known limitations. Keep this plan updated when a decision changes.

## Current implementation reference

The Chrome auth build uses the Rive board in [`extensions/ui/mascot-rive/`](../extensions/ui/mascot-rive/) from [`extensions/chrome/src/content/orb.ts`](../extensions/chrome/src/content/orb.ts); auth and assistant visibility are managed separately by the Chrome background worker. The original orb SVG remains at [`extensions/ui/orb/orb.svg`](../extensions/ui/orb/orb.svg).
