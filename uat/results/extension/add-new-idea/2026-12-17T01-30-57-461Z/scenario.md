# Goal

Save a photo of Zenkōji Temple as a travel idea from the browser extension and verify that it is stored, linked to the temple, and shown in the conversation history.

# Pre-sequence

@extension/signin

# Sequence of Events

1. Open "https://www.gltjp.com/en/article/item/20174/" in a fresh tab and wait for the page to finish loading.
Expected: The travel article loads and its images are available.

2. Enable the Travel Assistant extension if the assistant is absent.
Expected: The split-flap assistant appears in the bottom right corner. The extension remains signed in.

3. Scroll to the Zenkōji Temple photo and hover over the photo.
Expected: The extension highlights the photo or its containing link and displays a Save idea control.

4. Click "Save idea" on the photo highlight.
Expected: The assistant acknowledges the save without asking the user to sign in or enter a caption.

5. Query the isolated Postgres database for the capture in the signed-in account's `ideas` table.
Expected: Exactly one new idea contains the hosting article URL and captured page context. For a standalone photo, the record is an image with the selected media URL. For a linked photo, the record is a link to its target. The record enters background processing after the save.

6. Wait for background enrichment, then query `idea_places` joined to `places` by account and place ID for the saved idea.
Expected: The idea has a persisted association with the canonical Zenkōji Temple place in Nagano, Japan. The linked place identifies the temple itself and has coordinates resolved through Nominatim. A location name in the enrichment payload alone does not satisfy this check.

7. Open the assistant chat, then reload the article and reopen the chat.
Expected: The conversation contains one persisted idea capture notification for the new idea, with the source and a preview. It survives reload and appears as a notification rather than a message authored by the user.

8. Open the local UAT item page for a blue ceramic cup and save its image through the extension.
Expected: The extension acknowledges the capture, and the unrelated idea enters background processing.

9. Open the local UAT item page for a compact film camera and save its image through the extension.
Expected: The extension acknowledges the capture, and the unrelated idea enters background processing.

10. Open the local UAT item page for a wool scarf and save its image through the extension.
Expected: The extension acknowledges the capture, and the unrelated idea enters background processing.

11. Open the local UAT item page for a brass desk lamp and save its image through the extension.
Expected: The extension acknowledges the capture, and the unrelated idea enters background processing.

12. Wait for the four unrelated captures to finish enrichment, then inspect the isolated account's ideas.
Expected: Five ready ideas exist: the Zenkōji Temple idea and four unrelated filler ideas. Only the temple idea is linked to a place in Japan.

# Guardrails

Use the isolated UAT account and services. Verify that the save and notification survive independently of enrichment. Record the actual processing status and any failure reason in the report. Use only the Nominatim API for geocoding, with the local fixture by default and the public endpoint for explicitly enabled live runs. If Nominatim is unavailable, record the blocker. Use the local model for caption and place extraction. The four filler captures must use local fixture pages and must not contain place names.

# Artifacts

1. Screenshot of the highlighted photo with "Save idea" visible.
2. Screenshot of the save acknowledgement and the persisted chat notification after reload.
3. Sanitized SQL evidence of the saved idea, its processing status, and the account-scoped link to the temple. Include the linked place name, country, coordinates, and geocoder provenance. Record whether page context was captured without saving the raw HTML in the report.
