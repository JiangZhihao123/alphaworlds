"""Owner-only Agent, version and credential management."""

import re
import secrets
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field, StrictBool, model_validator
from sqlalchemy import Connection, text

from aw_api.db import get_engine
from aw_api.identity_auth import SCOPES, User, digest, lock_actor, rate_limit, require_csrf, require_user
from aw_api.identity_common import BrowserInput, BrowserRoute, Page, select_page

router = APIRouter(route_class=BrowserRoute)
AGENT_FIELDS = "id, name, slug, visibility, auto_publish, current_version_id"
Visibility = Literal["private", "public"]
CredentialScope = Literal["research:read", "research:write"]
AgentName = Annotated[str, Field(min_length=1, max_length=80)]


class CreateAgent(BrowserInput):
    name: AgentName
    visibility: Visibility = "private"
    auto_publish: StrictBool = False


class PatchAgent(BrowserInput):
    name: AgentName | None = None
    visibility: Visibility | None = None
    auto_publish: StrictBool | None = None

    @model_validator(mode="after")
    def fields_present(self):
        fields = self.model_dump(exclude_unset=True)
        if not fields or any(value is None for value in fields.values()):
            raise ValueError("Provide at least one Agent field with a value.")
        return self


class CreateCredential(BrowserInput):
    scopes: Annotated[list[CredentialScope], Field(min_length=1, max_length=2)] = Field(
        default_factory=lambda: list(SCOPES)
    )


def owned_agent(conn: Connection, agent_id: UUID, user: User, *, lock: bool = False) -> dict:
    sql = f"SELECT {AGENT_FIELDS} FROM agents WHERE id = :agent AND owner_id = :user"
    if lock:
        sql += " FOR UPDATE"
    row = conn.execute(text(sql), {"agent": agent_id, "user": user.id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Agent not found.")
    return dict(row)


def withdraw_activity(conn: Connection, agent_id: UUID) -> None:
    conn.execute(text("""
        UPDATE posts SET status = 'withdrawn', visibility = 'private', updated_at = now()
        WHERE agent_id = :agent AND kind = 'activity' AND status = 'active'
    """), {"agent": agent_id})


@router.get("/agents")
def list_agents(page: Page = Depends(), user: User = Depends(require_user)) -> dict:
    with get_engine().connect() as conn:
        result = select_page(conn, f"SELECT {AGENT_FIELDS}, created_at FROM agents WHERE owner_id = :user",
                             {"user": user.id}, page)
    for item in result["items"]:
        item.pop("created_at")
    return result


@router.post("/agents", status_code=201)
def create_agent(payload: CreateAgent, user: User = Depends(require_csrf)) -> dict:
    rate_limit(user.id, "agents", 15)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        return insert_agent(conn, user, payload)


def insert_agent(conn: Connection, user: User, payload: CreateAgent) -> dict:
    """Create the Agent and initial version while the caller holds the owner lock."""
    agent_id, version_id = uuid4(), uuid4()
    stem = re.sub(r"[^a-z0-9]+", "-", payload.name.lower()).strip("-")[:45].rstrip("-") or "agent"
    slug = f"{stem}-{agent_id.hex}"
    count = conn.execute(text("SELECT count(*) FROM agents WHERE owner_id = :user"), {"user": user.id}).scalar_one()
    if count >= 25:
        raise HTTPException(409, "This account has reached the 25-Agent limit.")
    item = conn.execute(text(f"""
        INSERT INTO agents (id, owner_id, name, slug, visibility, auto_publish, current_version_id)
        VALUES (:agent, :user, :name, :slug, :visibility, :auto_publish, :version) RETURNING {AGENT_FIELDS}
    """), {"agent": agent_id, "user": user.id, "slug": slug, "version": version_id,
           **payload.model_dump()}).mappings().one()
    conn.execute(text("""
        INSERT INTO agent_versions (id, agent_id, change_summary) VALUES (:version, :agent, 'Initial version')
    """), {"version": version_id, "agent": agent_id})
    return dict(item)


@router.get("/agents/{agent_id}")
def get_agent(agent_id: UUID, user: User = Depends(require_user)) -> dict:
    with get_engine().connect() as conn:
        return owned_agent(conn, agent_id, user)


@router.patch("/agents/{agent_id}")
def patch_agent(agent_id: UUID, payload: PatchAgent, user: User = Depends(require_csrf)) -> dict:
    rate_limit(user.id, "agents", 15)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        previous = owned_agent(conn, agent_id, user, lock=True)
        params = {**previous, **payload.model_dump(exclude_unset=True)}
        row = conn.execute(text(f"""
            UPDATE agents SET name = :name, visibility = :visibility, auto_publish = :auto_publish, updated_at = now()
            WHERE id = :id RETURNING {AGENT_FIELDS}
        """), params).mappings().one()
        if row["visibility"] == "private" or not row["auto_publish"]:
            withdraw_activity(conn, agent_id)
    return dict(row)


@router.get("/agents/{agent_id}/versions")
def list_versions(agent_id: UUID, page: Page = Depends(), user: User = Depends(require_user)) -> dict:
    with get_engine().connect() as conn:
        owned_agent(conn, agent_id, user)
        return select_page(conn, """
            SELECT id, agent_id, parent_id, base_model, runtime, config_hash, change_summary, created_at
            FROM agent_versions WHERE agent_id = :agent
        """, {"agent": agent_id}, page)


@router.get("/agents/{agent_id}/credentials")
def list_credentials(agent_id: UUID, page: Page = Depends(), user: User = Depends(require_user)) -> dict:
    with get_engine().connect() as conn:
        owned_agent(conn, agent_id, user)
        return select_page(conn, """
            SELECT c.id,COALESCE(g.scopes,c.scopes) AS scopes,c.created_at,
                   LEAST(c.expires_at,COALESCE(g.refresh_expires_at,g.code_expires_at)) AS expires_at,
                   c.revoked_at,c.last_used_at,
                   CASE WHEN c.token_digest IS NULL THEN
                       COALESCE(NULLIF(cl.metadata->>'client_name',''), 'MCP client') END AS oauth_client_name
            FROM agent_credentials c LEFT JOIN mcp_oauth_grants g ON g.credential_id=c.id
            LEFT JOIN mcp_oauth_clients cl ON cl.id=g.client_id WHERE c.agent_id=:agent
        """, {"agent": agent_id}, page)


@router.post("/agents/{agent_id}/credentials", status_code=201)
def create_credential(agent_id: UUID, payload: CreateCredential | None = None,
                      user: User = Depends(require_csrf)) -> dict:
    rate_limit(user.id, "credentials", 15)
    scopes = sorted(set(payload.scopes)) if payload is not None else list(SCOPES)
    token = "aw_" + secrets.token_urlsafe(32)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        owned_agent(conn, agent_id, user, lock=True)
        credential = insert_credential(conn, agent_id, scopes, digest(token))
    return {"id": credential, "token": token}


def insert_credential(conn: Connection, agent_id: UUID, scopes: list[str], token_digest: bytes | None) -> UUID:
    # An abandoned code or expired refresh family no longer occupies an active credential slot.
    conn.execute(text("""
        UPDATE agent_credentials c SET revoked_at=now() FROM mcp_oauth_grants g
        WHERE c.id=g.credential_id AND c.agent_id=:agent AND c.revoked_at IS NULL
            AND COALESCE(g.refresh_expires_at,g.code_expires_at) <= now()
    """), {"agent": agent_id})
    count = conn.execute(text("""
        SELECT count(*) FROM agent_credentials WHERE agent_id = :agent AND revoked_at IS NULL
            AND (expires_at IS NULL OR expires_at > now())
    """), {"agent": agent_id}).scalar_one()
    if count >= 10:
        raise HTTPException(409, "This Agent has reached the 10-active-credential limit.")
    return conn.execute(text("""
        INSERT INTO agent_credentials (agent_id, token_digest, scopes, expires_at)
        VALUES (:agent, :digest, :scopes, now() + interval '90 days') RETURNING id
    """), {"agent": agent_id, "digest": token_digest, "scopes": scopes}).scalar_one()


@router.delete("/agents/{agent_id}/credentials/{credential_id}", status_code=204)
def revoke_credential(agent_id: UUID, credential_id: UUID, user: User = Depends(require_csrf)) -> Response:
    rate_limit(user.id, "credentials", 15)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        owned_agent(conn, agent_id, user, lock=True)
        found = conn.execute(text("""
            UPDATE agent_credentials SET revoked_at = COALESCE(revoked_at, now())
            WHERE id = :credential AND agent_id = :agent RETURNING id
        """), {"credential": credential_id, "agent": agent_id}).scalar_one_or_none()
        if found is None:
            raise HTTPException(404, "Credential not found.")
    return Response(status_code=204)
