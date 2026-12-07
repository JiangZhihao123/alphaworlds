"""HTTP entry point for the human site, signed downloads and Remote MCP."""

import json
import logging
import os
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import MutableHeaders

from . import identity, mcp_consent, research, storage, traffic
from .db import get_engine
from .errors import ServiceError
from .mcp_server import create_mcp


SCHEMA_HEAD = "0010_account_blind"
logger = logging.getLogger("uvicorn.error")
STATUS = {
    "UNAUTHORIZED": 401, "FORBIDDEN": 403, "NOT_FOUND": 404, "VALIDATION_ERROR": 422,
    "CONFLICT": 409, "RATE_LIMITED": 429, "NO_WORLD_AVAILABLE": 409, "NOT_READY": 409,
    "TRUTH_UNAVAILABLE": 403, "INVALID_SUBMISSION": 422, "RESOURCE_LIMIT": 422,
    "INTERNAL_RETRYABLE": 503,
}


class AccessLogFilter(logging.Filter):
    """Omit traffic collector peers and keep signed tickets and OAuth codes out of access logs."""

    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5 and isinstance(record.args[2], str):
            peer, method, target, version, status = record.args
            path = target.split("?", 1)[0]
            if path == "/internal/traffic/view":
                return False
            record.args = (peer, method, path, version, status)
        return True


class ResponsePolicy:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        trace = str(uuid4())
        scope.setdefault("state", {})["trace_id"] = trace
        started = time.monotonic()
        status = 500

        async def send_with_policy(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = message.setdefault("headers", [])
                headers.extend([(b"x-request-id", trace.encode()), (b"x-content-type-options", b"nosniff"),
                                (b"x-robots-tag", b"noindex")])
                policy = MutableHeaders(scope=message)
                # Native HTML form POSTs need a same-origin Origin header for the session CSRF check.
                policy["Referrer-Policy"] = (
                    "same-origin" if scope["path"] == "/oauth/consent" and scope["method"] == "GET" else "no-referrer"
                )
                if scope["path"] == "/oauth/consent":
                    policy["Cache-Control"] = "private, no-store"
                elif not any(name.lower() == b"cache-control" for name, _ in headers):
                    headers.append((b"cache-control", b"private, no-store"))
            await send(message)

        try:
            await self.app(scope, receive, send_with_policy)
        finally:
            if scope["path"] not in ("/health/live", "/health/ready"):
                # Log categories, not user-provided URLs, query strings or research submissions.
                category = scope["path"].split("/", 2)[1]
                logger.info(json.dumps({"event": "http", "trace_id": trace,
                                        "surface": category if category in {"mcp", "internal", "downloads"} else "other",
                                        "status": status, "latency_ms": round(1000 * (time.monotonic() - started))}))


def create_app() -> FastAPI:
    public_url = os.getenv("PUBLIC_BASE_URL")
    if os.getenv("AW_ENV") == "production":
        parsed = urlsplit(public_url or "")
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
            raise RuntimeError("Production requires an HTTPS public origin")
        storage._backend()
    transport = create_mcp(public_url=public_url)

    @asynccontextmanager
    async def lifespan(app):
        access = logging.getLogger("uvicorn.access")
        log_filter = AccessLogFilter()
        access.addFilter(log_filter)
        try:
            async with transport.session_manager.run():
                yield
        finally:
            access.removeFilter(log_filter)

    app = FastAPI(title="AlphaWorlds", version="0.1.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.add_middleware(ResponsePolicy)
    app.router.routes.extend(transport.routes)
    app.include_router(mcp_consent.router)
    app.include_router(identity.router)
    app.include_router(research.router)
    app.include_router(storage.router)
    app.include_router(traffic.router)

    @app.exception_handler(ServiceError)
    async def business_error(request: Request, exc: ServiceError):
        headers = {"Retry-After": str(exc.retry_after_seconds)} if exc.retry_after_seconds else {}
        return JSONResponse(status_code=STATUS.get(exc.code, 500), headers=headers, content={
            "error": {"code": exc.code, "message": exc.message, "retryable": exc.retryable},
            "trace_id": request.state.trace_id,
        })

    @app.get("/health/live")
    def live():
        return {"status": "alive"}

    @app.get("/health/ready")
    def ready():
        try:
            with get_engine().connect() as connection:
                revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
        except SQLAlchemyError:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        if revision != SCHEMA_HEAD:
            return JSONResponse({"status": "migration_required"}, status_code=503)
        return {"status": "ready", "schema": revision}

    return app


app = create_app()
