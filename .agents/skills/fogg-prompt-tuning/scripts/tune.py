"""Replay the complete dataset for one prompt and record experiment judgments."""

import argparse
import asyncio
import json
import subprocess
import time
from datetime import UTC, datetime
from itertools import product
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

import httpx
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    message_chunk_to_message,
)
from langchain_openai import ChatOpenAI
from master.nodes import final_answer_history
from openai import APIError

ROOT = Path(__file__).resolve().parents[4]
MESSAGE_TYPES = {cls.__name__: cls for cls in (SystemMessage, HumanMessage, AIMessage, ToolMessage)}


def ollama_tags(port):
    """Check the local Ollama service."""
    with urlopen(f"http://127.0.0.1:{port}/api/tags", timeout=2) as response:
        return json.load(response)


def start(port):
    """Start Ollama only when the local service is unavailable."""
    try:
        ollama_tags(port)
        return
    except OSError:
        subprocess.run(
            ["docker", "compose", "up", "-d", "--no-deps", "ollama"], cwd=ROOT, check=True
        )
    for _ in range(30):
        try:
            ollama_tags(port)
            return
        except OSError:
            time.sleep(1)
    raise ValueError("Local Ollama did not become ready")


def replay_input(span_file):
    """Reconstruct typed LangChain messages in captured order."""
    export = json.loads(span_file.read_text())
    (span,) = export["spans"]
    attrs = span["attributes"]
    (chain,) = json.loads(attrs["input.value"])["messages"]
    messages = [MESSAGE_TYPES[item["id"][-1]](**item["kwargs"]) for item in chain]
    return messages, json.loads(attrs["llm.invocation_parameters"])


def append(path, row):
    """Append one result without replacing the experiment ledger."""
    with path.open("a", encoding="utf-8") as output:
        output.write(
            json.dumps({"time": datetime.now(UTC).isoformat(), **row}, ensure_ascii=False) + "\n"
        )


async def run(directory, port, label, overrides, dry_run, repeat, answer_context):
    """Replay the entire suite with one composed system prompt per scenario."""
    if repeat < 1:
        raise ValueError("--repeat must be at least 1")
    prompt_files = dict(overrides)
    if len(prompt_files) != len(overrides):
        raise ValueError("Each prompt component can be overridden only once")

    config = json.loads((directory / "suite.json").read_text())
    base_component = config.get("prompt_component", "master")
    cases = []
    prompts = {}
    for manifest in sorted(directory.glob("*/manifest.json")):
        scenario = json.loads(manifest.read_text())
        components = [base_component, *scenario.get("system_prompt_additions", [])]
        for component in components:
            if component not in prompts:
                path = Path(prompt_files.get(component, directory / "prompts" / f"{component}.txt"))
                text = path.read_text(encoding="utf-8")
                # Preserve the legacy master prompt's newline and remove the file
                # terminator from other captured prompts.
                if component != "master" and component not in prompt_files:
                    text = text.removesuffix("\n")
                prompts[component] = text
        final_mode = answer_context and "final-answer" in components
        system_prompt = (
            prompts["final-answer"]
            if final_mode
            else "\n\n".join(prompts[name] for name in components)
        )
        for case in scenario["cases"]:
            path = manifest.parent / case["span_file"]
            messages, settings = replay_input(path)
            position = scenario.get("prompt_message_index", config["prompt_message_index"])
            if not -len(messages) <= position < len(messages):
                raise ValueError(f"Prompt message index {position} is outside the chain in {path}")
            messages[position] = messages[position].model_copy(update={"content": system_prompt})
            if final_mode:
                messages = final_answer_history(messages)
            cases.append((path.relative_to(directory).as_posix(), case, messages, settings))
    if not cases:
        raise ValueError("No scenarios found")
    if unused := prompt_files.keys() - prompts.keys():
        raise ValueError(f"Unknown prompt components: {', '.join(sorted(unused))}")
    ledger = directory / "results.jsonl"
    run_id = uuid4().hex
    failed = False
    previews = []
    if not dry_run:
        print(f"Run {run_id} ({len(cases)} cases × {repeat} trials)", flush=True)
    async with httpx.AsyncClient() as client:
        for trial, (name, case, messages, settings) in product(
            range(1, (1 if dry_run else repeat) + 1), cases
        ):
            row = {
                "kind": "inference",
                "run_id": run_id,
                "label": label,
                "case": name,
                "trial": trial,
                "rubric": case["expected_response"],
            }

            async def capture(request: httpx.Request) -> None:
                row["input"] = json.loads(request.content)

            client.event_hooks["request"] = [capture]
            model = ChatOpenAI(
                model=settings["model"],
                base_url=f"http://127.0.0.1:{port}/v1",
                api_key="ollama",
                temperature=settings["temperature"],
                extra_body=settings.get("extra_body"),
                http_async_client=client,
            )
            options = {
                field: settings[field]
                for field in ("tools", "tool_choice", "stop", "response_format")
                if settings.get(field) is not None
            }
            structured = "response_format" in options
            if structured and not isinstance(options["response_format"], dict):
                raise ValueError(
                    f"{name} needs the JSON response format, not the trace's class name"
                )
            if dry_run:
                payload = model._get_request_payload(messages, stream=not structured, **options)
                payload.update(payload.pop("extra_body", {}) or {})
                previews.append({"case": name, "input": payload})
                continue

            begin = time.perf_counter()
            try:
                if structured:
                    response = await model.ainvoke(messages, **options)
                else:
                    combined = None
                    async for chunk in model.astream(messages, **options):
                        combined = chunk if combined is None else combined + chunk
                    if combined is None:
                        raise ValueError("The model returned an empty stream")
                    response = message_chunk_to_message(combined)
                row["response"] = response.model_dump(mode="json")
                row["finish_reason"] = response.response_metadata.get("finish_reason")
                row["usage"] = response.usage_metadata
            except (APIError, OSError, ValueError) as exc:
                row["error"] = f"{type(exc).__name__}: {exc}"
                failed = True
            row["duration_s"] = round(time.perf_counter() - begin, 3)
            append(ledger, row)
            print(
                f"{name} trial {trial}: {'inference failed' if 'error' in row else 'recorded'}",
                flush=True,
            )
    if dry_run:
        print(json.dumps(previews, ensure_ascii=False, indent=2))
    return int(failed)


def main():
    """Start the local model service, run a suite, or append a binary judgment."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=11434)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("start")
    replay = commands.add_parser("run")
    replay.add_argument("prompt", type=Path)
    replay.add_argument("--label", default="baseline")
    replay.add_argument(
        "--prompt-file", action="append", nargs=2, default=[], metavar=("COMPONENT", "FILE")
    )
    replay.add_argument("--repeat", type=int, default=5)
    replay.add_argument("--answer-context", action="store_true")
    replay.add_argument("--dry-run", action="store_true")
    judge = commands.add_parser("judge")
    judge.add_argument("prompt", type=Path)
    judge.add_argument("run_id")
    judge.add_argument("case")
    judge.add_argument("verdict", choices=("correct", "wrong"))
    judge.add_argument("reason")
    judge.add_argument("--trial", type=int, default=1)
    args = parser.parse_args()
    try:
        if args.command == "start":
            start(args.port)
            return 0
        if args.command == "run":
            return asyncio.run(
                run(
                    args.prompt,
                    args.port,
                    args.label,
                    args.prompt_file,
                    args.dry_run,
                    args.repeat,
                    args.answer_context,
                )
            )
        ledger = args.prompt / "results.jsonl"
        rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
        matches = [
            row
            for row in rows
            if row["run_id"] == args.run_id
            and row["case"] == args.case
            and row.get("trial", 1) == args.trial
        ]
        if not matches or "response" not in matches[0] or not args.reason.strip():
            raise ValueError("A successful inference and a nonempty reason are required")
        append(
            ledger,
            {
                "kind": "judgment",
                "run_id": args.run_id,
                "case": args.case,
                "trial": args.trial,
                "verdict": args.verdict,
                "reason": args.reason,
            },
        )
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
