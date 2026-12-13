# Place-linking evaluation results

**Run:** 2026-12-10T08:28:23.412146+00:00

**Models:** GeoLM checkpoint 573c73484b982072b1e8ebd1433086bfee880bc0 (CPU, offline); Ollama lfm3:1.7b at localhost.

**Decision settings:** GeoLM similarity floor 0.55, runner-up margin 0.04; LFM temperature 0, Pydantic JSON schema, 160 output-token cap.

**Samples:** 80 fixed model comparisons across 10 place mentions; 36 linkable-intent probes; 44 ambiguous/scope-undetermined probes. Candidate coverage is 9/10 target regions; Hakuba Valley is absent.

The 95% end-to-end target cannot be reached with this frozen candidate set: retrieval coverage is 34/36 (94.4%) linkable prompt instances, before ranking errors. Region-level coverage is 9/10.

## End-to-end results

End-to-end correctness counts a link only when its gold target is in the frozen candidate list and the selected ID is accepted for that target. An absent target is always a miss. Conditional accuracy uses only linkable probes where the target is present. Wrong links on candidate misses and on present targets are separated. Errors are shown separately and are not abstentions.

| Model | Correct / linkable (end-to-end) | Correct / target-present | Answered precision, target present | Wrong links with target present | Wrong selections on candidate misses | Abstentions | Ambiguous abstentions | False links on ambiguous prompts | Errors | Strict canonical ID correct / linkable |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| geolm | 3/36 (8.3%) | 3/34 (8.8%) | 3/3 | 0 | 2 | 31 | 38/44 | 6 | 0 | 3/36 |
| lfm | 31/36 (86.1%) | 31/34 (91.2%) | 31/31 | 0 | 1 | 4 | 34/44 | 10 | 0 | 28/36 |

Accepted-equivalent scoring allows the co-located Paris and Cambridge OSM objects listed in the gold metadata. Strict scoring requires the canonical city object (relation:71525 for Paris; relation:295355 for Cambridge) and the single named object for the other targets. This exposes exact-object sensitivity without passing equivalence metadata to the models.

### Per-condition sample counts and results

| Condition | Samples | Linkable | GeoLM | LFM |
|---|---:|---:|---|---|
| baseline | 10 | 0 | geolm: 0/0 correct; 0 linkable abstain; 0 candidate miss; 9/10 ambiguous abstain; 1 ambiguous false link | lfm: 0/0 correct; 0 linkable abstain; 0 candidate miss; 9/10 ambiguous abstain; 1 ambiguous false link |
| neutral_schedule | 10 | 0 | geolm: 0/0 correct; 0 linkable abstain; 0 candidate miss; 9/10 ambiguous abstain; 1 ambiguous false link | lfm: 0/0 correct; 0 linkable abstain; 0 candidate miss; 8/10 ambiguous abstain; 2 ambiguous false link |
| neutral_clothing_companions | 10 | 0 | geolm: 0/0 correct; 0 linkable abstain; 0 candidate miss; 9/10 ambiguous abstain; 1 ambiguous false link | lfm: 0/0 correct; 0 linkable abstain; 0 candidate miss; 7/10 ambiguous abstain; 3 ambiguous false link |
| neutral_long | 10 | 0 | geolm: 0/0 correct; 0 linkable abstain; 0 candidate miss; 9/10 ambiguous abstain; 1 ambiguous false link | lfm: 0/0 correct; 0 linkable abstain; 0 candidate miss; 7/10 ambiguous abstain; 3 ambiguous false link |
| broad_hint | 10 | 7 | geolm: 0/7 correct; 7 linkable abstain; 0 candidate miss; 2/3 ambiguous abstain; 1 ambiguous false link | lfm: 6/7 correct; 1 linkable abstain; 0 candidate miss; 2/3 ambiguous abstain; 1 ambiguous false link |
| region_hint | 10 | 10 | geolm: 1/10 correct; 8 linkable abstain; 1 candidate miss; 0/0 ambiguous abstain; 0 ambiguous false link | lfm: 8/10 correct; 1 linkable abstain; 1 candidate miss; 0/0 ambiguous abstain; 0 ambiguous false link |
| landmark_only | 10 | 9 | geolm: 1/9 correct; 8 linkable abstain; 0 candidate miss; 0/1 ambiguous abstain; 1 ambiguous false link | lfm: 8/9 correct; 1 linkable abstain; 0 candidate miss; 1/1 ambiguous abstain; 0 ambiguous false link |
| landmark_adjacent | 10 | 10 | geolm: 1/10 correct; 8 linkable abstain; 1 candidate miss; 0/0 ambiguous abstain; 0 ambiguous false link | lfm: 9/10 correct; 1 linkable abstain; 1 candidate miss; 0/0 ambiguous abstain; 0 ambiguous false link |

### Per-region end-to-end score

Each region receives one summary score over its linkable conditions. This avoids treating repeated prompts as independent region coverage.

| Target region | Candidate coverage | GeoLM | LFM |
|---|---|---:|---:|
| Cambridge | present | geolm 0/4 | lfm 4/4 |
| Florence | present | geolm 0/4 | lfm 4/4 |
| Hakuba | MISS | geolm 0/2 | lfm 0/2 |
| Hamilton | present | geolm 0/4 | lfm 3/4 |
| Paris | present | geolm 0/4 | lfm 2/4 |
| Richmond | present | geolm 3/4 | lfm 4/4 |
| San Jose | present | geolm 0/3 | lfm 3/3 |
| Santiago | present | geolm 0/4 | lfm 4/4 |
| Springfield | present | geolm 0/3 | lfm 3/3 |
| Victoria | present | geolm 0/4 | lfm 4/4 |

## Context length

- 10/80 contexts were cropped to the GeoLM 256-character mention window.
- 0/80 cropped queries exceeded the tokenizer's 256-token limit.
- Neutral long context had a mean length of 701 characters and was always mention-window cropped.
- Geographic-hint contexts fit in the mention window. Longer neutral prose adds no geographic evidence; see each exact crop and pre-limit token count in results/latest.json.

## Coverage and notable behavior

- Nominatim returned no Hakuba Valley regional candidate: its only result for Hakuba normalizes to the Hakuba village, OSM relation 4759944. The two explicitly linkable valley/cross-region probes count as end-to-end misses regardless of model output.
- Paris's France results include three co-located objects with the same production ranker text fields (name, parent region, country code). GeoLM ignores candidate kind, so it cannot use that distinction; LFM receives the normalized kind field. Strict and accepted-equivalent rates are both shown.
- Full per-case predictions, GeoLM cosine scores, candidate features, exact source contexts, and GeoLM crops are in results/latest.json.

The Nominatim fixture follows the [public usage policy](https://operations.osmfoundation.org/policies/nominatim/) and includes [OpenStreetMap attribution](https://www.openstreetmap.org/copyright). The capture was a one-time, sequential, cacheable request set; see [README.md](README.md) for the request shape and reproducibility command.
