"""Native process transports for the acceptance runner. No model turns or host settings."""

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from mcp_client_probe import SERVER_NAME, TOKEN_VAR, _client_env

TOOLS = {
    "get_world", "get_world_schema", "submit_discovery", "get_evaluation",
    "get_feedback", "record_evolution", "get_research_history",
}


class AcceptanceError(RuntimeError):
    """Message is safe to show without rendering raw transport errors."""


class Peer:
    def __init__(self, process):
        self.process = process

    async def send(self, payload):
        self.process.stdin.write((json.dumps(payload) + "\n").encode())
        await self.process.stdin.drain()

    async def receive(self):
        line = await self.process.stdout.readline()
        if not line:
            raise AcceptanceError("Native client closed its control stream.")
        return json.loads(line)


class Codex(Peer):
    async def request(self, method, params):
        number = str(uuid4())
        await self.send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        async with asyncio.timeout(40):
            while True:
                message = await self.receive()
                if message.get("id") == number:
                    if "error" in message:
                        raise AcceptanceError(f"Codex rejected {method}.")
                    return message["result"]

    async def connect(self, directory):
        await self.request("initialize", {"clientInfo": {"name": "aw_accept_clients", "version": "1"},
                                          "capabilities": {"experimentalApi": True}})
        await self.send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        started = await self.request("thread/start", {"cwd": str(directory), "ephemeral": True})
        self.thread_id = started["thread"]["id"]
        status = await self.request("mcpServerStatus/list", {
            "threadId": self.thread_id, "serverName": SERVER_NAME, "detail": "toolsAndAuthOnly",
        })
        return set(status["data"][0]["tools"])

    async def call(self, name, args):
        return await self.request("mcpServer/tool/call", {
            "server": SERVER_NAME, "threadId": self.thread_id, "tool": name, "arguments": args,
        })


class Claude(Peer):
    async def request(self, subtype, **params):
        number = str(uuid4())
        await self.send({"type": "control_request", "request_id": number,
                         "request": {"subtype": subtype, **params}})
        async with asyncio.timeout(40):
            while True:
                message = await self.receive()
                response = message.get("response", {})
                if message.get("type") == "control_response" and response.get("request_id") == number:
                    if response["subtype"] != "success":
                        raise AcceptanceError(f"Claude Code rejected {subtype}.")
                    return response["response"]

    async def connect(self, directory):
        init = await self.request("initialize")
        needed = {"mcp_call_result_not_for_model_v1", "mcp_call_soft_error_result_v1",
                  "mcp_call_check_permissions_v1"}
        if not needed.issubset(init["capabilities"]):
            raise AcceptanceError("Claude Code lacks the required local MCP control capabilities.")
        async with asyncio.timeout(40):
            while True:
                result = await self.request("mcp_status")
                for server in result["mcpServers"]:
                    if server["name"] != SERVER_NAME:
                        continue
                    if server["status"] == "connected":
                        return {tool["name"] for tool in server["tools"]}
                    if server["status"] != "pending":
                        raise AcceptanceError("Claude Code could not connect to the research server.")
                await asyncio.sleep(.5)

    async def call(self, name, args):
        return await self.request("mcp_call", tool=f"mcp__{SERVER_NAME}__{name}", arguments=args,
                                  check_permissions=True, result_not_for_model=True, soft_error_result=True)


@asynccontextmanager
async def native_client(client, url, token):
    with TemporaryDirectory(prefix="aw-accept-") as tmp:
        directory = Path(tmp)
        env = {**_client_env(token), "HOME": tmp}
        if client == "codex":
            env.update(CODEX_HOME=tmp, RUST_LOG="off")
            (directory / "config.toml").write_text(
                f'mcp_oauth_credentials_store = "file"\n[analytics]\nenabled = false\n'
                f'[mcp_servers.{SERVER_NAME}]\nurl = {json.dumps(url)}\n'
                f'bearer_token_env_var = "{TOKEN_VAR}"\n')
            command = ["codex", "app-server", "--listen", "stdio://"]
            peer_type = Codex
        else:
            env.update(CLAUDE_CONFIG_DIR=tmp, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
            server = {"type": "http", "url": url, "headers": {"Authorization": "Bearer ${" + TOKEN_VAR + "}"}}
            command = ["claude", "--bare", "-p", "--no-session-persistence", "--input-format", "stream-json",
                       "--output-format", "stream-json", "--verbose", "--strict-mcp-config", "--mcp-config",
                       json.dumps({"mcpServers": {SERVER_NAME: server}}), "--allowedTools",
                       *[f"mcp__{SERVER_NAME}__{name}" for name in sorted(TOOLS)]]
            peer_type = Claude
        proc = await asyncio.create_subprocess_exec(
            *command, cwd=directory, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=2 * 1024 * 1024)
        try:
            peer = peer_type(proc)
            if await peer.connect(directory) != TOOLS:
                raise AcceptanceError("Native client did not discover the seven expected tools.")
            yield peer
        finally:
            if proc.returncode is None:
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except TimeoutError:
                proc.kill()
                await proc.wait()
