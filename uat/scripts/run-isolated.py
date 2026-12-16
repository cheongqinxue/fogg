"""Run browser scenarios against disposable services and cache successful prerequisites."""

import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from nominatim_fixture import nominatim_fixture
from phoenix_timeline import read_chat_streams, render_chat_streams, render_timeline

UAT = Path(__file__).resolve().parents[1]
ROOT = UAT.parent
TESTS = UAT / "tests"
STATE = ROOT / ".data" / "uat"
WEB = "http://127.0.0.1:28081"
API = "http://127.0.0.1:28080"
SIGNIN = TESTS / "extension/signin.md"
TEMPLE_CAPTURE = TESTS / "extension/add-new-idea.md"
DUPLICATE_IDEAS = TESTS / "extension/duplicate-ideas.md"


def signin_environment(*, standalone: bool) -> dict[str, str]:
    """Resolve credentials before provisioning an isolated sign-in run."""
    email = os.environ.get("UAT_LOGIN_EMAIL", "").strip()
    password = os.environ.get("UAT_LOGIN_PASSWORD", "")
    if not standalone and not (email or password):
        email, password = "user@fogg.com", secrets.token_urlsafe(24)
    if not email or not password:
        raise SystemExit("Set both UAT_LOGIN_EMAIL and UAT_LOGIN_PASSWORD for isolated sign-in.")
    if not 15 <= len(password) <= 256:
        raise SystemExit("The isolated sign-in fixture requires a password of 15–256 characters.")
    return {"UAT_LOGIN_EMAIL": email, "UAT_LOGIN_PASSWORD": password}


def run(*args, **kwargs):
    return subprocess.run(args, cwd=kwargs.pop("cwd", ROOT), check=True, **kwargs)


def output(*args):
    return run(*args, capture_output=True, text=True).stdout.strip()


def scenario_path(argument):
    path = Path(argument)
    if not path.is_absolute():
        path = (UAT if argument.startswith("tests/") else ROOT) / path
    path = path.resolve()
    if not path.is_relative_to(TESTS) or path.suffix != ".md" or not path.is_file():
        raise ValueError(f"Scenario must exist under uat/tests: {argument}")
    return path


def scenario_chain(path, parents=()):
    if path in parents:
        raise ValueError(f"Circular pre-sequence reference: {path.relative_to(TESTS)}")
    markdown = path.read_text()
    section = re.search(r"^# Pre-sequence\s*\n(.*?)(?=^# |\Z)", markdown, re.M | re.S)
    if section and section[1].strip():
        reference = section[1].strip()
        if not re.fullmatch(r"@[\w-]+(?:/[\w-]+)+", reference):
            raise ValueError("Pre-sequence must contain one @group/scenario reference.")
        parent = scenario_path(f"tests/{reference[1:]}.md")
        return [*scenario_chain(parent, (*parents, path)), path]
    return [path]


def wait_for(check, description):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for {description}")


def healthy():
    try:
        with urlopen(f"{API}/v1/health", timeout=1) as response:
            return response.status == 200
    except OSError:
        return False


def register_signin_fixture(login_env):
    """Create the sign-in account through the isolated API before the browser opens."""
    data = {
        "email": login_env["UAT_LOGIN_EMAIL"],
        "password": login_env["UAT_LOGIN_PASSWORD"],
        "name": "UAT Traveller",
        "home_formatted_address": "Synthetic UAT address",
        "home_country_code": "SG",
    }
    request = Request(
        f"{API}/v1/auth/register",
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json", "Origin": WEB},
    )
    try:
        with urlopen(request, timeout=15) as response:
            if response.status != 201:
                raise RuntimeError("UAT account registration did not return HTTP 201")
    except HTTPError as exc:
        raise RuntimeError(
            f"Isolated sign-in fixture registration failed (HTTP {exc.code})"
        ) from None


def phoenix_healthy(base_url):
    try:
        with urlopen(f"{base_url}/health", timeout=1) as response:
            return response.status == 200
    except OSError:
        return False


def export_phoenix_spans(base_url, project, destination):
    """Export this run's Phoenix spans, including model inputs and outputs."""
    endpoint = f"{base_url}/v1/projects/{project}/spans"
    deadline = time.monotonic() + 15
    previous_count = None
    stable_polls = 0
    spans = []
    while time.monotonic() < deadline:
        try:
            cursor = None
            current = []
            while True:
                params = {"limit": 1000, "sort": "start_time", "order": "asc"}
                if cursor:
                    params["cursor"] = cursor
                with urlopen(
                    Request(
                        f"{endpoint}?{urlencode(params)}",
                        headers={"Accept": "application/json"},
                    ),
                    timeout=3,
                ) as response:
                    page = json.load(response)
                current.extend(page.get("data", []))
                cursor = page.get("next_cursor")
                if not cursor:
                    break
            spans = current
        except HTTPError as exc:
            if exc.code != 404:
                raise
            time.sleep(0.5)
            continue
        except OSError:
            time.sleep(0.5)
            continue
        if len(spans) == previous_count:
            stable_polls += 1
        else:
            previous_count = len(spans)
            stable_polls = 0
        if stable_polls >= 2:
            break
        time.sleep(0.5)

    destination.write_text(
        json.dumps({"project": project, "span_count": len(spans), "spans": spans}, indent=2) + "\n"
    )
    return len(spans)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def container(stack, *args):
    name = f"fogg-uat-{uuid4().hex}"
    run("docker", "run", "-d", "--name", name, *args, stdout=subprocess.DEVNULL)
    stack.callback(subprocess.run, ["docker", "rm", "-fv", name], stdout=subprocess.DEVNULL)
    return name


def port(name, internal):
    return output("docker", "port", name, f"{internal}/tcp").rsplit(":", 1)[1]


def prepare(path, overwrite=False):
    args = ("--overwrite-last",) if overwrite else ()
    report = Path(output("node", str(UAT / "scripts/prepare-run.mjs"), str(path), *args))
    print(f"UAT report: {report / 'report.yaml'}", flush=True)
    return report


def checkpoint_key(chain, image, *, extension, signin_email):
    digest = hashlib.sha256(image.encode())
    digest.update(os.fsencode(extension))
    paths = ("agent/src", "frontend", "extensions", "uat/lib", "uat/scripts", "uv.lock")
    for name in output(
        "git", "ls-files", "--cached", "--others", "--exclude-standard", "--", *paths
    ).splitlines():
        file = ROOT / name
        if file.is_file():
            digest.update(name.encode())
            digest.update(hashlib.sha256(file.read_bytes()).digest())
    for path in chain:
        digest.update(str(path.relative_to(TESTS)).encode())
        digest.update(path.read_bytes())
    if SIGNIN in chain:
        digest.update(signin_email.encode())
    if TEMPLE_CAPTURE in chain:
        digest.update(nominatim_mode().encode())
    return digest.hexdigest()


def nominatim_mode():
    """Keep live geocoding opt-in separate from the default local fixture."""
    return "public" if os.environ.get("UAT_NOMINATIM_LIVE_USER_AGENT", "").strip() else "fixture"


def execute(path, options, source, target, image, extension, report, *, login_env):
    with ExitStack() as stack:
        scratch = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=STATE)))
        profile = scratch / "browser"
        if source:
            shutil.copytree(source / "browser", profile, symlinks=True)
            if (source / "captures").exists():
                shutil.copytree(source / "captures", scratch / ".data/captures")
        postgres_args = (image,)
        if source:
            postgres_args = (
                "--mount",
                f"type=bind,source={source / 'postgres.tar'},target=/seed-postgres.tar,readonly",
                "--entrypoint",
                "sh",
                image,
                "-ec",
                'tar -xf /seed-postgres.tar -C "$PGDATA"; exec docker-entrypoint.sh postgres',
            )
        postgres = container(
            stack,
            "-p",
            "127.0.0.1::5432",
            "-e",
            "POSTGRES_USER=fogg",
            "-e",
            "POSTGRES_PASSWORD=fogg-uat",
            "-e",
            "POSTGRES_DB=fogg",
            "-e",
            "POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256",
            *postgres_args,
        )
        redis_args = ()
        if source:
            redis_args = (
                "--mount",
                f"type=bind,source={source / 'dump.rdb'},target=/seed.rdb,readonly",
                "--entrypoint",
                "sh",
                "redis:7-alpine",
                "-c",
                "cp /seed.rdb /data/dump.rdb && exec docker-entrypoint.sh redis-server --save ''",
            )
        redis = container(
            stack,
            "-p",
            "127.0.0.1::6379",
            *(redis_args or ("redis:7-alpine", "redis-server", "--save", "")),
        )
        pg = ("docker", "exec", postgres)
        redis_cli = ("docker", "exec", redis, "redis-cli")
        wait_for(
            lambda: subprocess.run(
                (*pg, "pg_isready", "-h", "127.0.0.1", "-U", "fogg"),
                stdout=subprocess.DEVNULL,
            ).returncode
            == 0,
            "isolated Postgres",
        )
        wait_for(
            lambda: subprocess.run(
                (*redis_cli, "PING"),
                capture_output=True,
            ).stdout.strip()
            == b"PONG",
            "isolated Redis",
        )
        phoenix_data = scratch / "phoenix-data"
        phoenix_data.mkdir(mode=0o700)
        phoenix = container(
            stack,
            "-p",
            "127.0.0.1::6006",
            "-e",
            "PHOENIX_WORKING_DIR=/data",
            "-e",
            "PHOENIX_ALLOW_EXTERNAL_RESOURCES=false",
            "--mount",
            f"type=bind,source={phoenix_data},target=/data",
            "arizephoenix/phoenix:latest",
        )
        phoenix_url = f"http://127.0.0.1:{port(phoenix, 6006)}"
        wait_for(lambda: phoenix_healthy(phoenix_url), "isolated Arize Phoenix")
        phoenix_project = f"fogg-uat-{uuid4().hex}"
        extension_id = "".join(
            chr(97 + int(c, 16)) for c in hashlib.sha256(os.fsencode(extension)).hexdigest()[:32]
        )
        env = dict(
            os.environ,
            AGENT_DATABASE_URL=f"postgresql://fogg:fogg-uat@127.0.0.1:{port(postgres, 5432)}/fogg",
            REDIS_URL=f"redis://127.0.0.1:{port(redis, 6379)}/0",
            FOGG_ENV="uat",
            IDENTITY_BACKEND="password",
            FOGG_TRACING_ENABLED="true",
            FOGG_TRACING_ENDPOINT=f"{phoenix_url}/v1/traces",
            FOGG_TRACING_PROJECT=phoenix_project,
            GOOGLE_MAPS_API_KEY=" ",
            TAVILY_API_KEY=" ",
            EXA_API_KEY=" ",
            FIRECRAWL_API_KEY=" ",
            NOMINATIM_PUBLIC_USER_AGENT=" ",
            IDEAS_PUBLIC_NOMINATIM_ENABLED="false",
            MEMORY_PUBLIC_NOMINATIM_ENABLED="false",
            MESSAGES_PRIVATE_NOMINATIM_ENABLED="false",
            NOMINATIM_LOCAL_BASE_URL=" ",
            PROVIDER_GATEWAY_URL="http://127.0.0.1:1",
            GATEWAY_SERVICE_TOKEN="uat-disabled",
            OPENAI_BASE_URL="http://127.0.0.1:11434/v1",
            OPENAI_API_KEY="ollama",
            FOGG_WEB_AUTH_ORIGIN=WEB,
            AGENT_API_BASE_URL=API,
            FRONTEND_WEB_PORT_DEBUG="28081",
            AGENT_LOG_PATH=str(scratch / "agent.jsonl"),
            FOGG_EXTENSION_AUTH_CALLBACKS=json.dumps(
                {
                    "fogg-chrome": f"https://{extension_id}.chromiumapp.org/fogg-auth",
                }
            ),
            UAT_RUN_DIR=str(report),
            UAT_EXTENSION_DIR=str(extension),
            UAT_BROWSER_PROFILE=str(profile),
            UAT_SEED_IMAGES=str(path == TEMPLE_CAPTURE).lower(),
        )
        env.pop("UAT_BASE_URL", None)
        env.pop("UAT_LOGIN_EMAIL", None)
        env.pop("UAT_LOGIN_PASSWORD", None)
        if path in {TEMPLE_CAPTURE, DUPLICATE_IDEAS}:
            env["IDEAS_PUBLIC_NOMINATIM_ENABLED"] = "true"
            mode = nominatim_mode() if path == TEMPLE_CAPTURE else "fixture"
            if mode == "public":
                env["PROVIDER_GATEWAY_URL"] = os.environ.get("PROVIDER_GATEWAY_URL") or (
                    "http://127.0.0.1:18084"
                )
                token = os.environ.get("GATEWAY_SERVICE_TOKEN")
                local_settings = ROOT / ".data/gateway/service.env"
                if not token and local_settings.is_file():
                    token = next(
                        (
                            line.partition("=")[2]
                            for line in local_settings.read_text().splitlines()
                            if line.startswith("GATEWAY_SERVICE_TOKEN=")
                        ),
                        "",
                    )
                if not token:
                    raise RuntimeError("Live Nominatim UAT needs a configured provider gateway")
                env["GATEWAY_SERVICE_TOKEN"] = token
                env["NOMINATIM_PUBLIC_USER_AGENT"] = os.environ["UAT_NOMINATIM_LIVE_USER_AGENT"]
            else:
                env["PROVIDER_GATEWAY_URL"] = stack.enter_context(
                    nominatim_fixture(onsen=path == DUPLICATE_IDEAS)
                )
                env["GATEWAY_SERVICE_TOKEN"] = "uat-nominatim-fixture"
                env["NOMINATIM_PUBLIC_USER_AGENT"] = "Travel Assistant UAT fixture"
            env["NOMINATIM_PUBLIC_BASE_URL"] = "https://nominatim.openstreetmap.org"
            env["UAT_NOMINATIM_MODE"] = mode
        with (report / "artifacts/agent-startup.log").open("w") as log:
            api = subprocess.Popen(
                [
                    str(ROOT / ".venv/bin/python"),
                    "-m",
                    "uvicorn",
                    "record_chat_stream:app",
                    "--app-dir",
                    str(UAT / "scripts"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "28080",
                ],
                cwd=scratch,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            stack.callback(stop, api)
            if healthy() and api.poll() is not None:
                raise RuntimeError("UAT API port is already occupied")
            wait_for(lambda: api.poll() is not None or healthy(), "isolated API")
            if api.poll() is not None:
                raise RuntimeError(f"Isolated API failed. See {log.name}")
        if path == SIGNIN:
            register_signin_fixture(login_env)
        driver = Path("scripts") / path.relative_to(TESTS).with_suffix(".spec.ts")
        if not (UAT / driver).is_file():
            raise ValueError(f"Missing Playwright driver: {driver}")
        try:
            run(
                "npm",
                "--prefix",
                str(UAT),
                "test",
                "--",
                str(driver),
                *options,
                env={**env, **login_env},
            )
        finally:
            stop(api)
            trace_path = report / "artifacts/phoenix-spans.json"
            export_phoenix_spans(phoenix_url, phoenix_project, trace_path)
            streams = read_chat_streams(trace_path.with_name("chat-stream.jsonl"))
            (report / "artifacts/phoenix-timeline.txt").write_text(
                render_timeline(json.loads(trace_path.read_text(encoding="utf-8")))
                + render_chat_streams(streams),
                encoding="utf-8",
            )
            if path == DUPLICATE_IDEAS:
                run(
                    sys.executable,
                    str(UAT / "scripts/extension/duplicate-ideas-trace.py"),
                    str(report),
                )
        if target:
            run(
                "node",
                "--input-type=module",
                "-e",
                "import {parse} from 'yaml'; import {readFileSync} from 'node:fs';"
                "if (!parse(readFileSync(process.argv[1], 'utf8')).results.every("
                "step => step.outcome === 'pass')) process.exit(1);",
                str(report / "report.yaml"),
                cwd=UAT,
            )
            with tempfile.TemporaryDirectory(dir=STATE) as staging:
                snapshot = Path(staging) / "snapshot"
                snapshot.mkdir(mode=0o700)
                # PGMQ registers its queue tables as extension members, so a logical
                # dump can omit them. Snapshot the stopped cluster with the pinned image.
                run("docker", "stop", postgres, stdout=subprocess.DEVNULL)
                with (snapshot / "postgres.tar").open("wb") as dump:
                    run("docker", "cp", f"{postgres}:/var/lib/postgresql/data/.", "-", stdout=dump)
                run(*redis_cli, "SAVE")
                run("docker", "cp", f"{redis}:/data/dump.rdb", str(snapshot / "dump.rdb"))
                if profile.exists():
                    shutil.copytree(profile, snapshot / "browser", symlinks=True)
                else:
                    (snapshot / "browser").mkdir()
                if (scratch / ".data/captures").exists():
                    shutil.copytree(scratch / ".data/captures", snapshot / "captures")
                snapshot.rename(target)


def main():
    path = scenario_path(sys.argv[1])
    options = sys.argv[2:]
    overwrite = "--overwrite-last" in options
    options = [option for option in options if option != "--overwrite-last"]
    chain = scenario_chain(path)
    if options == ["--prepare-only"]:
        prepare(path, overwrite)
        return
    login_env = signin_environment(standalone=path == SIGNIN) if SIGNIN in chain else {}
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / "run.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for origin in (API, WEB):
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind(("127.0.0.1", int(origin.rsplit(":", 1)[1])))
        # The quota gateway is shared infrastructure and stays outside UAT cleanup.
        run(str(ROOT / "gateway/start.sh"), "--no-recreate")
        run("docker", "compose", "build", "postgres")
        image = output("docker", "image", "inspect", "fogg-postgres", "--format", "{{.Id}}")
        capture_menu_fixture = DUPLICATE_IDEAS in chain
        extension = STATE / ("extension-with-capture-menu" if capture_menu_fixture else "extension")
        run(
            "npm",
            "--prefix",
            "extensions",
            "run",
            "build:auth",
            env=dict(
                os.environ,
                FOGG_WEB_ORIGIN=WEB,
                FOGG_API_ORIGIN=API,
                FOGG_EXTENSION_CLIENT_ID="fogg-chrome",
                FOGG_EXTENSION_BUILD_DIR=str(extension),
            ),
        )
        if capture_menu_fixture:
            worker = extension / "background/service-worker.js"
            menu_fixture = UAT / "lib/context-menu-fixture.js"
            worker.write_bytes(menu_fixture.read_bytes() + b"\n" + worker.read_bytes())
        source = None
        for index, item in enumerate(chain):
            final = item == path
            target = STATE / checkpoint_key(
                chain[: index + 1],
                image,
                extension=extension,
                signin_email=login_env.get("UAT_LOGIN_EMAIL", ""),
            )
            if not final and target.is_dir():
                print(f"Reusing checkpoint for {item.relative_to(TESTS)}", flush=True)
            else:
                report = prepare(item, final and overwrite)
                try:
                    execute(
                        item,
                        options if final else ["--headed"],
                        source,
                        None if target.exists() else target,
                        image,
                        extension,
                        report,
                        login_env=(
                            login_env
                            if item == SIGNIN
                            else {
                                key: value
                                for key, value in login_env.items()
                                if key == "UAT_LOGIN_EMAIL"
                            }
                        ),
                    )
                finally:
                    run("node", str(UAT / "scripts/register-artifacts.mjs"), str(report))
            source = target


if __name__ == "__main__":
    main()
