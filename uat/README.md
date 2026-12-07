# FOGG UAT

This folder contains browser acceptance tests and their execution support. It is separate from `benchmarks/`: benchmarks measure runtime performance; UAT follows user-visible journeys in a browser.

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

Run from the repository root with Docker and the project Python, frontend, and extension dependencies installed. The runner builds the Postgres image and the isolated extension, starts disposable Postgres and Redis containers, and uses loopback ports 28080 and 28081 for its API and frontend. Runs in the same checkout execute serially. The regular debug stack is independent. Scenarios that use the model need local Ollama.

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

Checkpoints live under the gitignored `.data/uat/`. They expire after one hour and are invalidated by changes to the prerequisite chain, relevant source, or Postgres image. Keep these local because the browser profile contains test session credentials. Standalone scenarios always execute their own sequence.

Update one step's result after observing it:

```bash
node uat/scripts/set-outcome.mjs <absolute-run-directory> <step-number> <pass-or-fail> "<remarks>"
```

Use `pass` or `fail` for the outcome and put observations, blockers, or investigation notes in `remarks`.

The YAML report contains `test_title`, `run` (ISO datetime), `results` with one `step`, `expected`, `outcome` (`pass` or `fail`), and `remarks` mapping per numbered scenario step, plus an `artifacts` register. Every register entry has a path relative to that run folder and a short caption. The runner adds generated Playwright files to the register after the test exits. Screenshots, video, trace, and relevant logs live under its `artifacts/` directory. Open a Playwright trace with `npm --prefix uat exec -- playwright show-trace <trace.zip>`.

## Browser and credentials

Use `lib/extension.ts` for headed extension scenarios. It launches a disposable Chromium profile with the runner's isolated extension build and records video into the run's artifact directory. Enable trace only when the scenario cannot expose credentials or other sensitive data. Never load or modify a personal browser profile.

Do not put passwords, API keys, session cookies, or other secrets in scenario files, traces, screenshots, test output, or Git.

## External services and data

Do not call paid Google Maps APIs or live search providers from UAT unless the user explicitly authorizes that specific call. Use the repository's simulation framework or controlled local fixtures for behavior tests. Do not wipe or reset the database automatically; preserve existing local data.

The extension's `add-new-idea` scenario uses local Ollama for enrichment and a loopback Nominatim fixture for geocoding by default. Its synthetic provider ID is for UAT only. For an occasional live check, set `UAT_NOMINATIM_LIVE_USER_AGENT` to an identifying application User-Agent and run the scenario with no concurrent public Nominatim traffic. Follow the [public Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/), including attribution when displaying results. Both modes use Nominatim alone.
