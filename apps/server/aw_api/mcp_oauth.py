"""Native MCP OAuth endpoints. The SDK implements DCR, authorization codes and PKCE."""

import hashlib
import hmac
import re
import secrets
from json import JSONDecodeError

from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.register import RegistrationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import AuthenticationError
from mcp.server.auth.provider import construct_redirect_uri
from mcp.server.auth.routes import build_metadata, cors_middleware, create_protected_resource_routes
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.server.transport_security import RequestBodyLimitMiddleware
from pydantic import AnyHttpUrl
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .identity_auth import OAUTH_AGE, SCOPES, consent_cookie_name, cookie_settings, rate_limit
from .mcp_oauth_store import OAuthStore


def oauth_error(code: str, message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": code, "error_description": message}, status)


class ClientAuthentication:
    """SDK client-auth hook using a digest of the DCR secret, including public native clients."""

    def __init__(self, provider: OAuthStore):
        self.provider = provider

    async def authenticate_request(self, request: Request):
        form = await request.form()
        client = await self.provider.get_client(form.get("client_id", ""))
        if client is None or "authorization" in request.headers:
            raise AuthenticationError("Invalid client authentication.")
        secret = form.get("client_secret")
        if client.token_endpoint_auth_method == "none":
            if secret is not None:
                raise AuthenticationError("Public clients authenticate with PKCE.")
        elif not secret or not hmac.compare_digest(hashlib.sha256(secret.encode()).digest(), client.secret_digest):
            raise AuthenticationError("Invalid client authentication.")
        return client


def create_oauth_routes(origin: str, store: OAuthStore) -> list[Route]:
    issuer, resource = AnyHttpUrl(origin), AnyHttpUrl(store.resource)
    options = ClientRegistrationOptions(enabled=True, valid_scopes=list(SCOPES), default_scopes=list(SCOPES))
    registration = RegistrationHandler(store, options)
    client_auth = ClientAuthentication(store)
    tokens = TokenHandler(store, client_auth)
    metadata = build_metadata(issuer, None, options, RevocationOptions(enabled=True))
    metadata.token_endpoint_auth_methods_supported = metadata.revocation_endpoint_auth_methods_supported = [
        "none", "client_secret_post",
    ]
    metadata.client_id_metadata_document_supported = False

    async def as_metadata(request):
        return JSONResponse({**metadata.model_dump(mode="json", exclude_none=True),
                             "authorization_response_iss_parameter_supported": True})

    async def limit(request, action):
        peer = request.client.host if request.client else "unknown"
        await run_in_threadpool(rate_limit, "mcp-oauth:" + peer, action, 60)

    async def register(request):
        await limit(request, "register")
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return oauth_error("invalid_client_metadata", "Send client metadata as JSON.")
        try:
            return await registration.handle(request)
        except (JSONDecodeError, UnicodeDecodeError):
            return oauth_error("invalid_client_metadata", "Invalid JSON registration.")

    async def authorize(request):
        await limit(request, "authorize")
        if request.method == "POST" and not urlencoded(request):
            return oauth_error("invalid_request", "Send URL-encoded authorization parameters.")
        params = request.query_params if request.method == "GET" else await request.form()
        if len(params) != len(params.multi_items()) or params.get("code_challenge_method") != "S256":
            return oauth_error("invalid_request", "Supply distinct OAuth parameters and explicit S256 PKCE.")
        nonce = secrets.token_urlsafe(32)
        flow = OAuthStore(origin, nonce)
        response = await AuthorizationHandler(flow).handle(request)
        if flow.request_id is not None:
            response.set_cookie(consent_cookie_name(), nonce, max_age=OAUTH_AGE, path="/",
                                httponly=True, secure=cookie_settings()[1], samesite="lax")
        elif "location" in response.headers:
            # All SDK error redirects at this point have passed NativeClient.validate_redirect_uri.
            response.headers["location"] = construct_redirect_uri(response.headers["location"], iss=store.issuer)
        return response

    async def token(request):
        if not urlencoded(request):
            return oauth_error("invalid_request", "Send a URL-encoded token request.")
        form = await request.form()
        if len(form) != len(form.multi_items()):
            return oauth_error("invalid_request", "OAuth parameters must occur once.")
        if form.get("resource") != store.resource and not (
            form.get("grant_type") == "refresh_token" and "resource" not in form
        ):
            return oauth_error("invalid_target", "The token is bound to the AlphaWorlds MCP resource.")
        if form.get("grant_type") == "authorization_code" and not re.fullmatch(
            r"[a-zA-Z0-9._~-]{43,128}", form.get("code_verifier", "")
        ):
            return oauth_error("invalid_grant", "Invalid PKCE verifier.")
        return await tokens.handle(request)

    async def revoke(request):
        if not urlencoded(request):
            return oauth_error("invalid_request", "Send a URL-encoded revocation request.")
        form = await request.form()
        if len(form) != len(form.multi_items()) or not form.get("token"):
            return oauth_error("invalid_request", "Supply a token to revoke.")
        try:
            client = await client_auth.authenticate_request(request)
        except AuthenticationError as exc:
            return oauth_error("invalid_client", exc.message, 401)
        await store.revoke(client.client_id, form["token"])
        return Response(status_code=200)

    routes = create_protected_resource_routes(resource, [issuer], list(SCOPES), resource_name="AlphaWorlds")
    routes.append(Route("/.well-known/oauth-protected-resource", routes[0].app, methods=["GET", "OPTIONS"]))
    routes.append(Route("/.well-known/oauth-authorization-server", cors_middleware(as_metadata, ["GET", "OPTIONS"]),
                        methods=["GET", "OPTIONS"]))
    routes.append(Route("/authorize", authorize, methods=["GET", "POST"]))
    for path, handler in (("/register", register), ("/token", token), ("/revoke", revoke)):
        routes.append(Route(path, cors_middleware(handler, ["POST", "OPTIONS"]), methods=["POST", "OPTIONS"]))
    for route in routes:
        route.app = RequestBodyLimitMiddleware(route.app, 16 * 1024)
    return routes


def urlencoded(request: Request) -> bool:
    return request.headers.get("content-type", "").split(";")[0].lower() == "application/x-www-form-urlencoded"
