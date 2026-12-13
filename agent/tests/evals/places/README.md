# Place-linking model evaluation

This opt-in evaluation compares the production CPU GeoLM ranker with the locally configured conversational model, lfm3:1.7b. It makes no paid-provider calls and never writes application data. The saved output is [results/latest.json](results/latest.json); the summarized measurements are in [REPORT.md](REPORT.md).

## Re-run locally

Install the optional GeoLM dependencies and fetch the pinned checkpoint once:

```sh
uv sync --locked --inexact --extra geolm
export HF_HUB_CACHE="$PWD/.data/geolm-eval/hub"
.venv/bin/hf download knowledge-computing/geolm-base-cased \
  --revision 573c73484b982072b1e8ebd1433086bfee880bc0 \
  --include '*.json' vocab.txt pytorch_model.bin
```

With the local Ollama service running and lfm3:1.7b installed, run:

```sh
PYTHONPATH=agent/src RUN_MODEL_EVALS=1 GEOLM_ENABLED=true \
GEOLM_LINKING_MODEL="$PWD/.data/geolm-eval/hub/models--knowledge-computing--geolm-base-cased/snapshots/573c73484b982072b1e8ebd1433086bfee880bc0" \
GEOLM_MIN_SIMILARITY=0.55 HF_HUB_OFFLINE=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 \
OPENAI_BASE_URL=http://127.0.0.1:11434/v1 OPENAI_API_KEY=local-eval-only \
AGENT_MODEL=lfm3:1.7b .venv/bin/python agent/tests/evals/places/run_eval.py
```

The endpoint and both model identifiers are pinned in the runner. OPENAI values only configure FOGG's settings object; the LFM adapter constructs its client directly against localhost with a dummy key. Run sequentially. The JSON result is saved after each case, so an interrupted run retains completed rows. Do not count an exception, timeout, invalid score, or malformed model selection as an abstention.

Regenerate the report and check the saved artifacts offline:

```sh
.venv/bin/python agent/tests/evals/places/summarize.py
.venv/bin/python -m pytest -m model_eval agent/tests/evals/places
```

The opt-in pytest entry point validates the frozen candidates and a saved run
without contacting Nominatim or invoking either model:

```sh
PYTHONPATH=agent/src .venv/bin/python -m pytest -m model_eval agent/tests/evals/places/test_eval_artifacts.py
```

Run run_eval.py explicitly to make live local model calls.

## Design

There are 10 fixed place mentions: Hakuba, Paris, Cambridge, Richmond, Springfield, Victoria, Hamilton, San Jose, Santiago, and Florence. Each mention uses one frozen Nominatim candidate list for eight context conditions:

- one bare ambiguous mention;
- three neutral contexts with schedule, clothing/companions, and increasing length (the longest is over 700 characters);
- a broad country or large-region hint;
- a more specific administrative-region hint;
- a named landmark without an administrative hint;
- the same landmark paired with its administrative region.

The candidate snapshots were captured on 2026-12-10 from the public Nominatim /search endpoint using its production request shape: q=<mention>, format=jsonv2, addressdetails=1, polygon_geojson=1, limit=5. Requests were sequential, spaced at least 1.15 seconds apart, and used TravelAssistant-model-eval/1.0 (https://github.com/cheongqinxue/fogg) as the identifying User-Agent. The fixture stores the production-normalized candidate scalar fields, not invented or hand-enriched alternatives. Each value was produced by backend.places.providers.nominatim._candidate; only point and boundary geometry are omitted because neither ranker consumes them. Provider IDs, candidate names, kind, parent region, and country code are retained. Nominatim returned five or fewer candidates per query.

Both models receive the same mention, context, candidate IDs, names, kinds, parent regions, and country codes. GeoLM uses the production encoder and decision threshold/margin; its current implementation compares the mention with candidate name, parent region, and country code, and ignores kind. LFM uses Pydantic with_structured_output over Ollama's local OpenAI-compatible endpoint and sees all four normalized descriptive fields. Gold IDs, target labels, expected abstentions, and coverage annotations are evaluation metadata; they never enter either prompt.

The ambiguous baseline and neutral probes are reported separately from the linkable-intent denominator. For broad hints that still fit multiple returned US candidates, null is the expected outcome. Hakuba Valley does not appear in Nominatim's five-result Hakuba response: the only normalized result is the Hakuba village (OSM relation 4759944). Country-only and Happo-One-only text do not establish village-versus-valley scope; explicit Hakuba Valley context and cross-region skiing are marked linkable, and the missing target counts as an end-to-end miss. Paris and Cambridge include multiple OSM objects for the same named locality; the report gives both accepted-equivalent and strict canonical ID sensitivity.

GeoLM selects at most 256 characters around the mention and truncates its tokenized input at 256 tokens. Every result records the exact character crop and pre-limit token count so the report can show whether context was actually cropped or token-truncated.

## Public data use

Nominatim is a shared, capacity-limited service. This is a one-time, cached capture of ten explicitly named probes, not an autocomplete, grid, or systematic place-list query. The public service policy requires an identifying User-Agent and caps usage at one request per second; consult the [Nominatim Usage Policy](https://operations.osmfoundation.org/policies/nominatim/) before making any new public requests. Data is © OpenStreetMap contributors under ODbL 1.0; see [OpenStreetMap attribution](https://www.openstreetmap.org/copyright).
