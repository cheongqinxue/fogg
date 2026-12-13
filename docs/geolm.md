# GeoLM place recognition

GeoLM is the default English toponym recognizer and candidate ranker for foreground recall. Set `GEOLM_ENABLED=false` to skip it. Install the optional dependencies with `uv sync --extra geolm`. The agent Docker image includes them. The models load on first use and remain in the agent process. Inference runs on CPU in a worker thread with a short timeout. Known country names can still be matched locally if the recognizer is unavailable.

The recognition checkpoint is [knowledge-computing/geolm-base-toponym-recognition](https://huggingface.co/knowledge-computing/geolm-base-toponym-recognition). Its model card identifies English and CC BY-NC 2.0. The linking encoder is [knowledge-computing/geolm-base-cased](https://huggingface.co/knowledge-computing/geolm-base-cased), also CC BY-NC 2.0. These licenses restrict commercial use; do not enable these checkpoints for a commercial deployment without resolving that restriction.

Candidate ranking adapts the authors' span-embedding approach: it pools the recognized mention tokens from local context and candidate-name tokens from a short candidate description, then compares cosine similarity. The published linking implementation uses a custom spatial encoder with neighbor-aware geographic pseudo-sentences. This application does not implement that spatial encoder and does not claim the paper's linking metrics. The configurable `GEOLM_MIN_SIMILARITY` default of `0.55` is an abstention floor, not a calibrated confidence probability; close candidate scores also abstain.

Foreground recall checks canonical names and saved aliases before geocoding. A unique saved match bypasses ranking. On a local miss, recall tries configured Nominatim providers. GeoLM ranks candidates using the current user message, candidate names and aliases, and up to two preceding user or assistant messages. The linker preserves the mention within its 256-token budget and drops older supporting messages first.

Background message indexing and idea enrichment still use structured LLM extraction. Message indexing can use self-hosted Nominatim with `MESSAGES_PRIVATE_NOMINATIM_ENABLED=true` and `NOMINATIM_LOCAL_BASE_URL`.

Foreground recall tries self-hosted Nominatim first when `NOMINATIM_LOCAL_BASE_URL` is configured. Public Nominatim remains opt-in for eligible live queries with `MEMORY_PUBLIC_NOMINATIM_ENABLED=true` and an identifying `NOMINATIM_PUBLIC_USER_AGENT`. Ideas retain their separate `IDEAS_PUBLIC_NOMINATIM_ENABLED` setting. Background message indexing skips the public provider. Locally recognized countries such as Japan use the saved country code directly.

Model identifiers and the abstention floor can be changed with `GEOLM_RECOGNITION_MODEL`, `GEOLM_LINKING_MODEL`, and `GEOLM_MIN_SIMILARITY`. GeoLM recognition and ranking add no API endpoints and make no paid provider calls.
