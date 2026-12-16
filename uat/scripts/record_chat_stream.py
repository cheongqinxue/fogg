"""Record outgoing SSE bodies only in the isolated UAT API."""

import json
import os
import re
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from uuid import uuid4

from api.app import app as agent_app
from backend.ideas import worker
from backend.ideas.checks import FetchedResource, SafeHttpFetcher
from starlette.types import Receive, Scope, Send


class SeedImageFetcher(SafeHttpFetcher):
    """Serve filler media on the reserved fixture origin in isolated UAT."""

    async def fetch(self, url: str, *, max_bytes: int, byte_range: bool = False) -> FetchedResource:
        if re.fullmatch(
            r"https://media\.travel-assistant\.test/(ceramic-cup|film-camera|wool-scarf|desk-lamp)\.svg",
            url,
        ):
            image = (Path(__file__).resolve().parents[1] / "lib/seed-image.svg").read_bytes()
            return FetchedResource(200, "image/svg+xml", image, url)
        return await super().fetch(url, max_bytes=max_bytes, byte_range=byte_range)


if os.environ.get("UAT_SEED_IMAGES") == "true":
    worker.check_capture = partial(worker.check_capture, fetcher=SeedImageFetcher())


async def app(scope: Scope, receive: Receive, send: Send) -> None:
    """Forward the API unchanged and record successfully emitted chat SSE."""
    path = scope.get("path", "")
    target = (
        "extension"
        if path == "/v1/extension/chat/stream"
        else "web"
        if re.fullmatch(r"/v1/users/[^/]+/chat/stream", path)
        else None
    )
    if scope["type"] != "http" or scope.get("method") != "POST" or target is None:
        await agent_app(scope, receive, send)
        return

    destination = Path(os.environ["UAT_RUN_DIR"]) / "artifacts/chat-stream.jsonl"
    stream_id = uuid4().hex
    recording = False

    async def record_send(message):
        nonlocal recording
        await send(message)
        kind = message["type"]
        if kind == "http.response.start":
            content_type = dict(message.get("headers", ())).get(b"content-type", b"")
            recording = content_type.split(b";", 1)[0] == b"text/event-stream"
            event = {"kind": "start", "status": message["status"]}
        elif kind == "http.response.body":
            event = (
                {
                    "kind": "body",
                    "body": message.get("body", b"").decode("utf-8"),
                    "more_body": message.get("more_body", False),
                }
                if recording
                else {}
            )
        else:
            return
        if recording:
            row = {
                "stream_id": stream_id,
                "target": target,
                "time": datetime.now(UTC).isoformat(),
                **event,
            }
            with destination.open("a", encoding="utf-8") as output:
                output.write(json.dumps(row, ensure_ascii=False) + "\n")

    await agent_app(scope, receive, record_send)
