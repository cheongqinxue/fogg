---
name: python-code-review
description: Review Python code across FOGG for correctness, maintainability, security, async safety, API design, and test quality when asked for a code review.
---

# FOGG Python code review

Review the requested scope. Default to maintained Python in the repository; exclude `.venv/`, `.tools/`, caches, generated code, and vendored dependencies. Honor a narrower scope the user names.

## Review workflow

1. Read `AGENTS.md` and relevant package guidance. Apply the standards below. Follow `AGENTS.md` for FOGG-specific architecture, authorization, migrations, package layout, tools, and logging policy.
2. For FastAPI routes, request/response schemas, dependencies, and middleware, also read and apply [`references/fastapi-standards.mdc`](references/fastapi-standards.mdc).
3. Map packages, entrypoints, settings, and tests in scope. If repository layout or entrypoints changed, update `AGENTS.md` and its review date.
4. Inspect changed code and relevant callers first. Prioritize authorization, persistence, external I/O, async behavior, and failure handling.
5. Run focused static checks when available, such as `uvx ruff check <paths>` and `uvx ruff format <paths> --check`. Run relevant tests when the user asks for verification or the review requires it to establish a finding. Do not change code during a review unless asked.
6. Report concrete findings first, ordered by severity, with file and line references. Then state the reviewed scope and checks. If there are no findings, say so.

Use `high` for security, data loss, or broken behavior; `moderate` for significant reliability or maintenance risk; `low` for minor issues. Do not report speculative concerns without a concrete path to impact.

## Finding format

```text
[high] agent/src/package/module.py:42 — Short issue
Explain the impact and the smallest concrete correction.
```
---

## Clean Code Cheatsheet

Summary of **Clean Code** by *Robert Cecil Martin*, plus additional guidelines for cleaner code.

Source: https://github.com/muazsh/Clean-Code-Cheatsheet/blob/main/README.md

### General Rules

- If you want to go fast, get done quickly, and make code easy to write, make it easy to read.
- **The Boy Scout Rule:** Leave the campground cleaner than you found it.
- **Meaningful names:**
  - Use intention-revealing names: the name of a variable, function, or class should answer the big questions.
  - Classes and objects should have noun or noun phrase names.
  - Methods should have verb or verb phrase names.
- Follow one naming convention.
- Follow a unified format for indentations, whitespaces, parentheses, new lines, and grouping. Prefer a tool for this (e.g. Clang Format, Visual Studio Format).
- Consider polymorphism when multiple implementations already exist and it simplifies branching.
- Prefer exceptions to returning error codes; they require immediate handling and reduce if-statement noise.
- Extract exception handling when it has a separate responsibility and improves readability.
- Continuously refine and refactor your code. Keep it as clean and simple as it can be. Never let the rot get started.
- Follow Kent Beck's four rules of Simple Design:
  - **Run all the tests:** a comprehensively tested system is verifiable and deployable; this pushes toward small classes, SRP, and DI.
  - **No duplication:** a primary enemy of a well-designed system.
  - **Expresses the intent of the programmer:** small classes/functions, good names, follow standards, tests.
  - **Minimizes the number of classes and methods:** not all classes need interfaces; not all object classes must be split into data classes and behavior classes.

### Functions

- Functions should do one thing. They should do it well. They should do it only.
- Arguments: the fewer the better (and at the same abstraction level as the function).
- Use a type such as `X | None` when absence is part of the contract.

### Classes

- Hide internal state and expose methods.
- **Data vs objects:** in complex systems, sometimes you add new data types (objects/OO fit best); sometimes you add new functions (procedural code and data structures fit best).
- **Law of Demeter:** minimize coupling.
- **Separation of concerns:** design patterns and dependency injection help apply this principle.

### Comments

- Comments must **not** explain complexity; the code should explain itself.
- Good comments describe technical aspects, returned values, TODOs, or importance of non-obvious code.
- Do not comment out code; delete it.

### Third-Party Packages

- Do not expose third-party interfaces in your APIs; use them only internally.
- Wrap third-party libraries rather than exposing the library itself everywhere.
- Test the assumptions your code makes about third-party packages.

### Concurrency

- Keep concurrency-related code separate from other code.
- Use what the language offers before building your own.
- Keep synchronized sections small.
- Think about shutdown early and get it working early.

### Implementation Principles

- Prefer readable, intention-revealing names and simple control flow. Follow the Boy Scout Rule, but avoid abstractions, classes, dependencies, or defensive branches without a present use. Avoid duplication when a single clear owner can handle the behavior.
- Functions should have one clear responsibility. Keep arguments at one level of abstraction. Do not create production parameters solely to make tests injectable; patch dependencies in tests instead.
- Keep the production path direct and obvious. Remove wrappers, forwarding helpers, optional hooks, and configuration parameters when no production caller needs them. Do not preserve speculative extension points without a concrete use.
- Keep the logic that assembles one result together. Avoid spreading construction of a model request, persistence record, or API response across layers unless each layer has a distinct responsibility.
- Treat inputs according to their role and lifetime. Instructions, request metadata, durable conversation history, transient context, and tool results are distinct data; represent and persist them accordingly rather than merging them into one generic message list by convenience.

- **KISS (Keep It Simple, Stupid):** avoid unnecessary complexity.
- **DRY (Don't Repeat Yourself):** as above.
- **YAGNI (You Aren't Gonna Need It):** do not write code because you think you will need it.

### Design: SOLID Principles

- **Single Responsibility:** any function must have one job; any class must have one concept; modules and libraries should introduce services in one context.
- **Open-Closed Principle:** entities (classes, modules, libs) must be open for extension but closed for modification.
- **Liskov Substitution Principle:** replacing an object of a class with one of a derived class must not break program behavior.
- **Interface Segregation Principle:** multiple focused interfaces passed on demand beat one interface with functions the client never needs.
- **Dependency Injection:** reduces coupling; pass needed services in instead of creating objects internally.

### More

- Use design patterns when applicable.
- Avoid anti-patterns (e.g. God classes).
- Avoid code smells: many parameters, bad names, magic numbers, etc.
- Use the project’s configured static checks.

---

## Python Standards

Apply the [FastAPI reference](references/fastapi-standards.mdc) to FastAPI code. See [Security Standards](#security-standards) for secrets and environment files.

### Project structure

- Separate directories for source code, tests, docs, and config
- Follow the source and test layout documented by the project.
- Modular design: distinct files/modules for models, services, controllers, and utilities
- Add `__init__.py` when creating regular Python packages.

### Style & formatting

- Follow the project’s Ruff configuration. FOGG uses a line length of 100.
- Use type hints on public functions and meaningful internal boundaries. Annotate parameters and return values, including `None` where appropriate.
- Make declared interfaces match actual use. Pass typed domain/state values through typed constructors instead of shape-compatible dictionaries where a named model exists. Keep annotations accurate for runtime and static type-checker contracts.
- Prefer `X | None` over `Optional[X]`
- Use `Self` for class methods that return the instance
- Use `ruff` for linting and formatting
- Use the project’s configured type checker and missing-import policy.
- Use `strict=True` in `zip()` when lengths must match

### Dependencies & tooling

- Manage dependencies with **uv** and virtual environments
- Implement CI/CD with GitHub Actions or GitLab CI

### Configuration

- Manage configuration via environment variables

### Documentation

- Google-style docstrings on all public functions and classes (PEP 257 compliant)
- Include `Args` and `Returns` sections
- Update existing docstrings when modifying code
- Update comments when behavior changes and remove stale comments.

### Validation, async I/O, and retries

- Use Pydantic for external and persisted data validation where appropriate.
- Use async for I/O-bound code. Keep blocking work off the event loop.
- Prefer **tenacity** for retries on external calls (HTTP APIs, cloud SDKs, etc.)
- Be explicit about which exception types are retriable — whitelist transient errors (timeouts, connection errors, rate limits, 5xx), never catch broad `Exception`
- Never use retries to mask code bugs — `TypeError`, `ValueError`, `KeyError`, and similar logic errors must fail immediately
- Set sensible retry limits (attempt count, backoff, max wait) and log retry attempts

### Error handling

- No defensive programming — be deliberate, intentional, and explicit about which errors and exceptions to catch
- Avoid bare `except:` — use specific exception types
- Clean up resources such as temporary files, sessions, and blobs with `finally` or context managers.
- Preserve the original traceback with bare `raise` when re-raising after cleanup.
- Catch only errors a layer can handle. Translate expected domain errors at the API boundary and allow unexpected failures to propagate.

### Logging

See [Security Standards](#security-standards) for PII and secrets in logs.

#### Cloud & containers

- Prefer **stdout/stderr** where a container platform captures those streams. For FOGG, follow the logging sinks and retention policy in `AGENTS.md`.
- Use **structured logging** (JSON) via `structlog` or `python-json-logger` — queryable fields beat prose in cloud log explorers
- Configure logging once at app startup; set level via environment variable (`LOG_LEVEL`)

#### Log levels

- `DEBUG` — local troubleshooting only; off in production by default
- `INFO` — normal business events (request handled, job completed)
- `WARNING` — recoverable oddities (retry succeeded, deprecated path used)
- `ERROR` — operation failed; needs attention
- `CRITICAL` — service unavailable or data loss risk

#### Context & correlation

- Propagate a **`request_id`** (or trace ID) through the request lifecycle — middleware, service calls, background tasks
- Include structured context: `service`, `environment`, `request_id`, `duration_ms`, `error_type` — not bare `"Something went wrong"`
- Use `contextvars` to bind request-scoped fields so loggers pick them up automatically

#### Errors

- Log exceptions **once at the catch boundary** with `logging.exception()` — do not re-log the same error at every re-raise layer
- Return safe messages to clients; keep diagnostic detail in logs only

#### Retries

- Log retries at `WARNING`; log final failure at `ERROR` — not every attempt at `ERROR`

#### Cost & noise

- Do not log full payloads on every successful request
- Do not log inside tight loops or hot paths
- Avoid duplicate logs across layers (router, service, and repository logging the same event)

#### Observability

- **Logs** — discrete events and forensics
- **Metrics** — rates, latencies, queue depth (CloudWatch, Prometheus) — do not use logs as a metrics system
- **Traces** — request path across services (OpenTelemetry, X-Ray, Cloud Trace) where applicable

#### Background jobs & serverless

- Include `job_id`, `attempt`, and queue/task name in worker logs
- In Lambda/Cloud Functions: configure logging outside the handler; log start, end, and duration inside the handler
---

## pytest Best Practices

Guidelines for writing effective, maintainable tests with **pytest**. See [Python Standards](#python-standards) for coding conventions and [Security Standards](#security-standards) for test data handling.

### Code organization

#### Directory structure

Keep tests in the project’s designated test tree, separate from application code. A typical layout is:

```
my_project/
├── src/my_package/
│   ├── __init__.py
│   ├── module1.py
│   └── module2.py
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_module1.py
│   └── test_module2.py
└── pyproject.toml
```

Add `__init__.py` under `tests/` when the project uses package-style test layout.

#### File naming

Use the `test_<module>.py` pattern consistently. Pytest discovers files matching `test_*.py` or `*_test.py` by default — pick one convention and stick to it.

#### Module layout

Mirror application structure in test modules (`test_utils.py` for `utils.py`). Group related cases in a `Test*` class when it aids readability; plain test functions are fine for simple cases.

#### Testability

Design for testability by avoiding tight coupling. Patch dependencies in tests. Use dependency injection where it serves a production need.

### Test conventions

- Use **pytest** only — not `unittest`
- Use `Test*` for test classes and `test_*` for test functions.
- All tests must have type annotations and docstrings
- Use `@pytest.mark.asyncio` for async tests
- Mock external services (GCS, WandB, etc.) in tests

When tests use pytest fixtures under `TYPE_CHECKING`:

```python
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from _pytest.capture import CaptureFixture
    from _pytest.fixtures import FixtureRequest
    from _pytest.logging import LogCaptureFixture
    from _pytest.monkeypatch import MonkeyPatch
    from pytest_mock.plugin import MockerFixture
```

- Tests are as important as the project. If you let tests rot, your code will rot too. Keep tests clean.
- Test code should be as clean as production code (readable).
- The higher the test coverage, the less fear you have.
- One test should test one concept.
- Minimize asserts in one test.
- Tests must be **Fast, Independent, Repeatable, Self-Validating, Timely** (just before the production code).

### Patterns and anti-patterns

#### Recommended patterns

- **Arrange–Act–Assert (AAA):** Keep setup, execution, and assertions clearly separated.
- **Fixtures:** Use `@pytest.fixture` (often in `conftest.py`) for shared setup and teardown. Prefer `yield` fixtures when cleanup is needed.
- **Parametrize:** Use `@pytest.mark.parametrize` for multiple inputs that exercise the same behavior.
- **Mocks:** Use `pytest-mock` (`mocker` fixture) or `monkeypatch` to isolate code from external dependencies.
- **One concept per test:** Each test should verify a single, well-defined behavior.
- **TDD / BDD:** Write tests before or alongside implementation when it helps clarify expected behavior; use `pytest-bdd` for Gherkin-style scenarios when appropriate.

#### Anti-patterns

- **Testing implementation details:** Assert on behavior and public outputs, not internal structure that may change.
- **Large, complex tests:** Split into smaller, focused tests.
- **Ignoring failures:** Treat failing tests as blocking — investigate and fix promptly.
- **Over-mocking:** Mock only what is needed to isolate the unit under test.
- **Non-deterministic tests:** Avoid reliance on wall-clock time, randomness, or external state without control (freeze time, fixed seeds, fixtures).

### State and isolation

- Each test should run in isolation and not depend on order or side effects from other tests.
- Avoid global mutable state; use fixtures and dependency injection to control state.
- Use function-scoped fixtures by default; widen scope (`module`, `session`) only when setup cost justifies it and tests remain independent.

### Error handling in tests

- Assert expected exceptions with `pytest.raises(SpecificError)` — avoid catching broad `Exception` in production code or tests.
- Prefer assertion messages that explain intent: `assert result == expected, f"expected {expected}, got {result}"`.
- Test error paths explicitly: empty inputs, `None`, invalid types, boundary values, and unexpected failures.

### Test types

#### Unit tests

- Keep unit tests isolated from network and provider APIs and live services. Use fakes or mocks for external calls.

- Test one unit in isolation with dependencies mocked.
- Strategies: black-box (inputs/outputs), white-box (internal paths when necessary), boundary values, equivalence partitions.

#### Integration tests

- Verify interactions between components or with real infrastructure (DB, APIs) when mocks are insufficient.
- Mark slow or environment-dependent tests (e.g. `@pytest.mark.integration`) and run them selectively in CI.

#### End-to-end tests

- Cover critical user workflows across layers; keep the set small and maintainable.
- Use dedicated tooling (Playwright, Selenium, etc.) when UI or full-stack flows are in scope.

### Testing threaded code

- Treat spurious failures as candidate threading issues.
- Get your non-threaded code working first.
- Make your threaded code pluggable.
- Make your threaded code tunable.
- Run with more threads than processors.
- Run on different platforms.
- Instrument your code to try and force failures.
- Keep test controls at existing dependency boundaries. Add production tuning options only when an operational need calls for them.

### Performance

- Keep the default suite fast; profile and optimize slow tests.
- Use **pytest-xdist** (`pytest -n auto`) for parallel runs on large suites.
- Run a targeted subset during development (`pytest path/to/test_file.py::test_name`, `-k` expressions, markers).
- Release resources in fixture teardown; avoid leaking connections, files, or large objects.

### Security in tests

- Never commit secrets, tokens, or real credentials in tests or fixtures — use env vars or test doubles.
- Do not disable TLS verification in tests that hit real endpoints.
- Use synthetic or anonymized data; avoid real PII in test fixtures and assertion output.

### Tooling

- **pytest** — test runner and discovery
- **pytest-mock** — `mocker` fixture for patching
- **pytest-xdist** — parallel execution
- **coverage.py** — coverage measurement (`pytest --cov`)
- **uv** — dependency and environment management

Run tests in CI on every change; fail the pipeline on test failures. Use coverage reports to find gaps, not as a quality target on their own.

### Debugging failures

- Reproduce with a single test: `pytest tests/test_module.py::test_name -vv`.
- Use `--pdb` or IDE breakpoints to inspect state.
- Use `caplog` or `capsys` fixtures instead of print statements when checking output.
- Narrow scope until the failure is isolated, then fix the root cause.
---

## Security Standards

### Environment files

- Every project must have a **`.env`** file (local, not committed) and a **`.env-template`** file (committed)
- **`.env-template`** documents all required environment variables with placeholder or empty values — never real secrets
- Ensure **`.env` is listed in `.gitignore`**
- Ensure **`.env-template` is NOT gitignored** — it must be tracked and shared with the team

### Secrets

- Keep secrets out of model inputs, traces, and Git history as well as source, fixtures, logs, and responses.

- **NEVER hardcode secrets in code** — no API keys, tokens, passwords, or connection strings in source files
- Load secrets from environment variables (via `.env` locally) or a secrets manager in production
- Do not commit secrets to git, logs, comments, or test fixtures
- Never commit credential files — `.pem`, `.key`, `credentials.json`, service account keys, `*.p12`
- Ensure `.gitignore` covers `.env`, `*.pem`, `*.key`, and `credentials.json`

### Critical violations (never)

- Never disable TLS verification (`verify=False`) outside local dev
- Never pass untrusted input to shell commands (`shell=True`) or raw SQL string interpolation
- Never store passwords in plain text — use bcrypt or argon2
- Never use `Access-Control-Allow-Origin: *` with credentials in production

### Logging (severe violations)

- Never log secrets — no API keys, tokens, passwords, connection strings, `Authorization` headers, or credential file contents
- Never log full request/response bodies that may contain credentials or session tokens
- Never expose secrets in API error responses or stack traces returned to clients
- Never log PII without an explicit policy — redact or omit emails, names, addresses, payment details, and health data by default
- Never enable DEBUG-level logging in production if it may capture sensitive request data

### When scaffolding or reviewing a project

- If `.env` or `.env-template` is missing, create both
- If `.env` is not gitignored, add it to `.gitignore`
- If secrets appear in code, replace with environment variable references
