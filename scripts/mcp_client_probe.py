"""Probe native MCP clients in disposable local configurations without a model turn."""

import argparse
import asyncio
import getpass
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

SERVER_NAME = "alphaworlds"
TOKEN_VAR = "ALPHAWORLDS_MCP_TOKEN"


def _client_env(token: str) -> dict[str, str]:
    env = {key: os.environ[key] for key in ("PATH", "LANG", "TMPDIR") if key in os.environ}
    return {**env, TOKEN_VAR: token}


async def _codex(directory: Path, url: str, env: dict[str, str]) -> None:
    config = directory / "codex"
    config.mkdir()
    (config / "config.toml").write_text(
        f'mcp_oauth_credentials_store = "file"\n'
        f'[analytics]\nenabled = false\n'
        f'[mcp_servers.{SERVER_NAME}]\nurl = {json.dumps(url)}\n'
        f'bearer_token_env_var = "{TOKEN_VAR}"\n',
    )
    proc = await asyncio.create_subprocess_exec(
        "codex", "app-server", "--listen", "stdio://",
        cwd=directory, env={**env, "CODEX_HOME": str(config)},
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )

    async def send(method: str, params: dict, number: int | None = None):
        payload = {"jsonrpc": "2.0", "method": method, "params": params}
        if number is not None:
            payload["id"] = number
        proc.stdin.write((json.dumps(payload) + "\n").encode())
        await proc.stdin.drain()
        if number is None:
            return
        async with asyncio.timeout(20):
            while line := await proc.stdout.readline():
                message = json.loads(line)
                if message.get("id") == number:
                    if "error" in message:
                        raise RuntimeError(f"Codex {method} failed with code {message['error']['code']}.")
                    return message["result"]
        raise RuntimeError(f"Codex exited during {method}.")

    try:
        await send("initialize", {
            "clientInfo": {"name": "alphaworlds_mcp_probe", "version": "1.0"},
            "capabilities": {"experimentalApi": True},
        }, 1)
        await send("initialized", {})
        thread = await send("thread/start", {"cwd": str(directory), "ephemeral": True}, 2)
        thread_id = thread["thread"]["id"]
        status = await send("mcpServerStatus/list", {
            "threadId": thread_id, "serverName": SERVER_NAME, "detail": "toolsAndAuthOnly",
        }, 3)
        tools = status["data"][0]["tools"]
        if len(tools) != 7 or "get_research_history" not in tools:
            raise RuntimeError("Codex did not discover the seven AlphaWorlds tools.")
        result = await send("mcpServer/tool/call", {
            "threadId": thread_id, "server": SERVER_NAME, "tool": "get_research_history",
            "arguments": {"limit": 1},
        }, 4)
        content = result.get("structuredContent") or {}
        if result.get("isError") or content.get("ok") is not True:
            raise RuntimeError("Codex research history call failed. Check the Bearer scope and service logs.")
        print(f"Codex discovered 7 tools and read research history (trace {content['trace_id']}).")
    finally:
        if proc.returncode is None:
            proc.terminate()
        await proc.wait()


def _claude(directory: Path, url: str, env: dict[str, str]) -> None:
    config = directory / "claude"
    config.mkdir()
    env = {
        **env, "CLAUDE_CONFIG_DIR": str(config), "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    server = {"type": "http", "url": url, "headers": {"Authorization": "Bearer ${" + TOKEN_VAR + "}"}}
    options = {"env": env, "cwd": directory, "capture_output": True, "text": True, "timeout": 20}
    added = subprocess.run(["claude", "mcp", "add-json", "--scope", "user", SERVER_NAME, json.dumps(server)], **options)
    if added.returncode != 0:
        raise RuntimeError("Claude Code rejected the isolated MCP configuration.")
    listed = subprocess.run(["claude", "mcp", "list"], **options)
    if listed.returncode != 0 or not any(
        line.startswith(f"{SERVER_NAME}: ") and line.endswith("Connected") for line in listed.stdout.splitlines()
    ):
        raise RuntimeError("Claude Code could not connect with the configured Bearer credential.")
    print("Claude Code authenticated and connected (mcp list health check).")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", choices=["codex", "claude"])
    parser.add_argument("url", help="Exact HTTPS /mcp endpoint, or loopback HTTP for development")
    args = parser.parse_args()
    url = urlsplit(args.url)
    if (
        not url.hostname or url.path != "/mcp" or url.query or url.fragment or url.username is not None
        or not (url.scheme == "https" or url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"})
    ):
        parser.error("Specify an exact /mcp URL without credentials, a query string, or a fragment.")
    token = os.getenv(TOKEN_VAR) or getpass.getpass("AlphaWorlds Agent credential: ")
    env = _client_env(token)
    try:
        with TemporaryDirectory(prefix="aw-mcp-probe-") as workspace:
            directory = Path(workspace)
            if args.client == "codex":
                asyncio.run(_codex(directory, args.url, env))
            else:
                _claude(directory, args.url, env)
    except (OSError, RuntimeError, TimeoutError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
