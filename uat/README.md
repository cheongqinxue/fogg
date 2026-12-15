# FOGG UAT

This folder contains browser acceptance tests and their execution support. Use browser timings and Phoenix traces to measure user-visible journeys and diagnose latency.

## Layout

- `tests/` contains only folders and Markdown files describing test journeys.
- `scripts/` contains Playwright drivers and run/report utilities. A driver mirrors its scenario path, for example `tests/extension/signin.md` and `scripts/extension/signin.spec.ts`.
- `results/` mirrors the scenario path. Every run creates a timestamped subfolder with a copy of the scenario, `report.yaml`, and browser artifacts.
- `lib/` contains shared Playwright helpers.

## Setup

Use Node.js 20+ and npm. Install the isolated UAT dependencies and Chromium once:

```bash
./uat/install.sh
```

This does not change the frontend or extension package dependencies.

## Run

Run from the repository root with Docker and the project Python, frontend, and extension dependencies installed. The runner builds the Postgres image and isolated extension, starts disposable Postgres, Redis, and Arize Phoenix containers, and uses loopback ports 28080 and 28081 for its API and frontend. Every isolated API run exports LangGraph/OpenInference spans to its own Phoenix project, then saves the spans as `artifacts/phoenix-spans.json` before Phoenix is removed. This includes the LLM input and output needed to inspect assembled context. Runs in the same checkout execute serially. The regular debug stack is independent. Scenarios that use the model need local Ollama.

Before provisioning those services, the runner starts and verifies the
[standalone provider gateway](../gateway/README.md#start-locally) using its
existing quota store. It leaves the shared gateway running after cleanup.
Every isolated API uses `FOGG_ENV=uat`. Offline scenarios use provider
fixtures at the external boundary. A
`--prepare-only` invocation creates the report files without starting services.

```bash
./uat/run.sh tests/extension/signin.md --overwrite-last --headed
```

`--overwrite-last` reuses that scenario's latest result folder and replaces its report and generated artifacts. Without it, each invocation creates a new timestamped run directory. If a matching Playwright driver does not exist yet, `--prepare-only` creates the report folder without running a browser:

```bash
./uat/run.sh tests/extension/signin.md --prepare-only
```

## Pre-sequence checkpoints

Insert an optional section between Goal and Sequence of Events:

```markdown
# Pre-sequence

@extension/signin
```

The reference resolves to `uat/tests/extension/signin.md`. On a cache miss the runner executes the prerequisite and saves a checkpoint only if Playwright and every reported step pass. A cache hit restores a copy of Postgres, Redis, captures, and the Chromium profile into fresh services. The dependent driver opens its own page. It should use the runner-provided profile, as the extension helper does.

When sign-in is a prerequisite, the isolated runner registers a synthetic
account before launching the browser. For a standalone sign-in scenario or
an explicit override, set `UAT_LOGIN_EMAIL` and a `UAT_LOGIN_PASSWORD` of
15–256 characters for the disposable account. The runner checks the pair
before starting Docker and uses the email when selecting a sign-in checkpoint.

Checkpoints live under the gitignored `.data/uat/` and do not expire. A change to the prerequisite chain, relevant source, or Postgres image produces a different checkpoint key; old checkpoints remain until manually removed. Keep these local because the browser profile contains test session credentials. Remove `.data/uat/` to clear all cached checkpoints. Standalone scenarios always execute their own sequence.

Update one step's result after observing it:

```bash
node uat/scripts/set-outcome.mjs <absolute-run-directory> <step-number> <pass-or-fail> "<remarks>"
```

Use `pass` or `fail` for the outcome and put observations, blockers, or investigation notes in `remarks`.

The YAML report contains `test_title`, `run` (ISO datetime), `results` with one `step`, `expected`, `outcome` (`pass` or `fail`), and `remarks` mapping per numbered scenario step, plus an `artifacts` register. Every register entry has a path relative to that run folder and a short caption. The runner adds generated browser and Phoenix files to the register after the test exits. Phoenix span JSON includes model inputs and outputs: use synthetic account data only, and never include real secrets or personal information in a UAT prompt. Browser screenshots, video, Playwright trace, Phoenix spans, and relevant logs live under `artifacts/`. Open a Playwright trace with `npm --prefix uat exec -- playwright show-trace <trace.zip>`.

Open `artifacts/phoenix-timeline.txt` for elapsed times, graph steps, recall, tool calls, and judge decisions grouped by trace. For an existing export, run `python3 uat/scripts/phoenix_timeline.py <path-to-phoenix-spans.json>`. Add `--trace-id <id>` to isolate a turn or `--show-content` to preview recorded inputs and outputs from synthetic runs.

For chat scenarios, `artifacts/chat-stream.jsonl` captures the outgoing SSE bodies and their UTC send times. The timeline lists those events in a separate section with the stream's UTC start time. The extension retrieval scenario also saves `artifacts/visible-reply.txt` from the browser so the delivered stream can be compared with the rendered reply.

## Browser and credentials

Use `lib/extension.ts` for headed extension scenarios. It launches a disposable Chromium profile with the runner's isolated extension build and records video into the run's artifact directory. Phoenix tracing is always enabled for the isolated API. Playwright browser tracing remains opt-in when the scenario cannot expose credentials or other sensitive data. Never load or modify a personal browser profile.

Do not put passwords, API keys, session cookies, or other secrets in scenario files, traces, screenshots, test output, or Git.

## External services and data

Do not call paid Google Maps APIs or live search providers from UAT unless the user explicitly authorizes that specific call. Use the repository's simulation framework or controlled local fixtures for behavior tests. Do not wipe or reset the database automatically; preserve existing local data.

The extension's `add-new-idea` scenario uses local Ollama for enrichment and a loopback Nominatim fixture for geocoding by default. Its synthetic provider ID is for UAT only. For an occasional live check, set `UAT_NOMINATIM_LIVE_USER_AGENT` to an identifying application User-Agent and run the scenario with no concurrent public Nominatim traffic. Follow the [public Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/), including attribution when displaying results. Both modes use Nominatim alone.
