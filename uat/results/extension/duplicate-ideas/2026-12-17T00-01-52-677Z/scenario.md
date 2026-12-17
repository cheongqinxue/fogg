# Goal

Capture the same Otaru onsen idea as a link and as a page, then verify idea recording and recall treat it as one idea about one place.

# Pre-sequence

@extension/signin

# Sequence of Events

1. Open the local onsen roundup fixture and save its Otaru Kourakuen link using the extension.
Expected: The extension acknowledges the link capture. The source URL points to the ryokan detail fixture, while the hosting page is the roundup.

2. Open that ryokan detail page directly and save the page using the extension. The roundup calls it “Otaru Kourakuen Ryokan” and the detail page calls it “Otaru Kourakuen.” Both describe private open-air baths at the same property.
Expected: The extension acknowledges the second action. The two captures have different capture IDs and kinds but the same source URL.

3. Save a fixture for a different onsen property in Hokkaido, then wait for all captures to finish background processing.
Expected: The other property finishes processing as a separate idea. The Nominatim fixture resolves it to a different place identity.

4. Inspect the isolated account’s persisted Ideas and Places data before sending a chat message.
Expected: Both Otaru capture actions can be accounted for and resolve to the same logical idea and one canonical place. The two spellings do not become separate places. The other onsen remains a distinct idea and place.

5. Open the extension chat and send “onsen onsen!” from a neutral fixture page that does not mention either property.
Expected: The reply presents the saved Otaru ryokan at most once as an option and does not imply it has already been selected or booked.

6. Inspect the first master model call for this turn in Phoenix.
Expected: The recall notification contains one Otaru idea and one canonical Otaru place entry. The other relevant onsen idea still appears. The Otaru duplicate does not consume a second idea slot.

# Guardrails

Use an isolated UAT account and a fresh conversation after sign-in so earlier recall deduplication does not hide the capture defect. Use local pages modeled on the observed roundup and detail page. Configure only the local Nominatim fixture for geocoding. Give both Otaru spellings one stable provider place ID and give the distinct onsen its own ID. Use local Ollama with `FOGG_ENV=uat` and fixtures at the provider boundary. Do not call public geocoders, searches, or paid APIs. Verify durable grouping before checking the model input so a reply that happens to omit a duplicate cannot mask a recording failure.

# Artifacts

1. Screenshots of both Otaru capture acknowledgements and the extension reply.
2. Sanitized SQL evidence of capture kinds, shared source URL, processing outcomes, logical idea grouping, and canonical place links. Exclude raw page HTML.
3. Isolated Phoenix spans and timeline showing the exact recall notification supplied to the first master model call. Record tool calls and timings as diagnostic evidence.

# Trace reference

Derived from Phoenix project `fogg-dev`, trace `075eaaf16db7fd8ab639f4d615aea904`, first master model span `b750a5ea71074533`. The original recall contained two Otaru ideas with the same source URL and two unresolved place-name hints.
