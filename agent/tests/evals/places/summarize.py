"""Join live model outputs with gold labels and create the readable report."""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent
RESULTS = HERE / "results" / "latest.json"
CASES = HERE / "fixtures" / "cases.json"
REPORT = HERE / "REPORT.md"


def _prediction(row: dict[str, object], model: str) -> str | None:
    """Return the model-selected candidate unless the run recorded an error."""
    if row[f"{model}_error"] is not None:
        return None
    value = row[f"{model}_selected_id"]
    return str(value) if value is not None else None


def _summarize(rows: list[dict[str, object]], model: str) -> dict[str, object]:
    """Compute end-to-end, conditional, wrong-link, and abstention counts."""
    linkable = [row for row in rows if row["intent"] == "linkable"]
    ambiguous = [row for row in rows if row["intent"] == "ambiguous"]
    present = [row for row in linkable if row["target_present"]]
    correct = [
        row
        for row in linkable
        if row["target_present"] and _prediction(row, model) in row["expected_ids"]
    ]
    selected_present = [row for row in present if _prediction(row, model) is not None]
    wrong_present = [
        row for row in selected_present if _prediction(row, model) not in row["expected_ids"]
    ]
    missed_selected = [
        row for row in linkable if not row["target_present"] and _prediction(row, model) is not None
    ]
    abstained = [
        row for row in linkable if not row[f"{model}_error"] and _prediction(row, model) is None
    ]
    errors = [row for row in rows if row[f"{model}_error"]]
    ambiguous_abstain = [
        row for row in ambiguous if not row[f"{model}_error"] and _prediction(row, model) is None
    ]
    ambiguous_false_link = [
        row
        for row in ambiguous
        if not row[f"{model}_error"] and _prediction(row, model) is not None
    ]
    strict_correct = [
        row
        for row in linkable
        if row["target_present"]
        and row["strict_target_id"] is not None
        and _prediction(row, model) == row["strict_target_id"]
    ]
    return {
        "linkable": len(linkable),
        "present": len(present),
        "correct": len(correct),
        "wrong_present": len(wrong_present),
        "missed_selected": len(missed_selected),
        "abstained": len(abstained),
        "errors": len(errors),
        "precision": f"{len(correct)}/{len(selected_present)}" if selected_present else "n/a",
        "ambiguous": len(ambiguous),
        "ambiguous_abstain": len(ambiguous_abstain),
        "ambiguous_false_link": len(ambiguous_false_link),
        "strict_correct": len(strict_correct),
    }


def main() -> None:
    """Reconcile frozen model outputs with current gold labels and write report."""
    payload = json.loads(RESULTS.read_text(encoding="utf-8"))
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    labels = {(case["mention"], case["condition"]): case for case in cases}
    for row in payload["rows"]:
        case = labels[(row["mention"], row["condition"])]
        for key in (
            "intent",
            "target_label",
            "target_ids",
            "strict_target_id",
            "expected_ids",
        ):
            row[key] = case[key]
        row["target_present"] = bool(set(case["target_ids"]) & set(row["candidate_ids"]))
    RESULTS.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    rows = payload["rows"]
    models = ("geolm", "lfm")
    summary = {model: _summarize(rows, model) for model in models}
    assert len(rows) == len(cases) == 80
    assert all(
        not row["geolm_error"] and not row["lfm_error"] for row in rows
    ), "Execution errors must be reported and excluded from abstention counts"

    coverage_by_region = {}
    for mention in sorted({row["mention"] for row in rows}):
        local = [row for row in rows if row["mention"] == mention and row["intent"] == "linkable"]
        coverage_by_region[mention] = bool(local) and all(row["target_present"] for row in local)

    condition_parts = []
    for condition in dict.fromkeys(row["condition"] for row in rows):
        samples = [row for row in rows if row["condition"] == condition]
        linkable = [row for row in samples if row["intent"] == "linkable"]
        cells = []
        for model in models:
            correct = sum(
                bool(row["target_present"]) and _prediction(row, model) in row["expected_ids"]
                for row in linkable
            )
            misses = sum(not row["target_present"] for row in linkable)
            abstain = sum(
                not row[f"{model}_error"] and _prediction(row, model) is None for row in linkable
            )
            ambig = [row for row in samples if row["intent"] == "ambiguous"]
            ambig_abstain = sum(
                not row[f"{model}_error"] and _prediction(row, model) is None for row in ambig
            )
            ambig_false_link = sum(
                not row[f"{model}_error"] and _prediction(row, model) is not None for row in ambig
            )
            detail = (
                f"{model}: {correct}/{len(linkable)} correct; "
                f"{abstain} linkable abstain; {misses} candidate miss; "
                f"{ambig_abstain}/{len(ambig)} ambiguous abstain; "
                f"{ambig_false_link} ambiguous false link"
            )
            cells.append(detail)
        condition_parts.append(
            f"| {condition} | {len(samples)} | {len(linkable)} | " + " | ".join(cells) + " |"
        )

    region_parts = []
    for mention in sorted({row["mention"] for row in rows}):
        local = [row for row in rows if row["mention"] == mention and row["intent"] == "linkable"]
        coverage = "present" if coverage_by_region[mention] else "MISS"
        scores = []
        for model in models:
            correct = sum(
                row["target_present"] and _prediction(row, model) in row["expected_ids"]
                for row in local
            )
            scores.append(f"{model} {correct}/{len(local)}")
        region_parts.append(f"| {mention} | {coverage} | " + " | ".join(scores) + " |")

    char_cropped = [row for row in rows if row["context_chars"] > row["geolm_crop_chars"]]
    token_cropped = [row for row in rows if row["geolm_query_token_truncated_at_256"]]
    long_rows = [row for row in rows if row["condition"] == "neutral_long"]
    summary_lines = []
    for model in models:
        values = summary[model]
        summary_lines.append(
            f"| {model} | {values['correct']}/{values['linkable']} "
            f"({values['correct'] / values['linkable']:.1%}) | "
            f"{values['correct']}/{values['present']} "
            f"({values['correct'] / values['present']:.1%}) | "
            f"{values['precision']} | "
            f"{values['wrong_present']} | {values['missed_selected']} | "
            f"{values['abstained']} | "
            f"{values['ambiguous_abstain']}/{values['ambiguous']} | "
            f"{values['ambiguous_false_link']} | {values['errors']} | "
            f"{values['strict_correct']}/{values['linkable']} |"
        )

    report = f"""# Place-linking evaluation results

**Run:** {payload["created_at_utc"]}

**Models:** GeoLM checkpoint 573c73484b982072b1e8ebd1433086bfee880bc0 (CPU, offline); Ollama lfm3:1.7b at localhost.

**Decision settings:** GeoLM similarity floor 0.55, runner-up margin 0.04; LFM temperature 0, Pydantic JSON schema, 160 output-token cap.

**Samples:** {len(rows)} fixed model comparisons across 10 place mentions; {summary["geolm"]["linkable"]} linkable-intent probes; {summary["geolm"]["ambiguous"]} ambiguous/scope-undetermined probes. Candidate coverage is 9/10 target regions; Hakuba Valley is absent.

The 95% end-to-end target cannot be reached with this frozen candidate set: retrieval coverage is {summary["geolm"]["present"]}/{summary["geolm"]["linkable"]} ({summary["geolm"]["present"] / summary["geolm"]["linkable"]:.1%}) linkable prompt instances, before ranking errors. Region-level coverage is 9/10.

## End-to-end results

End-to-end correctness counts a link only when its gold target is in the frozen candidate list and the selected ID is accepted for that target. An absent target is always a miss. Conditional accuracy uses only linkable probes where the target is present. Wrong links on candidate misses and on present targets are separated. Errors are shown separately and are not abstentions.

| Model | Correct / linkable (end-to-end) | Correct / target-present | Answered precision, target present | Wrong links with target present | Wrong selections on candidate misses | Abstentions | Ambiguous abstentions | False links on ambiguous prompts | Errors | Strict canonical ID correct / linkable |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
{chr(10).join(summary_lines)}

Accepted-equivalent scoring allows the co-located Paris and Cambridge OSM objects listed in the gold metadata. Strict scoring requires the canonical city object (relation:71525 for Paris; relation:295355 for Cambridge) and the single named object for the other targets. This exposes exact-object sensitivity without passing equivalence metadata to the models.

### Per-condition sample counts and results

| Condition | Samples | Linkable | GeoLM | LFM |
|---|---:|---:|---|---|
{chr(10).join(condition_parts)}

### Per-region end-to-end score

Each region receives one summary score over its linkable conditions. This avoids treating repeated prompts as independent region coverage.

| Target region | Candidate coverage | GeoLM | LFM |
|---|---|---:|---:|
{chr(10).join(region_parts)}

## Context length

- {len(char_cropped)}/{len(rows)} contexts were cropped to the GeoLM 256-character mention window.
- {len(token_cropped)}/{len(rows)} cropped queries exceeded the tokenizer's 256-token limit.
- Neutral long context had a mean length of {sum(row["context_chars"] for row in long_rows) // max(len(long_rows), 1)} characters and was always mention-window cropped.
- Geographic-hint contexts fit in the mention window. Longer neutral prose adds no geographic evidence; see each exact crop and pre-limit token count in results/latest.json.

## Coverage and notable behavior

- Nominatim returned no Hakuba Valley regional candidate: its only result for Hakuba normalizes to the Hakuba village, OSM relation 4759944. The two explicitly linkable valley/cross-region probes count as end-to-end misses regardless of model output.
- Paris's France results include three co-located objects with the same production ranker text fields (name, parent region, country code). GeoLM ignores candidate kind, so it cannot use that distinction; LFM receives the normalized kind field. Strict and accepted-equivalent rates are both shown.
- Full per-case predictions, GeoLM cosine scores, candidate features, exact source contexts, and GeoLM crops are in results/latest.json.

The Nominatim fixture follows the [public usage policy](https://operations.osmfoundation.org/policies/nominatim/) and includes [OpenStreetMap attribution](https://www.openstreetmap.org/copyright). The capture was a one-time, sequential, cacheable request set; see [README.md](README.md) for the request shape and reproducibility command.
"""
    REPORT.write_text(report, encoding="utf-8")
    print(f"Wrote {REPORT}")
    for model, values in summary.items():
        print(model, values)
    print(
        f"Character crops: {len(char_cropped)}/{len(rows)}; token truncations: {len(token_cropped)}/{len(rows)}"
    )


if __name__ == "__main__":
    main()
