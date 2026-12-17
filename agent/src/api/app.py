"""FastAPI wrapper around the compiled LangGraph ReAct agent."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from backend.accounts import seed_debug_account
from backend.database import init_database, shutdown_database
from backend.ideas import IdeasWorker
from backend.itineraries import ItineraryIndexing, backfill_itinerary_indexing
from backend.messages import MessageIndexing, backfill_checkpoint_transcripts
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from master import agent as agent_module
from utils.authorization import AuthorizationDenied, request_credentials
from utils.checkpointing import get_checkpointer, init_checkpointer, shutdown_checkpointer
from utils.kms import close_kms_client
from utils.logging_config import audit_event, configure_logging, log_event, should_audit_request
from utils.provider_gateway import close_provider_gateway_client
from utils.redis_client import close_async_redis_clients
from utils.request_context import request_account_id, request_id_context
from utils.settings import get_settings
from utils.tracing import init_tracing, shutdown_tracing

from api.dev_reset import dev_reset_enabled
from api.routes.dev import router as dev_router
from api.routes.v1 import router as v1_router

configure_logging()

_lifecycle_logger = logging.getLogger("fogg.lifecycle")
_http_logger = logging.getLogger("fogg.http")
_UUID_IN_PATH = re.compile(
    r"(?i)(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])"
)


def _safe_request_path(path: str) -> str:
    """Keep endpoint names while removing UUID values from path logs."""
    return _UUID_IN_PATH.sub("{id}", path)


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    workers_stop = asyncio.Event()
    workers: list[asyncio.Task[None]] = []
    try:
        init_tracing()
        await init_database()
        await seed_debug_account()
        await init_checkpointer()
        await backfill_checkpoint_transcripts(get_checkpointer())
        await backfill_itinerary_indexing()
        agent_module.reset_graph_for_tests()
        agent_module.get_graph()
        for worker in (IdeasWorker(), MessageIndexing(), ItineraryIndexing()):
            workers.append(asyncio.create_task(worker.run(workers_stop), name=worker.queue))
        log_event(
            _lifecycle_logger,
            logging.INFO,
            "service.ready",
            "FOGG API service is ready",
            service="agent-api",
            status="healthy",
        )
        yield
    finally:
        workers_stop.set()
        if workers:
            _, pending = await asyncio.wait(workers, timeout=10)
            for task in pending:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
        await shutdown_tracing()
        await shutdown_checkpointer()
        await shutdown_database()
        await close_kms_client()
        await close_provider_gateway_client()
        await close_async_redis_clients()


app = FastAPI(title="Travel agent API", version="0.1.0", lifespan=_lifespan)


@app.exception_handler(AuthorizationDenied)
async def authorization_denied(_request: Request, _exc: AuthorizationDenied):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=401,
        content={"detail": "Authentication is required or has expired"},
        headers={"WWW-Authenticate": "Bearer"},
    )


@app.middleware("http")
async def log_http_requests(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Trace request arrival/completion in development; audit selected actions everywhere."""
    request_id = uuid4().hex
    request_token = request_id_context.set(request_id)
    credentials_token = request_credentials.set(None)
    account_token = request_account_id.set(None)
    elapsed_start = time.perf_counter()
    path = _safe_request_path(request.url.path)
    method = request.method.upper()
    status_code = 500
    if _http_logger.isEnabledFor(logging.DEBUG):
        log_event(
            _http_logger,
            logging.DEBUG,
            "api.request.received",
            "HTTP request received",
            method=method,
            path=path,
        )
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    except Exception as exc:
        log_event(
            _http_logger,
            logging.DEBUG,
            "api.request.failed",
            "HTTP request raised an unhandled exception",
            method=method,
            path=path,
            error_type=type(exc).__name__,
        )
        raise
    finally:
        route = request.scope.get("route")
        route_path = getattr(route, "path", path)
        actor_account_id = getattr(request.state, "account_id", None)
        if _http_logger.isEnabledFor(logging.DEBUG):
            log_event(
                _http_logger,
                logging.DEBUG,
                "api.request.completed",
                "HTTP request completed",
                method=method,
                path=route_path,
                status_code=status_code,
                duration_ms=round((time.perf_counter() - elapsed_start) * 1000, 3),
            )
        if should_audit_request(method, route_path, status_code):
            outcome = (
                "denied"
                if status_code in {401, 403}
                else ("success" if status_code < 400 else "error")
            )
            audit_event(
                action=method,
                resource=route_path,
                outcome=outcome,
                status_code=status_code,
                actor_account_id=actor_account_id,
            )
        request_id_context.reset(request_token)
        request_credentials.reset(credentials_token)
        request_account_id.reset(account_token)


def _cors_origins() -> list[str]:
    return get_settings().cors_origins


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(v1_router)
if dev_reset_enabled():
    app.include_router(dev_router)
