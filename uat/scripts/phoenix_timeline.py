"""Summarize the sequence of operations in an isolated UAT Phoenix export."""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from textwrap import shorten


def decoded(value):
    """Decode JSON-encoded span attributes and leave other values intact."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def preview(value):
    """Format a compact, single-line diagnostic preview."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return shorten(text, width=220, placeholder="…")


def describe(span, show_content):
    """Return a timeline label for a relevant span, or skip plumbing spans."""
    name = span["name"]
    kind = span["span_kind"]
    status = span["status_code"]
    attrs = span["attributes"]
    node = attrs.get("metadata.langgraph_node")
    raw_output = decoded(attrs.get("output.value"))
    output = raw_output if isinstance(raw_output, dict) else {}
    messages = [item["data"] for item in output.get("messages", []) if "data" in item]

    if name == "LangGraph":
        return "Graph failed" if status == "ERROR" else "Graph finished"
    if name == "recall":
        if status == "ERROR":
            return "Recall failed"
        recalled = [message["content"] for message in messages if message.get("content")]
        label = "Recall returned memory" if recalled else "Recall returned no message"
        return f"{label}: {preview(recalled[0])}" if show_content and recalled else label
    if name == "tools":
        if status == "ERROR":
            return "Tool batch failed"
        errors = [message for message in messages if message.get("status") == "error"]
        label = f"Tools returned {len(messages)} messages ({len(errors)} failed)"
        return (
            f"{label}: {preview(errors[0].get('content', ''))}"
            if show_content and errors
            else label
        )
    if kind == "TOOL":
        arguments = decoded(attrs.get("input.value"))
        result = decoded(output.get("data", {}).get("content"))
        label = name
        if isinstance(result, dict) and result.get("provider") == "simulation":
            label += " returned simulated results"
        if show_content and arguments is not None:
            label += f" {preview(arguments)}"
        return label
    if name == "RunnableSequence" and node == "tools":
        if isinstance(output.get("objectives"), list):
            label = f"Judge generated {len(output['objectives'])} criteria"
            return f"{label}: {preview(output['objectives'])}" if show_content else label
        if "grade" in output and "decision" in output:
            label = f"Judge graded {output['grade']} and chose {output['decision']}"
            return f"{label}: {preview(output.get('comment', ''))}" if show_content else label
    if name == "RunnableSequence" and isinstance(output.get("places"), list):
        label = f"Place extraction returned {len(output['places'])} mentions"
        return f"{label}: {preview(output['places'])}" if show_content else label
    if kind == "LLM" and node == "agent":
        recall_in_context = any(
            key.startswith("llm.input_messages.")
            and key.endswith(".message.content")
            and isinstance(value, str)
            and value.startswith("Recalled memory (")
            for key, value in attrs.items()
        )
        calls = [
            value
            for key, value in attrs.items()
            if key.startswith("llm.output_messages.") and key.endswith(".tool_call.function.name")
        ]
        if calls:
            label = f"Master requested {', '.join(calls)}"
        elif status == "ERROR":
            label = "Master model failed"
        else:
            label = f"Master model finished ({attrs.get('llm.finish_reason', 'unknown reason')})"
        if recall_in_context:
            label += " [memory in model input]"
        reply = attrs.get("llm.output_messages.0.message.content")
        return f"{label}: {preview(reply)}" if show_content and reply else label
    if status == "ERROR" and kind == "LLM":
        return f"{name} failed in {node or 'background work'}"
    return None


def render_timeline(export, *, trace_id=None, show_content=False):
    """Render operation milestones in timestamp order within each Phoenix trace."""
    traces = {}
    for span in sorted(export["spans"], key=lambda row: datetime.fromisoformat(row["start_time"])):
        current_id = span["context"]["trace_id"]
        if trace_id is None or trace_id == current_id:
            traces.setdefault(current_id, []).append(span)
    if trace_id is not None and not traces:
        raise ValueError(f"Trace {trace_id} is missing from the export")
    if not traces:
        return "No Phoenix spans were captured.\n"

    lines = []
    for current_id, spans in traces.items():
        origin = datetime.fromisoformat(spans[0]["start_time"])
        lines.append(f"Trace {current_id} (start {origin.isoformat()})")
        events = []
        for span in spans:
            start = datetime.fromisoformat(span["start_time"])
            end = datetime.fromisoformat(span["end_time"]) if span.get("end_time") else None
            if span["name"] == "LangGraph":
                events.append((start, "Graph started"))
            label = describe(span, show_content)
            if label is None:
                continue
            status = span["status_code"]
            if status == "ERROR":
                error = re.match(r"^([A-Za-z_]\w*)(?=\(|:)", span.get("status_message") or "")
                if error:
                    label += f" ({error[1]})"
            step = span["attributes"].get("metadata.langgraph_step")
            scope = f"step {step} · " if step is not None else ""
            duration = f", {(end - start).total_seconds():.2f}s" if end else ""
            events.append((end or start, f"{scope}{label} [{status}{duration}]"))
        for timestamp, label in sorted(
            events,
            key=lambda event: (event[0], event[1].startswith(("Graph finished", "Graph failed"))),
        ):
            lines.append(f"  +{(timestamp - origin).total_seconds():7.2f}s  {label}")
        if not events:
            lines.append("  No recognized application events.")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main():
    """Read an exported trace file and write the timeline to stdout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="Path to artifacts/phoenix-spans.json")
    parser.add_argument("--trace-id", help="Show only this trace ID")
    parser.add_argument(
        "--show-content", action="store_true", help="Include previews from synthetic data"
    )
    args = parser.parse_args()
    try:
        export = json.loads(args.export.read_text(encoding="utf-8"))
        print(
            render_timeline(export, trace_id=args.trace_id, show_content=args.show_content), end=""
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
