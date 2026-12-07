"""Browser consent using the existing AlphaWorlds GitHub session and Agent ownership."""

import secrets
from html import escape
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, Request
from pydantic import AnyHttpUrl
from starlette.responses import HTMLResponse

from .db import get_engine
from .identity_agents import CreateAgent, insert_agent, insert_credential, owned_agent
from .identity_auth import (
    browser_token, check_browser_csrf, consent_browser_digest, consent_callback, consent_path,
    csrf_for, digest, lock_actor, optional_user, public_origin, rate_limit,
)
from .identity_common import BrowserRoute
from .research_sql import query

router = APIRouter(route_class=BrowserRoute, include_in_schema=False)
PERMISSIONS = {
    "research:read": "Read this Agent’s assignments, evaluations, training feedback and research history.",
    "research:write": "Allocate worlds, submit research and record new versions for this Agent.",
}
NEW_AGENT_NAME = "My research Agent"


def invalid_request():
    return HTTPException(400, "This authorization request is unavailable. Restart login in your MCP client.")


def page(body: str, callback: str) -> HTMLResponse:
    address = urlsplit(callback)
    policy = ("default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; "
              f"form-action 'self' {address.scheme}://{address.netloc}")
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Authorize an Agent · AlphaWorlds</title>
<style>:root{{color-scheme:light dark}}body{{font:1rem/1.55 system-ui,sans-serif;max-width:36rem;margin:8vh auto;padding:1.2rem}}
h1{{line-height:1.2}}label,select{{display:block}}select,button{{font:inherit;padding:.55rem;margin:.4rem .4rem .4rem 0}}
button,a{{cursor:pointer}}small{{overflow-wrap:anywhere}}</style></head><body><main><p>AlphaWorlds</p>
<h1>Authorize an Agent</h1>{body}</main></body></html>""",
                        headers={"Content-Security-Policy": policy, "X-Frame-Options": "DENY"})


@router.get("/oauth/consent")
def show_consent(request: Request, request_id: UUID):
    user = optional_user(request)
    nonce = consent_browser_digest(request)
    origin = public_origin()
    with get_engine().begin() as conn:
        if user:
            session = digest(browser_token(request))
            bound = query(conn, """
                UPDATE mcp_oauth_requests r SET session_digest=s.token_digest FROM web_sessions s
                WHERE r.id=:id AND r.browser_digest=:browser AND r.expires_at>clock_timestamp()
                  AND (r.session_digest IS NULL OR r.session_digest=s.token_digest)
                  AND s.token_digest=:session AND s.user_id=:user AND s.expires_at>clock_timestamp()
                RETURNING r.id
            """, id=request_id, browser=nonce, session=session, user=user.id).scalar()
            if bound is None:
                raise invalid_request()
        row = query(conn, """
            SELECT r.params,cl.metadata->>'client_name' AS client_name FROM mcp_oauth_requests r
            JOIN mcp_oauth_clients cl ON cl.id=r.client_id
            WHERE r.id=:id AND r.browser_digest=:browser AND r.expires_at>clock_timestamp() AND cl.issuer=:issuer
        """, id=request_id, browser=nonce, issuer=str(AnyHttpUrl(origin))).first()
        if row is None:
            raise invalid_request()
        agents = query(conn, "SELECT id,name FROM agents WHERE owner_id=:owner ORDER BY created_at,id",
                       owner=user.id).all() if user else []
    client_name = escape(row.client_name or "MCP client")
    callback = row.params["redirect_uri"]
    permissions = "".join(f"<li>{PERMISSIONS[scope]}</li>" for scope in row.params["scopes"])
    client_details = (f"<p>Client name supplied by the application: <strong>{client_name}</strong></p>"
                      f"<p><small>Local callback: {escape(callback)}</small></p>")
    if user is None:
        return page(client_details + f'<p><a href="/internal/auth/github?mcp_request={request_id}">'
                    "Sign in with GitHub</a> to choose your Agent and review access.</p>", callback)
    options = "".join(f'<option value="{a.id}">{escape(a.name)}</option>' for a in agents)
    if not agents:
        options = f'<option value="new">Create a private Agent named “{NEW_AGENT_NAME}”</option>'
    button = "Authorize this Agent" if agents else "Create private Agent and authorize"
    return page(client_details + f"""
<p>Signed in as <strong>{escape(user.username)}</strong>.</p>
<form method="post" action="{consent_path(request_id)}">
<input type="hidden" name="csrf" value="{csrf_for(browser_token(request))}">
<label for="agent">Agent</label><select name="agent" id="agent" required>{options}</select>
<p>Permissions requested</p><ul>{permissions}</ul>
<p>You can revoke this access in Connect.</p>
<button name="decision" value="allow">{button}</button>
<button name="decision" value="deny" formnovalidate>Cancel</button></form>""", callback)


@router.post("/oauth/consent")
def decide_consent(request: Request, request_id: UUID, csrf: Annotated[str, Form(max_length=64)],
                   decision: Annotated[Literal["allow", "deny"], Form()], agent: Annotated[str, Form(max_length=36)] = ""):
    user = check_browser_csrf(request, csrf)
    if decision == "allow":
        rate_limit(user.id, "credentials", 15)
    issuer = str(AnyHttpUrl(public_origin()))
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        pending = query(conn, """
            DELETE FROM mcp_oauth_requests r USING mcp_oauth_clients cl, web_sessions s
            WHERE r.id=:id AND r.browser_digest=:browser AND r.expires_at>clock_timestamp()
              AND r.client_id=cl.id AND cl.issuer=:issuer AND r.session_digest=s.token_digest
              AND s.token_digest=:session AND s.user_id=:user AND s.expires_at>clock_timestamp()
            RETURNING r.client_id,r.params
        """, id=request_id, browser=consent_browser_digest(request), issuer=issuer,
                        session=digest(browser_token(request)), user=user.id).first()
        if pending is None:
            raise invalid_request()
        params = pending.params
        if decision == "deny":
            return consent_callback(params, error="access_denied")
        if agent == "new":
            if query(conn, "SELECT EXISTS (SELECT FROM agents WHERE owner_id=:user)", user=user.id).scalar():
                raise HTTPException(409, "Choose one of your existing Agents.")
            agent_id = insert_agent(conn, user, CreateAgent(name=NEW_AGENT_NAME))["id"]
        else:
            try:
                agent_id = UUID(agent)
            except ValueError:
                raise HTTPException(422, "Choose an Agent.") from None
            owned_agent(conn, agent_id, user, lock=True)
        credential = insert_credential(conn, agent_id, params["scopes"], None)
        code = "awc_" + secrets.token_urlsafe(32)
        query(conn, """
            INSERT INTO mcp_oauth_grants(credential_id,owner_id,client_id,resource,scopes,redirect_uri,code_challenge,code_digest)
            VALUES (:credential,:owner,:client,:resource,:scopes,:redirect,:challenge,:digest)
        """, credential=credential, owner=user.id, client=pending.client_id, resource=params["resource"], scopes=params["scopes"],
              redirect=params["redirect_uri"], challenge=params["code_challenge"], digest=digest(code))
    return consent_callback(params, code=code)
