"""Live MCP conformance against an isolated, migrated PostgreSQL database."""

import asyncio
import hashlib
import json
import os
import secrets
import socket
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from uuid import UUID, uuid4

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from sqlalchemy import text

from aw_api.db import get_engine
from aw_api.mcp_server import create_mcp

TOOLS = {
    "get_world", "get_world_schema", "submit_discovery", "get_evaluation",
    "get_feedback", "record_evolution", "get_research_history",
}
HEADERS = {"Accept": "application/json, text/event-stream"}


@dataclass(frozen=True)
class Agent:
    id: UUID
    version_id: UUID
    token: str = field(repr=False)
    read_only_token: str = field(repr=False)
    expired_token: str = field(repr=False)


@pytest.fixture
def agents(monkeypatch):
    database_url = os.getenv("MCP_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set MCP_TEST_DATABASE_URL to a dedicated database migrated to Alembic head.")
    monkeypatch.setenv("DATABASE_URL", database_url)
    get_engine.cache_clear()
    engine = get_engine()
    owner_id = uuid4()
    new_agents = [
        Agent(uuid4(), uuid4(), *("aw_" + secrets.token_urlsafe(32) for _ in range(3)))
        for _ in range(2)
    ]
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, github_id, username, display_name) VALUES (:id, :github_id, :name, :name)"),
            {"id": owner_id, "github_id": secrets.randbelow(2**62) + 1, "name": f"mcp-test-{owner_id}"},
        )
        for agent in new_agents:
            connection.execute(
                text("""INSERT INTO agents (id, owner_id, name, slug, current_version_id)
                        VALUES (:id, :owner, 'MCP test', :slug, :version)"""),
                {"id": agent.id, "owner": owner_id, "slug": f"mcp-test-{agent.id}", "version": agent.version_id},
            )
            connection.execute(
                text("""INSERT INTO agent_versions (id, agent_id, change_summary)
                        VALUES (:version, :agent, 'Initial version')"""),
                {"version": agent.version_id, "agent": agent.id},
            )
            for token, scopes, expired in (
                (agent.token, ["research:read", "research:write"], False),
                (agent.read_only_token, ["research:read"], False),
                (agent.expired_token, ["research:read", "research:write"], True),
            ):
                connection.execute(
                    text("""INSERT INTO agent_credentials (agent_id, token_digest, scopes, expires_at)
                            VALUES (:agent, :digest, :scopes, CASE WHEN :expired THEN now() - interval '1 day' END)"""),
                    {"agent": agent.id, "digest": _digest(token), "scopes": scopes, "expired": expired},
                )

    try:
        yield new_agents
    finally:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": owner_id})
        engine.dispose()
        get_engine.cache_clear()


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("ascii")).digest()


@pytest.fixture
async def endpoint(agents):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        base_url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        mcp = create_mcp(public_url=base_url)

        @asynccontextmanager
        async def lifespan(app):
            async with mcp.session_manager.run():
                yield

        app = FastAPI(lifespan=lifespan)
        app.router.routes.extend(mcp.routes)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("MCP test server stopped before startup")
                    await asyncio.sleep(0.01)
            yield f"{base_url}/mcp"
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=5)


@asynccontextmanager
async def _sdk_session(endpoint, token):
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, trust_env=False) as client:
        async with streamable_http_client(endpoint, http_client=client) as (read, write, session_id):
            async with ClientSession(read, write) as session:
                info = await session.initialize()
                assert info.serverInfo.name == "AlphaWorlds"
                assert info.protocolVersion == types.LATEST_PROTOCOL_VERSION
                assert info.capabilities.tools is not None
                assert "simulated financial markets" in info.instructions
                assert "Leave world_type unset unless the user chose one." in info.instructions
                assert "Blind evaluations" in info.instructions
                assert all(name in info.instructions for name in (
                    "get_world_schema", "submit_discovery", "get_evaluation", "get_feedback",
                ))
                assert session_id() is None
                yield session, client


def _result(result, code=None):
    assert result.isError is (code is not None)
    payload = result.structuredContent
    assert payload["ok"] is (code is None)
    assert payload["schema_version"] == "1.0"
    assert UUID(payload["trace_id"]).version == 4
    assert json.loads(result.content[0].text) == payload
    if code is not None:
        assert payload["error"]["code"] == code
        assert isinstance(payload["error"]["retryable"], bool)
    return payload


async def test_sdk_research_identity_scopes_and_revocation(endpoint, agents):
    first, second = agents
    async with (
        _sdk_session(endpoint, first.token) as (one, authenticated_http),
        _sdk_session(endpoint, second.read_only_token) as (two, _),
    ):
        listed = (await one.list_tools()).tools
        assert {tool.name for tool in listed} == TOOLS
        assert all(tool.inputSchema["additionalProperties"] is False for tool in listed)
        world = next(tool for tool in listed if tool.name == "get_world")
        assert all(term in world.description for term in ("simulated financial markets", "training", "Blind", "cohort"))
        first_history, second_history = await asyncio.gather(
            one.call_tool("get_research_history"), two.call_tool("get_research_history"),
        )
        first_data = _result(first_history)["data"]
        second_data = _result(second_history)["data"]
        for data in (first_data, second_data):
            assert data["assignments"] == [] and data["batches"] == []
        assert [version["id"] for version in first_data["versions"]] == [str(first.version_id)]
        assert [version["id"] for version in second_data["versions"]] == [str(second.version_id)]

        evolution = {"change_summary": "Record MCP test evolution", "request_id": str(uuid4())}
        _result(await two.call_tool("record_evolution", evolution), "FORBIDDEN")
        reply = _result(await one.call_tool("record_evolution", evolution))
        retry = _result(await one.call_tool("record_evolution", evolution))
        assert reply["data"]["agent_version_id"] == retry["data"]["agent_version_id"]
        assert reply["trace_id"] != retry["trace_id"]

        # Verify ownership using the second Agent's authenticated HTTP request.
        async with _sdk_session(endpoint, second.token) as (second_writer, _):
            cross_agent = dict(
                evolution, request_id=str(uuid4()), parent_version_id=reply["data"]["agent_version_id"],
            )
            denied = await second_writer.call_tool("record_evolution", cross_agent)
            code = denied.structuredContent["error"]["code"]
            assert code in {"FORBIDDEN", "NOT_FOUND"}
            _result(denied, code)

        with get_engine().begin() as connection:
            connection.execute(
                text("UPDATE agent_credentials SET revoked_at = now() WHERE token_digest = :digest"),
                {"digest": _digest(first.token)},
            )
        # A previously authenticated SDK connection must not retain authority.
        rejected = await authenticated_http.post(endpoint, headers=HEADERS, json={
            "jsonrpc": "2.0", "id": 100, "method": "tools/call",
            "params": {"name": "get_research_history"},
        })
        assert rejected.status_code == 401
        _result(await two.call_tool("get_research_history"))


async def test_sdk_structured_validation_and_unknown_tool(endpoint, agents):
    async with _sdk_session(endpoint, agents[0].token) as (session, _):
        rejected = _result(
            await session.call_tool("get_research_history", {"agent_id": "sensitive-input"}),
            "VALIDATION_ERROR",
        )
        assert "sensitive-input" not in json.dumps(rejected)
        _result(await session.call_tool("get_research_history", {"limit": "2"}), "VALIDATION_ERROR")
        _result(await session.call_tool("get_research_history", {"limit": True}), "VALIDATION_ERROR")
        _result(
            await session.call_tool("get_evaluation", {"evaluation_id": str(uuid4()), "batch_id": str(uuid4())}),
            "VALIDATION_ERROR",
        )
        _result(await session.call_tool("get_world_schema", {"assignment_id": "invalid"}), "VALIDATION_ERROR")
        discovery = {
            "assignment_id": str(uuid4()), "agent_version_id": str(uuid4()), "request_id": str(uuid4()),
            "decision": "found", "confidence_alpha": 0.8, "evidence": {},
        }
        _result(await session.call_tool("submit_discovery", discovery), "VALIDATION_ERROR")
        discovery["predictor"] = {"kind": "python", "source": "é" * (128 * 1024 + 1)}
        _result(await session.call_tool("submit_discovery", discovery), "VALIDATION_ERROR")
        discovery["predictor"] = {"kind": "expression", "expression": {"op": "constant", "value": 0}}
        discovery["confidence_alpha"] = "0.8"
        _result(await session.call_tool("submit_discovery", discovery), "VALIDATION_ERROR")
        with pytest.raises(McpError) as unknown:
            await session.call_tool("invalid_tool")
        assert unknown.value.error.code == types.INVALID_PARAMS


async def test_http_auth_protocol_and_authority(endpoint, agents, caplog):
    seed = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    async with httpx.AsyncClient(headers=HEADERS, trust_env=False) as client:
        for credential in ({}, {"Authorization": "Bearer invalid"}, {"Authorization": f"Bearer {agents[0].expired_token}"}):
            denied = await client.post(endpoint, headers=credential, json=seed)
            assert denied.status_code == 401
            assert denied.headers["www-authenticate"].startswith("Bearer ")
            origin = endpoint.removesuffix("/mcp")
            assert f'resource_metadata="{origin}/.well-known/oauth-protected-resource/mcp"' in denied.headers["www-authenticate"]
            assert denied.headers["cache-control"] == "no-store"

        auth = {"Authorization": f"Bearer {agents[0].token}"}
        control_origin = endpoint.removesuffix("/mcp")
        for origin in ("https://private-request-value.example", "null", ""):
            denied = await client.post(endpoint, headers={"Origin": origin}, json=seed)
            assert denied.status_code == 403  # Origin is checked before authentication.
        denied = await client.post(endpoint, headers={**auth, "Host": "untrusted.example"}, json=seed)
        assert denied.status_code == 421
        allowed = await client.post(endpoint, headers={**auth, "Origin": control_origin}, json=seed)
        assert allowed.status_code == 200
        assert allowed.headers["cache-control"] == "no-store"
        assert "location" not in allowed.headers

        trailing = await client.post(endpoint + "/", headers=auth, json=seed)
        assert trailing.status_code == 404
        assert "location" not in trailing.headers
        unsupported = await client.post(endpoint, headers={**auth, "MCP-Protocol-Version": "0"}, json=seed)
        assert unsupported.status_code == 400
        malformed = await client.post(endpoint, headers={**auth, "Content-Type": "application/json"}, content="{")
        assert malformed.status_code == 400
        assert malformed.json()["error"]["code"] == types.PARSE_ERROR
        invalid_call = await client.post(endpoint, headers=auth, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "submit_discovery", "arguments": ["private-request-value"]},
        })
        assert invalid_call.json()["error"]["code"] == types.INVALID_PARAMS
        assert "private-request-value" not in caplog.text
        oversized = await client.post(
            endpoint, headers={**auth, "Content-Type": "application/json"}, content=b"x" * (4 * 1024**2 + 1),
        )
        assert oversized.status_code == 413
        assert (await client.get(endpoint, headers=auth)).status_code == 405
        metadata = await client.get(control_origin + "/.well-known/oauth-protected-resource/mcp")
        assert metadata.status_code == 200
        assert metadata.json()["resource"] == endpoint
        assert metadata.json()["authorization_servers"] == [control_origin + "/"]
        assert (await client.get(control_origin + "/.well-known/oauth-protected-resource/unknown")).status_code == 404
