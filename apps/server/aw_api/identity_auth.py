"""Browser identity and scoped credentials for the Remote MCP adapter."""

import hashlib
import hmac
import os
import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit
from uuid import UUID

from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.httpx_client import OAuth2Client
from fastapi import Depends, HTTPException, Request, Response
from httpx import HTTPError
from mcp.server.auth.provider import construct_redirect_uri
from pydantic import AnyHttpUrl
from sqlalchemy import Connection, text
from starlette.responses import RedirectResponse

from aw_api.db import get_engine
from aw_api.errors import ServiceError

GITHUB_AUTHORIZE = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN = "https://github.com/login/oauth/access_token"
GITHUB_USER = "https://api.github.com/user"
CALLBACK_PATH = "/internal/auth/github/callback"
SESSION_AGE = 7 * 24 * 60 * 60
OAUTH_AGE = 10 * 60
READ_SCOPE = "research:read"
WRITE_SCOPE = "research:write"
SCOPES = (READ_SCOPE, WRITE_SCOPE)
OPAQUE_SECRET = re.compile(r"[a-zA-Z0-9_-]{43}")


@dataclass(frozen=True)
class User:
    id: UUID
    username: str
    display_name: str
    role: str


@dataclass(frozen=True)
class AgentPrincipal:
    id: UUID
    agent_id: UUID
    scopes: frozenset[str]
    expires_at: datetime | None


def digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode("ascii")).digest()


def public_origin() -> str:
    try:
        url = urlsplit(os.environ.get("PUBLIC_BASE_URL", ""))
        host = url.hostname
        port = url.port
        local = host in {"localhost", "127.0.0.1", "::1"}
        if (
            not host or not re.fullmatch(r"[a-z0-9.:-]+", host)
            or not (url.scheme == "https" or url.scheme == "http" and local)
            or url.username is not None or url.password is not None
            or url.path not in {"", "/"} or url.query or url.fragment
        ):
            raise ValueError
    except ValueError:
        raise HTTPException(503, "The site's public origin is not configured.") from None
    address = f"[{host}]" if ":" in host else host
    default_port = 443 if url.scheme == "https" else 80
    authority = f"{address}:{port}" if port is not None and port != default_port else address
    return f"{url.scheme}://{authority}"


def cookie_settings() -> tuple[str, bool]:
    secure = public_origin().startswith("https://")
    return ("__Host-aw_session" if secure else "aw_session"), secure


def set_browser_cookie(response: Response, token: str, max_age: int) -> None:
    name, secure = cookie_settings()
    response.set_cookie(name, token, max_age=max_age, path="/", httponly=True, secure=secure, samesite="lax")


def clear_browser_cookie(response: Response) -> None:
    name, secure = cookie_settings()
    response.delete_cookie(name, path="/", httponly=True, secure=secure, samesite="lax")


def browser_token(request: Request) -> str | None:
    name, _ = cookie_settings()
    token = request.cookies.get(name, "")
    return token if OPAQUE_SECRET.fullmatch(token) else None


def consent_cookie_name() -> str:
    return ("__Host-" if cookie_settings()[1] else "") + "aw_mcp_consent"


def consent_browser_digest(request: Request) -> bytes | None:
    nonce = request.cookies.get(consent_cookie_name(), "")
    return digest(nonce) if OPAQUE_SECRET.fullmatch(nonce) else None


def consent_path(request_id: UUID) -> str:
    return f"/oauth/consent?request_id={request_id}"


def consent_callback(params: dict, **outcome: str) -> Response:
    location = construct_redirect_uri(params["redirect_uri"], state=params["state"],
                                      iss=str(AnyHttpUrl(public_origin())), **outcome)
    response = RedirectResponse(location, status_code=303)
    response.delete_cookie(consent_cookie_name(), path="/", secure=cookie_settings()[1], httponly=True, samesite="lax")
    return response


def csrf_for(token: str) -> str:
    return hashlib.sha256(b"alphaworlds:csrf\0" + token.encode("ascii")).hexdigest()


def optional_user(request: Request) -> User | None:
    token = browser_token(request)
    if token is None:
        return None
    with get_engine().connect() as conn:
        row = conn.execute(text("""
            SELECT u.id, u.username, u.display_name, u.role
            FROM web_sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token_digest = :digest AND s.expires_at > clock_timestamp() AND u.status = 'active'
        """), {"digest": digest(token)}).mappings().one_or_none()
    return User(**row) if row is not None else None


def require_user(request: Request) -> User:
    user = optional_user(request)
    if user is None:
        raise HTTPException(401, "Sign in to continue.")
    return user


def require_csrf(request: Request) -> User:
    values = request.headers.getlist("x-csrf-token")
    return check_browser_csrf(request, values[0] if len(values) == 1 else "")


def check_browser_csrf(request: Request, value: str) -> User:
    if request.headers.getlist("origin") != [public_origin()]:
        raise HTTPException(403, "This request must come from the AlphaWorlds site.")
    user = require_user(request)
    token = browser_token(request)
    if token is None or not re.fullmatch(r"[0-9a-f]{64}", value) or not hmac.compare_digest(value, csrf_for(token)):
        raise HTTPException(403, "The security token is invalid. Reload the page and try again.")
    return user


def check_admin(user: User) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Administrator access is required.")
    return user


def require_admin(request: Request) -> User:
    return check_admin(require_user(request))


def require_admin_csrf(request: Request) -> User:
    return check_admin(require_csrf(request))


def lock_actor(conn: Connection, user: User, *, admin: bool = False) -> None:
    role = conn.execute(text("""
        SELECT role FROM users WHERE id = :id AND status = 'active' FOR UPDATE
    """), {"id": user.id}).scalar_one_or_none()
    if role is None or (admin and role != "admin"):
        raise HTTPException(403, "Your account cannot perform this action.")


def rate_limit(actor: UUID | str, action: str, per_minute: int) -> None:
    with get_engine().begin() as conn:
        if isinstance(actor, UUID) and not conn.execute(text("""
            SELECT 1 FROM users WHERE id = :id AND status = 'active' FOR KEY SHARE
        """), {"id": actor}).scalar_one_or_none():
            raise HTTPException(403, "Your account cannot perform this action.")
        hit = conn.execute(text("""
            INSERT INTO identity_rate_limits (actor, action, window_end, hits)
            VALUES (:actor, :action, clock_timestamp() + interval '1 minute', 1)
            ON CONFLICT (actor, action) DO UPDATE SET
                hits = CASE WHEN identity_rate_limits.window_end <= clock_timestamp()
                    THEN 1 ELSE identity_rate_limits.hits + 1 END,
                window_end = CASE WHEN identity_rate_limits.window_end <= clock_timestamp()
                    THEN EXCLUDED.window_end ELSE identity_rate_limits.window_end END
            WHERE identity_rate_limits.window_end <= clock_timestamp()
                OR identity_rate_limits.hits < :limit
            RETURNING hits
        """), {"actor": str(actor), "action": action, "limit": per_minute}).scalar_one_or_none()
    if hit is None:
        raise HTTPException(429, "Too many requests. Try again in a minute.", headers={"Retry-After": "60"})


def authenticate_agent_credential(token: str) -> AgentPrincipal:
    if not token.startswith("aw_") or not OPAQUE_SECRET.fullmatch(token[3:]):
        raise ServiceError("UNAUTHORIZED", "Invalid or expired Agent credential.")
    with get_engine().begin() as conn:
        row = conn.execute(text("""
            UPDATE agent_credentials c SET last_used_at = clock_timestamp()
            FROM agents a JOIN users u ON u.id = a.owner_id
            WHERE a.id = c.agent_id AND c.token_digest = :digest AND c.revoked_at IS NULL
                AND (c.expires_at IS NULL OR c.expires_at > clock_timestamp()) AND u.status = 'active'
            RETURNING c.id, c.agent_id, c.scopes, c.expires_at
        """), {"digest": digest(token)}).mappings().one_or_none()
    if row is None:
        raise ServiceError("UNAUTHORIZED", "Invalid or expired Agent credential.")
    return AgentPrincipal(row.id, row.agent_id, frozenset(row.scopes), row.expires_at)


def authenticate_agent(token: str, scope: str | None = None) -> UUID:
    principal = authenticate_agent_credential(token)
    if scope is not None and scope not in principal.scopes:
        raise ServiceError("FORBIDDEN", "The Agent credential does not have the required scope.")
    return principal.agent_id


def github_client() -> OAuth2Client:
    client_id = os.environ.get("GITHUB_CLIENT_ID")
    client_secret = os.environ.get("GITHUB_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise HTTPException(503, "GitHub sign-in is not configured.")
    return OAuth2Client(
        client_id, client_secret, token_endpoint_auth_method="client_secret_post",
        redirect_uri=public_origin() + CALLBACK_PATH, code_challenge_method="S256", timeout=10,
        headers={"Accept": "application/json", "User-Agent": "AlphaWorlds"}, trust_env=False,
    )


def start_github(request: Request, mcp_request: UUID | None = None) -> Response:
    origin = request.headers.getlist("origin")
    if (origin and origin != [public_origin()]) or request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
        raise HTTPException(403, "Start sign-in from the AlphaWorlds site.")
    if optional_user(request) is not None:
        return RedirectResponse(consent_path(mcp_request) if mcp_request else "/connect", status_code=303)
    peer = request.client.host if request.client else "unknown"
    rate_limit(f"oauth:{peer}", "login", 30)
    token, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with github_client() as client:
        url, state = client.create_authorization_url(GITHUB_AUTHORIZE, state=secrets.token_urlsafe(32), code_verifier=verifier)
    previous = browser_token(request)
    with get_engine().begin() as conn:
        if mcp_request is not None:
            bound = conn.execute(text("""
                UPDATE mcp_oauth_requests SET login_digest = :login
                WHERE id = :id AND browser_digest = :browser AND session_digest IS NULL
                  AND expires_at > clock_timestamp() RETURNING id
            """), {"id": mcp_request, "browser": consent_browser_digest(request), "login": digest(token)}).scalar()
            if bound is None:
                raise HTTPException(400, "This authorization request has expired. Restart login in your MCP client.")
        for table in ("web_sessions", "identity_rate_limits"):
            expiry = "expires_at" if table == "web_sessions" else "window_end"
            conn.execute(text(f"""
                DELETE FROM {table} WHERE ctid IN (
                    SELECT ctid FROM {table} WHERE {expiry} <= clock_timestamp()
                    ORDER BY {expiry} LIMIT 100 FOR UPDATE SKIP LOCKED
                )
            """))
        if previous is not None:
            conn.execute(text("DELETE FROM web_sessions WHERE token_digest = :digest AND user_id IS NULL"),
                         {"digest": digest(previous)})
        conn.execute(text("""
            INSERT INTO web_sessions (token_digest, oauth_state_digest, oauth_verifier, expires_at)
            VALUES (:session, :state, :verifier, clock_timestamp() + :age * interval '1 second')
        """), {"session": digest(token), "state": digest(state), "verifier": verifier, "age": OAUTH_AGE})
    response = RedirectResponse(url, status_code=302)
    set_browser_cookie(response, token, OAUTH_AGE)
    return response


def github_identity(code: str, verifier: str) -> tuple[int, str, str]:
    try:
        with github_client() as client:
            client.fetch_token(GITHUB_TOKEN, code=code, code_verifier=verifier)
            response = client.get(GITHUB_USER, headers={"Accept": "application/vnd.github+json"})
            response.raise_for_status()
            profile = response.json()
        github_id, username = profile["id"], profile["login"]
        if type(github_id) is not int or not 0 < github_id < 2**63 or not isinstance(username, str):
            raise ValueError
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", username):
            raise ValueError
        display_name = profile.get("name")
        if not isinstance(display_name, str):
            display_name = username
        display_name = display_name.replace("\x00", "").strip()[:160] or username
        display_name.encode("utf-8")
        return github_id, username, display_name
    except (HTTPError, OAuthError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "GitHub sign-in failed. Start sign-in again.") from None


def finish_github(request: Request) -> Response:
    from .traffic import signup_source

    token = browser_token(request)
    states = request.query_params.getlist("state")
    if token is None or len(states) != 1 or not OPAQUE_SECRET.fullmatch(states[0]):
        raise HTTPException(400, "Sign-in expired or is invalid. Start sign-in again.")
    with get_engine().begin() as conn:
        verifier = conn.execute(text("""
            DELETE FROM web_sessions
            WHERE token_digest = :session AND oauth_state_digest = :state
                AND user_id IS NULL AND expires_at > clock_timestamp()
            RETURNING oauth_verifier
        """), {"session": digest(token), "state": digest(states[0])}).scalar_one_or_none()
    if verifier is None:
        raise HTTPException(400, "Sign-in expired or is invalid. Start sign-in again.")
    codes = request.query_params.getlist("code")
    browser = consent_browser_digest(request)
    if browser is not None and request.query_params.getlist("error") == ["access_denied"]:
        with get_engine().begin() as conn:
            pending = conn.execute(text("""
                DELETE FROM mcp_oauth_requests WHERE browser_digest=:browser AND login_digest=:login
                    AND expires_at>clock_timestamp() RETURNING params
            """), {"browser": browser, "login": digest(token)}).scalar()
        if pending is not None:
            response = consent_callback(pending, error="access_denied")
            clear_browser_cookie(response)
            return response
    if "error" in request.query_params or len(codes) != 1 or not re.fullmatch(r"[a-zA-Z0-9_-]{1,256}", codes[0]):
        raise HTTPException(400, "GitHub sign-in was incomplete. Start sign-in again.")
    github_id, username, display_name = github_identity(codes[0], verifier)
    session = secrets.token_urlsafe(32)
    with get_engine().begin() as conn:
        row = conn.execute(text("""
            INSERT INTO users (github_id, username, display_name, signup_source)
            VALUES (:github_id, :username, :display_name, :source)
            ON CONFLICT (github_id) DO UPDATE SET username = EXCLUDED.username, display_name = EXCLUDED.display_name
            RETURNING id, status
        """), {"github_id": github_id, "username": username, "display_name": display_name,
               "source": signup_source(request)}).one()
        if row.status != "active":
            raise HTTPException(403, "This account is unavailable.")
        conn.execute(text("""
            INSERT INTO web_sessions (token_digest, user_id, expires_at)
            VALUES (:digest, :user_id, clock_timestamp() + :age * interval '1 second')
        """), {"digest": digest(session), "user_id": row.id, "age": SESSION_AGE})
        continuation = None
        if browser is not None:
            continuation = conn.execute(text("""
                UPDATE mcp_oauth_requests SET login_digest = NULL, session_digest = :session
                WHERE browser_digest = :browser AND login_digest = :login AND expires_at > clock_timestamp()
                RETURNING id
            """), {"session": digest(session), "browser": browser, "login": digest(token)}).scalar()
    response = RedirectResponse(consent_path(continuation) if continuation else "/connect", status_code=303)
    set_browser_cookie(response, session, SESSION_AGE)
    return response


def get_me(request: Request, user: User | None = Depends(optional_user)) -> dict:
    token = browser_token(request)
    return {"user": user, "csrf_token": csrf_for(token) if user is not None and token is not None else None}


def logout(request: Request, _user: User = Depends(require_csrf)) -> Response:
    token = browser_token(request)
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM web_sessions WHERE token_digest = :digest"), {"digest": digest(token)})
    response = Response(status_code=204)
    clear_browser_cookie(response)
    return response
