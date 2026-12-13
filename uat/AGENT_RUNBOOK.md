# Agent runbook for UAT

Read this before every UAT run, then read the full scenario Markdown and any matching Playwright driver. `uat/tests/` contains only directories and Markdown; never put code or reports there.

## Prepare

1. Read repository `AGENTS.md`, this runbook, and the complete scenario under `uat/tests/`.
2. Inspect `git status --short`; preserve unrelated edits and never stage or clean the user's work.
3. Identify the starting account, required services, actions, observable pass criteria, and cleanup. If any step could incur provider charges, use a simulation or local fixture. Do not call paid APIs without explicit authorization for that run.
4. Use the isolated runner for scenarios. It creates disposable Postgres and Redis containers, an isolated API and frontend, and a browser profile that can be restored from a successful prerequisite.
5. Diagnose readiness with health endpoints and the run's startup log. Read the `# Pre-sequence` reference and its prerequisites before executing a dependent scenario.
6. Never reset the database, clear user history, remove volumes, or reuse a personal browser profile unless explicitly asked. `uat/lib/extension.ts` creates a disposable Chromium profile for extension tests.
7. Start the run with `./uat/run.sh tests/<area>/<scenario>.md`. This creates `uat/results/<area>/<scenario>/<run timestamp>/report.yaml` and copies the source Markdown. Use `--overwrite-last` only when explicitly asked to replace the latest report for that scenario. Pass `--headed` when observing the browser live. `--prepare-only` creates the report folder without attempting to run a browser.

## Execute and inspect

1. Follow the scenario's numbered actions in order. Do not infer success from a click completing: verify the stated visible result and persistence or reload behavior when required.
2. Save screenshots at the steps requested by the scenario. The isolated runner always starts Arize Phoenix, enables agent tracing, flushes spans at API shutdown, and exports the run's spans to `artifacts/phoenix-spans.json`; inspect LLM span inputs to verify what context reached the model. Keep all artifacts in the current run's `artifacts/` folder. Phoenix spans include full prompt/context data, so use synthetic account data and never include credentials or real personal data in UAT prompts. Playwright browser traces remain opt-in when safe.
3. Update `report.yaml` for each step with the original step line, original expected line, an `outcome` of `pass` or `fail`, and the evidence or investigation in `remarks`. Use `node uat/scripts/set-outcome.mjs <absolute-run-directory> <step-number> <pass-or-fail> "<remarks>"` so YAML is escaped correctly. For a step that did not run, use `fail` and explain that it was blocked in `remarks`. The runner registers generated files; manually created artifacts can be registered with `node uat/scripts/register-artifacts.mjs <absolute-run-directory>`.
4. Inspect browser artifacts and relevant local logs on failure. Find the root cause and record it. Fix UAT driver, environment, service-startup, and artifact-handling problems autonomously, then rerun the scenario. Discuss a fix with the user only when it requires production-code changes. Distinguish product defects from unavailable services, missing setup, and unclear acceptance criteria.
5. Do not alter the scenario's expected behavior to make a failure pass. Record ambiguity and ask the user to settle it before encoding a lasting test.

## Report and leave services

The YAML report shape is:

```yaml
test_title: "Scenario title"
run: "2026-12-06T00:00:00.000Z"
results:
  - step: "1. Exact copied scenario step"
    expected: "Expected: Exact copied expectation"
    outcome: pass
    remarks: "Observed result, evidence, or investigation notes"
artifacts:
  - path: "artifacts/step-01.png"
    caption: "Screenshot of the first step."
```

Report the scenario and exact command, per-step outcomes, artifact directory, any blocker, and services' final state. The runner cleans up its disposable services after each scenario. Preserve any existing debug stack. Do not commit or push unless asked.
