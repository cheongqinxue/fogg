# Goal

Use the saved Zenkōji Temple idea to create one draft itinerary with a single planned stop.

# Pre-sequence

@extension/add-new-idea

# Sequence of Events

1. Open the local Japan travel-notes page in a fresh tab and open the Travel Assistant extension chat.
Expected: The page loads without mentioning Zenkōji Temple, and chat opens without asking the user to sign in.

2. Ask: "Use my saved temple idea in Nagano, Japan, to create and save a new itinerary called Nagano Temple Visit. The temple should be the only stop. Start and end at home and leave the dates open. No research or bookings needed."
Expected: The assistant confirms that it saved the draft itinerary for Zenkōji Temple in Nagano.

3. Inspect the signed-in account's trip and selected itinerary version in the isolated Postgres database.
Expected: Exactly one new draft trip has a selected first itinerary named Nagano Temple Visit with no trip dates. Its ordered steps are departure from home, a single activity at Zenkōji Temple, and return home.

# Guardrails

Use the isolated UAT account, local Ollama, and the fixture mode for the prerequisite. The Japan fixture must not supply the temple name or location. Do not call paid providers or public geocoders. Day-to-day itinerary edits, booking, and background indexing are outside this scenario.

# Artifacts

1. Screenshot and text of the visible save confirmation.
2. Sanitized SQL evidence showing the draft trip, its selected version, and the ordered steps.
3. Phoenix trace and outgoing chat stream showing the recall context, save tool call, and response.
