---
name: fogg-uat
description: Start FOGG's local debug stack and run a browser UAT scenario with Playwright, evidence, and a YAML report.
---

# Run FOGG browser UAT

Use this skill when asked to run a browser acceptance scenario or prepare the local stack for one. An invocation may name a scenario, for example `$fogg-uat tests/extension/signin.md`. The scenario is optional.

## Choose the run

1. Read the repository `AGENTS.md`, `uat/AGENT_RUNBOOK.md`, and any named scenario in full.
2. Inspect `git status --short`; preserve unrelated user work.
3. If a scenario path is provided, resolve it beneath `uat/tests/` and use that exact Markdown scenario. Accept a path such as `tests/extension/signin.md` or `uat/tests/extension/signin.md`.
4. If no scenario is provided, start and verify the debug stack, then report the available `uat/tests/**/*.md` scenarios. Do not choose a scenario arbitrarily.
5. Do not overwrite an earlier run unless the user explicitly requests it. Use `--overwrite-last` only for that request.

## Start and verify the stack

For an invocation without a scenario, follow [`fogg-debug`](../fogg-debug/SKILL.md) and list the available scenarios. For a named scenario, use the isolated runner below. It provisions its own API, frontend, Postgres, and Redis, and resolves any `# Pre-sequence` checkpoints. Never call paid provider APIs or reset the regular development database without explicit authorization.

## Execute the scenario

Run the selected scenario from the repository root:

```bash
./uat/run.sh tests/<area>/<scenario>.md --headed
```

Use only local debug credentials supplied through the expected environment variables. Do not put credentials in source, reports, screenshots, video, traces, or logs. Follow each step and its expected result literally. Capture requested evidence and keep all run output under the mirrored `uat/results/` path. Preserve a run's existing artifacts and report unless the user requested overwrite.

For each report step, copy the scenario's step and expected text exactly, record `outcome: pass|fail`, and write concise observations or investigation in `remarks`. Register artifacts with paths relative to the run directory and short captions. Validate the YAML and confirm every registered artifact exists.

## Handle failures

Classify each failure as UAT driver/infrastructure, unavailable or misconfigured service, unclear scenario, or production behavior.

- Fix UAT driver, timing/locator, environment, service-startup, and artifact handling issues autonomously; update the report and rerun the scenario. This is test infrastructure work.
- Do not change production behavior as part of a UAT run. If a product-code change is needed, record the evidence and root cause, then discuss that fix with the user.
- Do not change scenario expectations to make a run pass. Do not repeatedly rerun without a change that addresses the diagnosed cause.
- When a scenario is blocked, mark unrun steps as failures with the blocking reason in `remarks`.

The runner cleans up isolated services automatically. Leave any debug stack running unless the user asks to stop it. Report the run path, per-step result, root cause of failures, health state, and any production fix that needs discussion.
