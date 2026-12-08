"""Official MCP Streamable HTTP endpoint for the AlphaWorlds research service."""

import json
import logging
from dataclasses import dataclass
from time import monotonic
from uuid import UUID, uuid4

from anyio import to_thread
from mcp import types
from mcp.server import Server
from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend, RequireAuthMiddleware
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.routes import build_resource_metadata_url
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecurityMiddleware, TransportSecuritySettings
from mcp.shared.exceptions import McpError
from pydantic import AnyHttpUrl, ValidationError
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.requests import HTTPConnection
from starlette.responses import Response
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from aw_api import identity, research
from aw_api.errors import ServiceError
from aw_api.mcp_oauth import create_oauth_routes
from aw_api.mcp_oauth_store import OAuthStore
from aw_api.research_models import TOOL_MODELS

logger = logging.getLogger("uvicorn.error").getChild("mcp")
SCHEMA_VERSION = "1.0"
INSTRUCTIONS = (
    "AlphaWorlds is a research environment for testing whether an AI Agent can discover predictive signals "
    "in simulated financial markets. Controlled worlds are fully synthetic. Realistic worlds simulate prices "
    "using historical market statistics. When asked what AlphaWorlds does, explain this in the user's language "
    "without allocating a world. For training requested by the user, call get_world with mode=training "
    "and a fresh request_id. Leave world_type unset unless the user chose one. If training is interrupted, "
    "read research history and resume an unfinished training assignment by assignment_id. "
    "Read get_world_schema, download and verify "
    "the observations, then research locally using only information available at prediction time. "
    "Use submit_discovery, poll get_evaluation, and once completed read get_feedback to explain what the method "
    "found or missed. Insufficient evidence is a valid result. Blind evaluations reveal only eligible cohort "
    "aggregates. The user controls local compute, model costs and whether to start further research."
)
TOOL_DESCRIPTIONS = {
    "get_world": (
        "Get an unseen market for research in simulated financial markets. Default training prefers Controlled and "
        "uses Realistic when needed. "
        "Set world_type to require that domain. Blind mode reserves a cohort and releases eligible aggregates. "
        "Supply assignment_id to refresh an existing download."
    ),
    "get_world_schema": "Read an assignment's observation fields, time availability rules and predictor contract before research.",
    "submit_discovery": (
        "Submit a conclusion and evidence for asynchronous evaluation on held-out data. A found decision needs "
        "a predictor. An expression uses {op:'feature',name:'feature_00'} for a column. Unary operators such "
        "as tanh take arg, while binary operators such as mul take args with two expressions."
    ),
    "get_evaluation": "Poll evaluation_id for completion, or pass batch_id to read blind cohort progress and eligible results.",
    "get_feedback": "After training completes, read the known signal and diagnostics to explain successes and errors. Training only.",
    "record_evolution": "After changing the research method locally, record a new Agent version for an independent retest.",
    "get_research_history": "Read this Agent's assignments, results and version history. A new Agent can have no assignments.",
}
WRITE_TOOLS = frozenset({"get_world", "submit_discovery", "record_evolution"})


def _redact_protocol_log(record: logging.LogRecord) -> bool:
    # MCP 1.30 logs raw rejected headers and malformed JSON-RPC parameters.
    # Keep the failure category without logging predictor source or header values.
    prefixes = ()
    if record.name == "mcp.server.transport_security":
        prefixes = ("Invalid Host header", "Invalid Origin header", "Invalid Content-Type header")
    elif record.name == "mcp.server.lowlevel.server":
        prefixes = ("Received message", "Received exception from stream")
    elif record.pathname.endswith("/mcp/shared/session.py"):
        prefixes = (
            "Failed to validate request", "Failed to validate notification", "Message that failed validation",
            "Unhandled exception in receive loop",
        )
    for prefix in prefixes:
        if record.getMessage().startswith(prefix + ":"):
            record.msg, record.args = prefix, ()
            record.exc_info = record.exc_text = None
            break
    return True


class AgentTokenVerifier(TokenVerifier):
    def __init__(self, oauth: OAuthStore | None):
        self.oauth = oauth

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            if self.oauth and token.startswith("awo_"):
                return await self.oauth.load_access_token(token)
            principal = await to_thread.run_sync(identity.authenticate_agent_credential, token)
        except ServiceError as error:
            if error.code == "UNAUTHORIZED":
                return None
            logger.error("mcp_auth_failed error_code=%s", error.code)
            raise HTTPException(503, "Credential verification is temporarily unavailable.") from None
        except Exception as error:
            logger.error("mcp_auth_failed error_type=%s", type(error).__name__)
            raise HTTPException(503, "Credential verification is temporarily unavailable.") from None
        return AccessToken(
            token=token,
            client_id=str(principal.agent_id),
            subject=str(principal.agent_id),
            resource=self.oauth.resource if self.oauth else None,
            scopes=sorted(principal.scopes),
            expires_at=int(principal.expires_at.timestamp()) if principal.expires_at is not None else None,
        )


def _security_settings(public_url: str | None) -> TransportSecuritySettings:
    if public_url is None:
        loopbacks = ["localhost", "127.0.0.1", "[::1]"]
        hosts = [entry for host in loopbacks for entry in (host, f"{host}:*")]
        origins = [f"http://{host}" for host in hosts]
    else:
        url = AnyHttpUrl(public_url)
        if (
            url.path not in ("", "/", None) or url.query is not None or url.fragment is not None
            or url.username is not None or url.password is not None
            or (url.scheme == "http" and url.host not in {"localhost", "127.0.0.1", "[::1]"})
        ):
            raise ValueError("The MCP public URL must be an HTTP(S) origin.")
        origin = str(url).rstrip("/")
        host = origin.split("://", 1)[1]
        hosts = [host]
        origins = [origin]
    return TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins)


class MCPTransport:
    """Validate request authority before the SDK verifies the Bearer token."""

    def __init__(self, app: ASGIApp, security: TransportSecuritySettings, *, cache_control: str = "no-store"):
        self.app = app
        self.security = TransportSecurityMiddleware(security)
        self.cache_control = cache_control

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = self.cache_control
            await send(message)

        request = HTTPConnection(scope)
        hosts = request.headers.getlist("host")
        origins = request.headers.getlist("origin")
        if len(hosts) != 1:
            response = Response("Invalid Host header", status_code=421)
        elif len(origins) > 1 or origins == [""]:
            response = Response("Invalid Origin header", status_code=403)
        else:
            response = await self.security.validate_request(request)
        if response is not None:
            await response(scope, receive, no_store)
            return
        try:
            await self.app(scope, receive, no_store)
        except HTTPException as error:
            await Response(error.detail, error.status_code, headers=error.headers)(scope, receive, no_store)


def _tool_result(payload: dict) -> types.ServerResult:
    text = json.dumps(payload, ensure_ascii=True, allow_nan=False)
    return types.ServerResult(
        types.CallToolResult(
            content=[types.TextContent(type="text", text=text)],
            structuredContent=payload,
            isError=not payload["ok"],
        ),
    )


def _tool_error(trace_id: str, error: ServiceError) -> types.ServerResult:
    detail = {"code": error.code, "message": error.message, "retryable": error.retryable}
    if error.retry_after_seconds is not None:
        detail["retry_after_seconds"] = error.retry_after_seconds
    return _tool_result(
        {"ok": False, "schema_version": SCHEMA_VERSION, "trace_id": trace_id, "error": detail},
    )


def _research_server() -> Server:
    server = Server("AlphaWorlds", version="0.1.0", instructions=INSTRUCTIONS)
    tools = [
        types.Tool(
            name=name,
            description=description,
            inputSchema=TOOL_MODELS[name].model_json_schema(),
            annotations=types.ToolAnnotations(readOnlyHint=name not in WRITE_TOOLS),
        )
        for name, description in TOOL_DESCRIPTIONS.items()
    ]

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return tools

    async def call_tool(request: types.CallToolRequest) -> types.ServerResult:
        name = request.params.name
        if name not in TOOL_DESCRIPTIONS:
            raise McpError(types.ErrorData(code=types.INVALID_PARAMS, message="Unknown tool."))

        http_request = server.request_context.request
        trace_id = getattr(http_request.state, "trace_id", None) or str(uuid4())
        started = monotonic()
        error_code = None
        try:
            # The authenticated principal is taken from this HTTP request's SDK context.
            principal = http_request.user.access_token
            required_scope = "research:write" if name in WRITE_TOOLS else "research:read"
            if required_scope not in principal.scopes:
                raise ServiceError("FORBIDDEN", f"This tool requires the {required_scope} scope.")
            try:
                arguments = TOOL_MODELS[name].model_validate(request.params.arguments or {})
            except ValidationError:
                raise ServiceError("VALIDATION_ERROR", "Invalid tool arguments. See the tool's input schema.") from None
            data = await to_thread.run_sync(
                research.call_tool,
                UUID(principal.subject),
                name,
                arguments.model_dump(mode="json", exclude_unset=True),
            )
            return _tool_result({"ok": True, "schema_version": SCHEMA_VERSION, "trace_id": trace_id, "data": data})
        except ServiceError as error:
            error_code = error.code
            return _tool_error(trace_id, error)
        except Exception as error:
            # Exception strings can contain internal SQL, source or signed URLs.
            error_code = "INTERNAL_RETRYABLE"
            logger.error("mcp_tool_failed trace_id=%s error_type=%s", trace_id, type(error).__name__)
            error = ServiceError(error_code, "The research service is temporarily unavailable.", retryable=True)
            return _tool_error(trace_id, error)
        finally:
            logger.info(
                "mcp_tool trace_id=%s tool=%s error_code=%s duration_ms=%.1f",
                trace_id, name, error_code, (monotonic() - started) * 1000,
            )

    # The generic tool decorator converts every McpError into a tool result. Use
    # the low-level request handler to preserve JSON-RPC errors for unknown tools.
    server.request_handlers[types.CallToolRequest] = call_tool
    return server


@dataclass
class MCPMount:
    routes: list[Route]
    session_manager: StreamableHTTPSessionManager


def create_mcp(*, public_url: str | None = None) -> MCPMount:
    """Extend the API's routes and run session_manager.run() in its lifespan."""
    logging.getLogger().addFilter(_redact_protocol_log)
    logging.getLogger("mcp.server.transport_security").addFilter(_redact_protocol_log)
    logging.getLogger("mcp.server.lowlevel.server").addFilter(_redact_protocol_log)
    manager = StreamableHTTPSessionManager(_research_server(), json_response=True, stateless=True)

    async def handle_request(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["method"] != "POST":
            response = Response(status_code=405, headers={"Allow": "POST"})
            await response(scope, receive, send)
            return
        await manager.handle_request(scope, receive, send)

    security = _security_settings(public_url)
    oauth = OAuthStore(public_url) if public_url else None
    resource = AnyHttpUrl(oauth.resource) if oauth else None
    protected = RequireAuthMiddleware(handle_request, required_scopes=[],
                                      resource_metadata_url=build_resource_metadata_url(resource) if resource else None)
    backend = BearerAuthBackend(AgentTokenVerifier(oauth), resource_server_url=resource)
    transport = MCPTransport(AuthenticationMiddleware(protected, backend=backend), security)
    routes = [Route("/mcp", transport), Route("/mcp/", Response(status_code=404))]
    if oauth:
        for route in create_oauth_routes(public_url, oauth):
            route.app = MCPTransport(route.app, security, cache_control="private, no-store")
            routes.append(route)
    return MCPMount(routes, manager)
