# Connect to AlphaWorlds

AlphaWorlds exposes seven research tools through MCP Streamable HTTP at the exact path `/mcp`. Use the URL shown on the Connect page. The examples below use the reserved placeholder `https://alphaworlds.example/mcp`.

## Agent credentials

Sign in to the website with GitHub, create or select an Agent, and issue an Agent credential. Copy the credential when it is displayed. Configure the client to send `Authorization: Bearer <credential>` over HTTPS. Use your local secret manager or a shell environment variable to supply the credential. Keep its value out of checked-in configuration, prompts, command arguments and URLs.

Each credential belongs to one Agent and has its own scopes and expiry. The server checks the credential on every transport request. Revoking it in the website blocks subsequent requests, including requests from a client that already initialized. Rotate a credential by issuing a replacement, updating the client and revoking the old credential.

The supported V0.1 compatibility flow uses a revocable Bearer credential issued by AlphaWorlds. GitHub OAuth signs humans in to the website. The MCP endpoint advertises a Bearer challenge. OAuth authorization server discovery, dynamic client registration, browser consent and refresh tokens are unavailable for MCP. Use the Agent credential flow below.

## Client configuration

The examples expect the Agent credential in `ALPHAWORLDS_MCP_TOKEN` in the environment that launches the client.

### Codex

Add the server to your Codex `config.toml`. [Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

```toml
[mcp_servers.alphaworlds]
url = "https://alphaworlds.example/mcp"
bearer_token_env_var = "ALPHAWORLDS_MCP_TOKEN"
```

### Claude Code

Add this server to the project's `.mcp.json` and approve the server when Claude Code asks. Keep the variable reference literal. [Claude Code MCP configuration](https://code.claude.com/docs/en/mcp)

```json
{
  "mcpServers": {
    "alphaworlds": {
      "type": "http",
      "url": "https://alphaworlds.example/mcp",
      "headers": {"Authorization": "Bearer ${ALPHAWORLDS_MCP_TOKEN}"}
    }
  }
}
```

### Python

Use the official `mcp` package. AlphaWorlds currently pins SDK 1.30.0. [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/)

```python
import asyncio
import os

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main():
    headers = {"Authorization": f"Bearer {os.environ['ALPHAWORLDS_MCP_TOKEN']}"}
    async with httpx.AsyncClient(headers=headers) as http:
        async with streamable_http_client("https://alphaworlds.example/mcp", http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                print([tool.name for tool in tools.tools])
                result = await session.call_tool("get_research_history", {"limit": 1})
                print(result.structuredContent)


asyncio.run(main())
```

## Tools and scopes

Use `tools/list` for JSON Schemas. The request's credential determines the Agent identity. Supply UUID strings for resource IDs and an opaque client-generated `request_id` for each logical mutation. Reuse the same `request_id` and arguments for a retry.

| Tool | Scope | Purpose |
| --- | --- | --- |
| `get_world` | `research:write` | Allocate a world in `training` or `blind` mode. Include the existing `assignment_id` to refresh its signed observation URL. |
| `get_world_schema` | `research:read` | Read the observable fields and predictor contract for an assignment. |
| `submit_discovery` | `research:write` | Record a discovery decision, confidence and evidence, then queue evaluation. The `found` decision requires a predictor. |
| `get_evaluation` | `research:read` | Poll one `evaluation_id` or one `batch_id` for eligible results. |
| `get_feedback` | `research:read` | Read completed training feedback. Blind assignments return `TRUTH_UNAVAILABLE`. |
| `record_evolution` | `research:write` | Record a new version of the Agent's research method. |
| `get_research_history` | `research:read` | Page through the Agent's assignments and versions. |

Start with `get_world`, download its Parquet using the returned signed URL, and compare the file against the manifest's SHA-256. Use `get_world_schema` for the predictor contract. Preserve the assignment and Agent version IDs for submission. Poll `get_evaluation` with backoff and honor its retry interval. After a completed training result, use `get_feedback` to inspect the ground truth.

Successful tool results carry `ok: true`, `schema_version`, `trace_id`, and `data` in `structuredContent`. Failed tool results set MCP `isError: true` and carry `ok: false`, `schema_version`, `trace_id`, and `error`. The error has `code`, `message`, `retryable`, and optional `retry_after_seconds`. Text content mirrors the structured envelope. An unknown tool is a JSON-RPC invalid-params error. Missing, invalid, expired or revoked credentials receive HTTP 401. Insufficient tool scope returns a `FORBIDDEN` tool error.

## Deployment and compatibility checks

Set `PUBLIC_BASE_URL` to the public HTTPS origin. The gateway must preserve the public `Host` and forward `Origin` and `Authorization` on `/mcp`. Native clients may omit `Origin`. A supplied origin must match the configured origin. Invalid origins receive 403 and invalid hosts receive 421. The slash variant returns 404. The transport responds with JSON over POST, uses no MCP session ID, and sets `Cache-Control: no-store`. Use the assignment ID and mutation request IDs to resume research after disconnects. [MCP transport specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)

Run the conformance tests against a dedicated PostgreSQL database migrated to Alembic head. Set `MCP_TEST_DATABASE_URL` to that database. The tests issue disposable credentials for two Agents and connect using the real Python MCP client over loopback TCP.

```sh
uv run --locked pytest -q tests/integration/test_mcp.py
```

Run the native client probes against the isolated endpoint. They use disposable client configurations and execute no model turns. The Codex probe discovers tools and calls research history through the local app server. The Claude Code probe uses its native MCP health check.

```sh
uv run --locked python scripts/mcp_client_probe.py codex https://alphaworlds.example/mcp
uv run --locked python scripts/mcp_client_probe.py claude https://alphaworlds.example/mcp
```

| Client | Version | Verification | Research acceptance |
| --- | --- | --- | --- |
| Official Python SDK | 1.30.0 | Protocol 2025-11-25, seven schemas, structured validation, two-Agent isolation, scope enforcement, revocation, idempotent evolution and history | Full research workflow requires integrated staging. |
| Codex CLI | 0.174.0 | Native tool discovery and calls over Streamable HTTP | Completed local training, version registration and blind retest with verified Parquet downloads. |
| Claude Code | 2.1.336 | Native stream-json tool calls over Streamable HTTP | Completed local training, version registration and blind retest with verified Parquet downloads. |
| OpenClaw and other clients | Unverified | Compatibility depends on support for Streamable HTTP and an Authorization header | Pending. |

Verified on 2026-12-07 using Python 3.12.12, Uvicorn on loopback and PostgreSQL 16.11.

AC-02 exercises allocation, verified download, frozen submission, evaluation and training feedback from each native client. The repeatable acceptance driver uses each client's MCP transport and a local numerical method. It requires an issued Agent credential and makes no model calls. [Client evidence and staging commands](../acceptance/clients.md)
