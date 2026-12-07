"""Optional no-model native-client OAuth probes using isolated client configurations."""

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import time

import pytest

from test_mcp_oauth import site


def approve_in_browser(site, browser, url):
    script = Path(__file__).with_name("mcp_consent_browser.cjs")
    data = {"origin": site.origin, "session": browser.cookies["aw_session"], "authorizationUrl": url}
    subprocess.run(["node", str(script)], cwd=script.parents[2] / "apps/web", input=json.dumps(data),
                   text=True, check=True, timeout=40)


@asynccontextmanager
async def native_process(args, directory, env):
    proc = await asyncio.create_subprocess_exec(*args, cwd=directory, env=env, stdin=asyncio.subprocess.PIPE,
                                               stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        yield proc
    finally:
        if proc.returncode is None:
            proc.terminate()
        await asyncio.wait_for(proc.wait(), 10)


def cli_env():
    # Claude's macOS Keychain needs the actual OS home. CLAUDE_CONFIG_DIR gives this probe its own credential entry.
    return {key: os.environ[key] for key in ("PATH", "LANG", "TMPDIR", "USER", "LOGNAME", "HOME") if key in os.environ}


@pytest.mark.skipif(not shutil.which("codex"), reason="Codex CLI is not installed")
async def test_codex_native_oauth(site, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from accept_clients_native import Codex, TOOLS

    env = {**cli_env(), "CODEX_HOME": str(tmp_path)}
    (tmp_path / "config.toml").write_text(
        'mcp_oauth_credentials_store = "file"\n[analytics]\nenabled = false\n'
        f'[mcp_servers.alphaworlds]\nurl = {json.dumps(site.resource)}\n'
    )
    args = ["codex", "app-server", "--listen", "stdio://"]
    async with native_process(args, tmp_path, env) as proc:
        peer = Codex(proc)
        await peer.request("initialize", {"clientInfo": {"name": "oauth_probe", "version": "1"},
                                         "capabilities": {"experimentalApi": True}})
        await peer.send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        login = await peer.request("mcpServer/oauth/login", {"name": "alphaworlds", "timeoutSecs": 30})
        with site.browser() as browser:
            approve_in_browser(site, browser, login["authorizationUrl"])
        async with asyncio.timeout(30):
            while True:
                event = await peer.receive()
                if event.get("method") == "mcpServer/oauthLogin/completed":
                    assert event["params"]["success"]
                    break
    async with native_process(args, tmp_path, env) as proc:
        peer = Codex(proc)
        assert await peer.connect(tmp_path) == TOOLS
        result = await peer.call("get_research_history", {"limit": 1})
        assert result["structuredContent"]["ok"] and result["structuredContent"]["data"]["versions"]


def claude_login(site, tmp_path, env):
    import pty

    master, slave = pty.openpty()
    try:
        with subprocess.Popen(["claude", "mcp", "login", "alphaworlds", "--no-browser"], cwd=tmp_path,
                              env=env, stdin=slave, stdout=slave, stderr=slave) as proc:
            try:
                output = b""
                approved = False
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        if approved and proc.returncode == 0:
                            return
                        pytest.fail("Claude Code exited before browser authorization.")
                    if not select.select([master], [], [], 0.25)[0]:
                        continue
                    output += os.read(master, 16 * 1024)
                    url = re.search(re.escape(site.origin.encode()) + rb"/authorize\?[!-~]+(?=[\x00-\x20])", output)
                    if url and not approved and b"Waiting for authorization" in output:
                        with site.browser() as browser:
                            approve_in_browser(site, browser, url[0].decode())
                        approved = True
                pytest.fail("Claude Code did not start browser authorization.")
            finally:
                if proc.poll() is None:
                    proc.kill()
    finally:
        os.close(slave)
        os.close(master)


@pytest.mark.skipif(os.name != "posix" or not shutil.which("claude"), reason="Requires a native POSIX Claude Code CLI")
async def test_claude_native_oauth(site, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from accept_clients_native import Claude, TOOLS

    profile = tmp_path / "client"
    profile.mkdir()
    env = {**cli_env(), "CLAUDE_CONFIG_DIR": str(profile), "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
           "DISABLE_AUTOUPDATER": "1", "TERM": "dumb", "NO_COLOR": "1"}
    opts = {"env": env, "cwd": tmp_path, "capture_output": True, "check": True, "timeout": 20}
    subprocess.run(["claude", "mcp", "add", "--scope", "user", "--transport", "http", "alphaworlds", site.resource], **opts)
    try:
        await asyncio.to_thread(claude_login, site, tmp_path, env)
        config = json.dumps({"mcpServers": {"alphaworlds": {"type": "http", "url": site.resource}}})
        args = ["claude", "-p", "--no-session-persistence", "--input-format", "stream-json",
                "--output-format", "stream-json", "--verbose", "--strict-mcp-config", "--mcp-config", config,
                "--allowedTools", "mcp__alphaworlds__get_research_history"]
        async with native_process(args, tmp_path, env) as proc:
            peer = Claude(proc)
            assert await peer.connect(tmp_path) == TOOLS
            result = await peer.call("get_research_history", {"limit": 1})
            assert result["structuredContent"]["ok"] and result["structuredContent"]["data"]["versions"]
    finally:
        subprocess.run(["claude", "mcp", "logout", "alphaworlds"], **opts)
