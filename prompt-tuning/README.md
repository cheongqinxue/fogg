# Prompt tuning

Organize cases as `prompt-tuning/<prompt>/<scenario>/`. Each scenario folder
contains its own `manifest.json` and clipped Phoenix spans. Start with
`system/unique-tool-priorities/`, then `system/answer-without-tools/`.

Each manifest case names the clipped Phoenix span, identifies its source, describes
the scenario, and sets out what makes a response correct or wrong. The clips retain
only the target call's inputs and tool schemas. Earlier turns within those inputs
remain part of the model's context.

Each suite selects its common prompt with `prompt_component` in `suite.json`,
defaulting to `master`. For example, `geolinking` uses
`prompts/geolinking.txt`. A scenario's manifest
may list additional prompt components under `system_prompt_additions`. A candidate
can replace multiple components in one run. Replay every scenario using that same
common prompt, with each scenario's additions. Keep conversation messages, tool
schemas, model settings, and the rubric fixed. Keep the rubric out of model input.

`suite.json` selects the message whose content is replaced. The index is zero-based
and `-1` means the last message. A scenario manifest can override this index.
The runner preserves the selected message's role and sends the reconstructed
LangChain messages through the chat adapter. Structured calls use the non-streaming
path and retain the JSON `response_format` in the clip's invocation settings.
Phoenix may serialize a Pydantic response schema as a class name. Export the wire
schema from the recorded production model when making those clips.

Record the actual reply and tool calls. Review them against both sides of the rubric
and report `correct` or `wrong` with a short reason. Judge by behaviour and meaning.
Keep only synthetic test material in this dataset.

Use the [fogg-prompt-tuning skill](../.agents/skills/fogg-prompt-tuning/SKILL.md)
to run every scenario for a prompt. The append-only ledger lives in that prompt
folder as `results.jsonl`.
