---
name: fogg-prompt-tuning
description: Replay selected Travel Assistant UAT trajectories against prompt revisions with local Ollama and record binary judgments for every scenario in a prompt suite.
---

# Tune Travel Assistant prompts

Read the repository `AGENTS.md` and [dataset conventions](../../../prompt-tuning/README.md). Datasets live under `prompt-tuning/<prompt>/<scenario>/`. The prompt folder is the regression suite. Use `system/` for the master prompt and `geolinking/` for the Ideas place-selection prompt. Run **every** case in the selected suite five times per baseline or candidate. Report failures out of five for each case. Keep every trial, and avoid treating five samples as a precise probability.

1. Select a synthetic UAT example and clip its Phoenix export to the target model call. Keep its input messages, tool schemas, and invocation settings. Exclude the original model output and credentials. In the scenario's `manifest.json`, record the span filename, source, scenario description, and complementary `correct` and `wrong` rubrics.
2. Start or reuse local Ollama from the repository root. Confirm the recorded model is installed. Replay calls produce model responses only. Tool calls are inspected as data.
3. Run the baseline. Every scenario in the suite receives the common prompt selected by `prompt_component` in `suite.json` (`master` by default). The manifest can list additions in `system_prompt_additions`, such as `final-answer`. Edit copies of prompt files and supply each modified component with `--prompt-file COMPONENT FILE`. Use `--dry-run` to inspect each composed prompt. The suite sets `prompt_message_index` (zero-based, with `-1` for the last message). A scenario manifest can override it. Replace only the selected message content and preserve its original role. The runner reconstructs typed LangChain messages and uses the agent's ChatOpenAI adapter. For structured calls, use the recorded JSON `response_format` and non-streaming invocation. Keep the remaining messages, tool schemas, inference settings, and rubrics fixed.
4. Read every inference for the run in the suite's `results.jsonl`. Judge each successful response against both rubric entries. Use meaning and behaviour, including structured tool calls, without requiring exact wording. Record a binary `correct` or `wrong` with a concrete reason. Resolve inference errors before comparing runs.
5. Compare each candidate against the baseline case by case. Tune one prompt surface at a time using the observed failures, and replay the entire suite again. Report any previously correct case that became wrong. Keep the recorded fixtures and previous JSONL entries. Prompt experiments do not change the application prompt. Apply a winning prompt when asked.

```sh
TUNE=.agents/skills/fogg-prompt-tuning/scripts/tune.py
.venv/bin/python "$TUNE" start
.venv/bin/python "$TUNE" run prompt-tuning/system --label baseline
.venv/bin/python "$TUNE" run prompt-tuning/system --label candidate-1 --prompt-file master /tmp/master-candidate.txt
.venv/bin/python "$TUNE" judge prompt-tuning/system RUN_ID unique-tool-priorities/retrieval-step-2.json wrong 'Both calls used priority 1.' --trial 1
```

The JSONL stores inputs and responses for synthetic cases only. Each inference and judgment shares a run ID, case path, and trial number. Use `judge --trial N` for each result. If a judgment needs correction, append a new entry and use the latest one for that case and trial.
