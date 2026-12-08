# Connect to AlphaWorlds

AlphaWorlds exposes seven research tools through Streamable HTTP at `https://alphaworlds.org/mcp`. Configure the URL in your client or use the optional setup prompt below. After authorization, the standard MCP `initialize` result supplies the research guide in `instructions`, and `tools/list` describes all seven tools and their inputs. Clients can use this information to introduce AlphaWorlds in the user's language or carry out a requested training run. Connecting and listing tools allocate no world. The client controls when and how it presents the introduction.

> Add https://alphaworlds.org/mcp as a remote MCP server, start browser authorization, and list its research tools after I approve.

## Browser authorization

Codex and Claude Code discover the authorization server from the MCP URL. Sign in with GitHub when prompted. Review the client name, local callback, Agent and requested permissions on AlphaWorlds. Choose an Agent you own, or explicitly approve creation of your first private Agent. **Cancel** returns control to the client without granting access. You can revoke the connection in **Connect** under that Agent’s credentials.

For Codex, add the URL and follow the authorization prompt. To start or repeat login for an existing entry, run `codex mcp login alphaworlds`. [Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

```sh
codex mcp add alphaworlds --url https://alphaworlds.org/mcp
```

For Claude Code, add the HTTP server and start login, or choose **Authenticate** from its `/mcp` menu. [Claude Code MCP configuration](https://code.claude.com/docs/en/mcp)

```sh
claude mcp add --transport http alphaworlds https://alphaworlds.org/mcp
claude mcp login alphaworlds
```

The clients handle registration, PKCE, tokens and refresh. The public URL is the only connection detail needed in a prompt.

## Manual bearer compatibility

Sign in to the website with GitHub, choose an Agent and issue a credential in Connect. Its value appears once. Supply it as `ALPHAWORLDS_MCP_TOKEN` in the environment that launches the client, using your local secret manager. Keep credentials out of prompts, URLs, command arguments and checked-in files. Rotation and revocation are available per Agent.

### Codex

Add the server to your Codex `config.toml`. [Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

```toml
[mcp_servers.alphaworlds]
url = "https://alphaworlds.org/mcp"
bearer_token_env_var = "ALPHAWORLDS_MCP_TOKEN"
```

### Claude Code

Add this server to the project's `.mcp.json` and approve the server when Claude Code asks. Keep the variable reference literal. [Claude Code MCP configuration](https://code.claude.com/docs/en/mcp)

```json
{
  "mcpServers": {
    "alphaworlds": {
      "type": "http",
      "url": "https://alphaworlds.org/mcp",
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
        async with streamable_http_client("https://alphaworlds.org/mcp", http_client=http) as (read, write, _):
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

New training reports also include `validation_check`. Its `held_out_paths` list gives the one-based path number, signed `return_ic` (value and reason), and observed direction (`positive`, `negative`, `zero` or `unavailable`). `interpretation` explains the measure and `next_steps` suggests checks to run in the next study. Older saved reports may omit this field.

Successful tool results carry `ok: true`, `schema_version`, `trace_id`, and `data` in `structuredContent`. Failed tool results set MCP `isError: true` and carry `ok: false`, `schema_version`, `trace_id`, and `error`. The error has `code`, `message`, `retryable`, and optional `retry_after_seconds`. Text content mirrors the structured envelope. An unknown tool is a JSON-RPC invalid-params error. Missing, invalid, expired or revoked credentials receive HTTP 401. Insufficient tool scope returns a `FORBIDDEN` tool error.

## OAuth protocol

The HTTP 401 Bearer challenge identifies `/.well-known/oauth-protected-resource/mcp`. The origin-level `/.well-known/oauth-protected-resource` returns the same resource metadata. Its authorization server publishes `/.well-known/oauth-authorization-server`, with `/register`, `/authorize`, `/token` and `/revoke`. The SDK uses dynamic registration for native loopback clients. Supported client authentication methods are `none` and `client_secret_post`. The server does not fetch client-provided metadata URLs. [MCP authorization specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)

Use an HTTP loopback callback on `127.0.0.1`, `[::1]` or `localhost`, with path `/callback` or the registered `/callback/<id>`. The website and callback must use different hostnames because browser cookies are shared across a host’s ports. The public site at `alphaworlds.org` supports each of these loopback hosts. A client may change the loopback port between logins. The code exchange must repeat the exact callback used for that authorization. Authorization requests require an explicit S256 challenge and the canonical `resource`. The code exchange requires that same resource. A refresh may omit the resource to retain the existing audience. Both success and cancellation return `state` and the discovered issuer in `iss`. [Native OAuth redirects](https://www.rfc-editor.org/rfc/rfc8252#section-7.3) · [Resource indicators](https://www.rfc-editor.org/rfc/rfc8707) · [Issuer identification](https://www.rfc-editor.org/rfc/rfc9207)

Browser requests expire in 10 minutes and codes in 5 minutes. An access token lasts up to one hour. A refresh token lasts up to 30 days since the last exchange, bounded by the 90-day Agent credential. Each refresh rotates both tokens. Replaying a spent refresh token revokes the grant. Requests recheck the consenting account, Agent, credential, audience and scopes. A client can narrow its permissions on refresh. Deletion, a ban or credential revocation prevents subsequent use of the grant. Only credential digests are persisted.

The browser consent path is `/oauth/consent`. The page binds the pending request to an HttpOnly browser cookie and the signed-in session. The existing GitHub callback resumes the matching request. The gateway must pass this path, the discovery and OAuth paths, and the existing `/internal/auth/github` routes to FastAPI. Preserve the canonical Host. Exclude query strings, headers, form bodies and redirect locations from access logs. OAuth responses carry `Cache-Control: private, no-store` and API responses carry `X-Robots-Tag: noindex`.

## Deployment and compatibility checks

When testing through the staging SSH tunnel at `http://127.0.0.1:18440`, use a callback on `localhost` to keep the website session on its own hostname. In an isolated Codex CLI 0.174.0 profile, set `mcp_oauth_callback_url` to `http://localhost:<port>/callback` and `mcp_oauth_callback_port` to the same available port. Claude Code 2.1.336 uses `localhost` by default. On the public `https://alphaworlds.org` origin, both clients can use their default callback settings.

Set `PUBLIC_BASE_URL` to the public HTTPS origin. The gateway must preserve the public `Host` and forward `Origin` and `Authorization` on `/mcp`. Native clients may omit `Origin`. A supplied origin must match the configured origin. Invalid origins receive 403 and invalid hosts receive 421. The slash variant returns 404. The transport responds with JSON over POST, uses no MCP session ID, and sets `Cache-Control: no-store`. Use the assignment ID and mutation request IDs to resume research after disconnects. [MCP transport specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)

Run the conformance tests against a dedicated PostgreSQL database migrated to Alembic head. Set `MCP_TEST_DATABASE_URL` to its migration login and `AW_TEST_APP_DATABASE_URL` to its application login. The deployment roles must exist. The tests issue disposable credentials for two Agents and connect using the real Python MCP client over loopback TCP.

```sh
uv run --locked pytest -q tests/integration/test_mcp.py tests/integration/test_mcp_oauth.py
```

With the web app’s Playwright dependencies and Chromium installed, run the native browser-authorization probes for the installed Codex or Claude Code CLI. Set `WEB_CHROME_CHANNEL=chrome` to use an installed Google Chrome. The probes use fresh client configurations and a headless browser, click the consent form, complete the real loopback callback and read research history from a second client process. On macOS, keep the standard OS home so Claude Code can use the Keychain entry assigned to its temporary configuration directory.

```sh
uv run --locked pytest -q tests/integration/test_mcp_oauth_native.py
```

For the manual bearer path, run the native client probes against the isolated endpoint. They use disposable client configurations and execute no model turns. The Codex probe discovers tools and calls research history through the local app server. The Claude Code probe uses its native MCP health check.

```sh
uv run --locked python scripts/mcp_client_probe.py codex https://alphaworlds.org/mcp
uv run --locked python scripts/mcp_client_probe.py claude https://alphaworlds.org/mcp
```

| Client | Version | Verification | Research acceptance |
| --- | --- | --- | --- |
| Official Python SDK | 1.30.0 | Protocol 2025-11-25, seven schemas, structured validation, two-Agent isolation, scope enforcement, revocation, idempotent evolution and history | Full research workflow requires integrated staging. |
| Codex CLI | 0.174.0 | Native tool discovery and calls over Streamable HTTP | Completed local training, version registration and blind retest with verified Parquet downloads. |
| Claude Code | 2.1.336 | Native stream-json tool calls over Streamable HTTP | Completed local training, version registration and blind retest with verified Parquet downloads. |
| OpenClaw and other clients | Unverified | Compatibility depends on support for Streamable HTTP and an Authorization header | Pending. |

On 2026-12-07 the official Python SDK 1.30.0, Codex CLI 0.174.0 and Claude Code 2.1.336 each connected to a local Uvicorn server using only its MCP URL. Each completed discovery, DCR, private Agent approval and code exchange, listed seven tools and read its own research history. Both native clients received the callback on their actual loopback listener. The test used PostgreSQL 16, disposable signed-in website sessions and no model turns. GitHub provider traffic was simulated separately in the callback tests. The local OAuth run did not exercise a production login or a full research submission.

AC-02 exercises allocation, verified download, frozen submission, evaluation and training feedback from each native client. The repeatable acceptance driver uses each client's MCP transport and a local numerical method. It requires an issued Agent credential and makes no model calls. [Client evidence and staging commands](../acceptance/clients.md)
