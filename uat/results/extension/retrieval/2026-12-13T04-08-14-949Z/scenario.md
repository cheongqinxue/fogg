# Goal

Recall the saved Zenkōji Temple idea in Nagano from a casual conversation about Japan, despite unrelated ideas in the account's idea bank.

# Pre-sequence

@extension/add-new-idea

# Sequence of Events

1. Open the Japan travel-notes page in a fresh tab.
Expected: The Japan page loads and does not mention Zenkōji Temple.

2. Open the Travel Assistant extension chat.
Expected: Authenticated chat opens without asking the user to sign in.

3. Ask: "Hey, Japan is interesting."
Expected: The assistant naturally recalls the saved Zenkōji Temple idea in Nagano, Japan.

4. Inspect the seeded idea bank in the isolated Postgres database.
Expected: Five ready ideas exist: the Zenkōji Temple idea and four unrelated filler ideas. Only the temple idea is linked to a place in Japan.

# Guardrails

Use the isolated UAT account and services. The pre-sequence captures four unrelated filler ideas through the extension and normal enrichment workflow so the idea bank exceeds the three-idea recall limit. Use local website fixtures, local Ollama, and the local Nominatim fixture; do not call public geocoders, search services, or paid APIs.

# Artifacts

1. Screenshot showing the Japan page and the assistant's response mentioning the saved Zenkōji Temple idea.
2. Sanitized SQL evidence listing the five ideas, their processing status, and the single account-scoped temple place link. Do not include raw page HTML.
