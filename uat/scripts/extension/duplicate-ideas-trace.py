"""Check the first master call's structured recall and update the final UAT step."""

import json
import subprocess
import sys
from pathlib import Path

report = Path(sys.argv[1])
spans = json.loads((report / "artifacts/phoenix-spans.json").read_text())["spans"]
outcome = "fail"
remarks = "No first master call observed for the onsen prompt."
for span in sorted(spans, key=lambda row: row["start_time"]):
    attrs = span["attributes"]
    if span["span_kind"] != "LLM" or attrs.get("metadata.langgraph_node") != "agent":
        continue
    if not any(
        key.startswith("llm.input_messages.")
        and key.endswith(".message.content")
        and value == "onsen onsen!"
        for key, value in attrs.items()
    ):
        continue
    request = json.loads(attrs["input.value"])
    memories = [
        fields["additional_kwargs"]["lc_data"]["recall"]
        for message in request["messages"][0]
        if (fields := message["kwargs"]).get("additional_kwargs", {}).get("lc_source")
        == "memory_recall"
    ]
    ideas = [idea for recall in memories for idea in recall["ideas"]]
    places = [place for recall in memories for place in recall["places"]]
    otaru_ideas = [idea for idea in ideas if "/onsen/otaru" in (idea["source_url"] or "")]
    akan_ideas = [idea for idea in ideas if "/onsen/akan" in (idea["source_url"] or "")]
    otaru_places = [place for place in places if "otaru kourakuen" in place["name"].casefold()]
    evidence = {"span": span["context"], "ideas": ideas, "places": places}
    (report / "artifacts/onsen-recall.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
    )
    if (
        len(otaru_ideas) == 2
        and len(akan_ideas) == 1
        and len(otaru_places) == 1
        and otaru_places[0]["place_id"]
    ):
        outcome = "pass"
    remarks = (
        f"First master call contained {len(otaru_ideas)} Otaru ideas, {len(akan_ideas)} Akan ideas, "
        f"and {len(otaru_places)} canonical Otaru place entries. See onsen-recall.json."
    )
    break

subprocess.run(
    [
        "node",
        str(Path(__file__).parents[1] / "set-outcome.mjs"),
        str(report),
        "6",
        outcome,
        remarks,
    ],
    check=True,
)
