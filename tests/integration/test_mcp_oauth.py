"""Native OAuth over loopback HTTP, with real PostgreSQL app/worker privileges."""

import base64
import hashlib
import os
import re
import secrets
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
import uvicorn
from starlette.responses import Response
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata
from sqlalchemy import create_engine

from aw_api import identity_auth
from aw_api.main import create_app
from aw_api.research_sql import query
from test_research import db_role

CALLBACK = "http://127.0.0.1:32123/callback"
SCOPES = "research:read research:write"


@dataclass
class Site:
    origin: str
    db: object
    users: list = field(default_factory=list)
    clients: list = field(default_factory=list)

    @property
    def resource(self):
        return self.origin + "/mcp"

    def browser(self, *, signed_in=True):
        browser = httpx.Client(base_url=self.origin, trust_env=False)
        if signed_in:
            nonce = secrets.token_urlsafe(32)
            with self.db.begin() as conn:
                user = query(conn, """INSERT INTO users(github_id,username,display_name)
                    VALUES (:github,'oauth-test','OAuth test') RETURNING id""", github=uuid4().int >> 67).scalar_one()
                self.users.append(user)
                query(conn, """INSERT INTO web_sessions(user_id,token_digest,expires_at)
                    VALUES (:user,:digest,now()+interval '1 hour')""", user=user, digest=identity_auth.digest(nonce))
            signed_in = Response()
            identity_auth.set_browser_cookie(signed_in, nonce, max_age=3600)
            browser.cookies.extract_cookies(httpx.Response(
                200, request=httpx.Request("GET", self.origin), headers=signed_in.headers
            ))
        return browser

    def register(self, browser, **fields):
        response = browser.post("/register", json={
            "client_name": "Test <native>", "redirect_uris": [CALLBACK],
            "token_endpoint_auth_method": "none", **fields,
        })
        response.raise_for_status()
        client = response.json()
        self.clients.append(client["client_id"])
        return client

    def begin(self, browser, client, **options):
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        params = {"response_type": "code", "client_id": client["client_id"], "redirect_uri": CALLBACK,
                  "state": secrets.token_urlsafe(24), "code_challenge_method": "S256", "code_challenge": challenge,
                  "resource": self.resource, "scope": SCOPES, **options}
        response = browser.get("/authorize", params=params)
        assert response.status_code == 302
        return response.headers["location"], params, verifier

    def approval(self, browser, path, *, decision="allow", agent="new"):
        shown = browser.get(path)
        assert shown.headers.get_list("referrer-policy") == ["same-origin"]
        shown.raise_for_status()
        response = browser.post(path, data={"decision": decision, "agent": agent, "csrf": csrf_in(shown)},
                                headers={"Origin": self.origin})
        assert response.status_code == 303, response.status_code
        return response.headers["location"]

    def grant(self, browser, client, *, agent="new", **options):
        path, params, verifier = self.begin(browser, client, **options)
        callback = self.approval(browser, path, agent=agent)
        fields = parse_qs(urlsplit(callback).query)
        assert fields["state"] == [params["state"]] and fields["iss"] == [self.origin + "/"]
        form = {"grant_type": "authorization_code", "code": fields["code"][0], "client_id": client["client_id"],
                "redirect_uri": params["redirect_uri"], "code_verifier": verifier, "resource": self.resource}
        if "client_secret" in client:
            form["client_secret"] = client["client_secret"]
        return form


def csrf_in(page):
    return re.search(r'name="csrf" value="([0-9a-f]{64})"', page.text)[1]


def rpc(browser, token, tool=None):
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream"}
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    if tool:
        message.update(method="tools/call", params={"name": tool, "arguments": {}})
    return browser.post("/mcp", json=message, headers=headers)


@pytest.fixture
def site(monkeypatch):
    url = os.getenv("MCP_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set MCP_TEST_DATABASE_URL to the disposable migrated PostgreSQL database.")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("AW_ENV", "test")
    admin = create_engine(url)
    # Keep the site's session cookie off the native clients' localhost / IPv4 callbacks.
    with socket.socket(socket.AF_INET6) as sock:
        sock.bind(("::1", 0))
        origin = f"http://[::1]:{sock.getsockname()[1]}"
        monkeypatch.setenv("PUBLIC_BASE_URL", origin)
        target = Site(origin, admin)
        with db_role("aw_app"):
            server = uvicorn.Server(uvicorn.Config(create_app(), log_level="warning", access_log=False))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 5
                while not server.started:
                    assert thread.is_alive() and time.monotonic() < deadline
                    time.sleep(0.01)
                yield target
            finally:
                server.should_exit = True
                thread.join(5)
        with admin.begin() as conn:
            # Registration is scoped to this test server's unique ephemeral issuer.
            query(conn, "DELETE FROM users WHERE id=ANY(:ids)", ids=target.users)
            query(conn, "DELETE FROM mcp_oauth_clients WHERE issuer=:issuer", issuer=origin + "/")
            query(conn, "DELETE FROM identity_rate_limits WHERE actor=ANY(:actors)",
                  actors=[str(user) for user in target.users])
    admin.dispose()


def test_discovery_client_registration_and_callback_restrictions(site):
    with site.browser(signed_in=False) as browser:
        response = rpc(browser, "invalid")
        assert response.status_code == 401
        assert site.origin + "/.well-known/oauth-protected-resource/mcp" in response.headers["www-authenticate"]
        for suffix in ("/mcp", ""):
            prm = browser.get("/.well-known/oauth-protected-resource" + suffix)
            assert prm.json()["resource"] == site.resource and prm.json()["authorization_servers"] == [site.origin + "/"]
            assert set(prm.json()["scopes_supported"]) == set(SCOPES.split())
            assert "no-store" in prm.headers["cache-control"]
        metadata = browser.get("/.well-known/oauth-authorization-server").json()
        assert metadata["code_challenge_methods_supported"] == ["S256"]
        assert metadata["registration_endpoint"] == site.origin + "/register"
        assert metadata["authorization_response_iss_parameter_supported"] is True
        assert metadata["client_id_metadata_document_supported"] is False
        for uri in ("https://outside.test/callback", "http://localhost.other.test/callback",
                    CALLBACK + "?to=external", CALLBACK + "#fragment", "http://u@127.0.0.1/callback",
                    "http://localhost/other", "http://[::1]:54321/callback"):
            assert browser.post("/register", json={"redirect_uris": [uri]}).json()["error"] == "invalid_redirect_uri"
        assert browser.post("/register", json={"redirect_uris": [CALLBACK], "scope": "not-granted"}).status_code == 400
        client = site.register(browser)
        path, params, _ = site.begin(browser, client, redirect_uri="http://127.0.0.1:43210/callback")
        assert path.startswith("/oauth/consent?")
        for fields in ({"redirect_uri": "http://localhost:43210/callback"}, {"redirect_uri": CALLBACK + "/other"},
                       {"client_id": "https://outside.test/some-client.json"}):
            invalid = browser.get("/authorize", params={**params, **fields})
            assert invalid.status_code == 400 and "location" not in invalid.headers
        for fields in ({"scope": "extra"}, {"resource": site.origin + "/other"}, {"code_challenge": "short"}):
            invalid = browser.get("/authorize", params={**params, **fields})
            assert "error=" in invalid.headers["location"] and "code=" not in invalid.headers["location"]
        assert browser.get("/authorize", params={**params, "code_challenge_method": "plain"}).status_code == 400
        assert browser.get(path).headers["x-robots-tag"] == "noindex"
        assert browser.get("/.well-known/oauth-protected-resource/mcp", headers={"Host": "outside.test"}).status_code == 421


def test_single_consent_pkce_scopes_rotation_and_replay(site):
    with site.browser() as browser, site.browser() as other:
        client = site.register(browser, token_endpoint_auth_method="client_secret_post")
        alien = site.register(other)
        form = site.grant(browser, client, scope="research:read")
        owned = browser.get("/internal/agents").json()["items"]
        assert len(owned) == 1 and owned[0]["visibility"] == "private" and not owned[0]["auto_publish"]
        metadata = browser.get(f"/internal/agents/{owned[0]['id']}/credentials").json()["items"][0]
        assert metadata["oauth_client_name"] == "Test <native>"
        assert set(metadata) == {"id", "scopes", "created_at", "expires_at", "revoked_at", "last_used_at", "oauth_client_name"}
        assert other.get("/internal/agents").json()["items"] == []
        for overrides in ({"resource": site.origin}, {"code_verifier": secrets.token_urlsafe(32)},
                          {"redirect_uri": "http://127.0.0.1:12345/callback"},
                          {"client_secret": "incorrect"}, {"client_id": alien["client_id"]}):
            assert browser.post("/token", data={**form, **overrides}).status_code in {400, 401}
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: browser.post("/token", data=form), range(2)))
        assert sorted(r.status_code for r in results) == [200, 400]
        token = next(r.json() for r in results if r.status_code == 200)
        assert token["scope"] == "research:read" and 0 < token["expires_in"] <= 3600
        assert rpc(browser, token["access_token"], "get_research_history").json()["result"]["structuredContent"]["ok"]
        assert rpc(browser, token["access_token"], "get_world").json()["result"]["structuredContent"]["error"]["code"] == "FORBIDDEN"
        assert rpc(browser, token["refresh_token"]).status_code == 401
        with site.db.connect() as conn:
            row = query(conn, """SELECT cl.metadata,cl.secret_digest,c.token_digest,g.access_digest,g.refresh_digest,g.code_digest
                FROM mcp_oauth_grants g JOIN mcp_oauth_clients cl ON cl.id=g.client_id
                JOIN agent_credentials c ON c.id=g.credential_id WHERE cl.id=:client""", client=client["client_id"]).one()
            assert row.secret_digest == identity_auth.digest(client["client_secret"])
            assert "client_secret" not in row.metadata and row.token_digest is None and row.code_digest is None
            assert row.access_digest == identity_auth.digest(token["access_token"])
            assert row.refresh_digest == identity_auth.digest(token["refresh_token"])
        refresh = {"grant_type": "refresh_token", "client_id": client["client_id"], "client_secret": client["client_secret"],
                   "refresh_token": token["refresh_token"], "resource": site.resource}
        assert browser.post("/token", data={**refresh, "scope": SCOPES}).json()["error"] == "invalid_scope"
        assert browser.post("/token", data={**refresh, "resource": site.origin + "/other"}).json()["error"] == "invalid_target"
        new = browser.post("/token", data=refresh).json()
        assert new["access_token"] != token["access_token"] and new["refresh_token"] != token["refresh_token"]
        assert rpc(browser, token["access_token"]).status_code == 401 and rpc(browser, new["access_token"]).status_code == 200
        assert browser.post("/token", data=refresh).json()["error"] == "invalid_grant"
        assert rpc(browser, new["access_token"]).status_code == 401
        assert browser.post("/token", data={**refresh, "refresh_token": new["refresh_token"]}).status_code == 400


def test_consent_ownership_preexisting_agent_cancel_and_revocation(site):
    with site.browser() as browser, site.browser() as other:
        csrf = browser.get("/internal/me").json()["csrf_token"]
        headers = {"Origin": site.origin, "X-CSRF-Token": csrf}
        owned = browser.post("/internal/agents", headers=headers, json={"name": "Established"}).json()["id"]
        other_csrf = other.get("/internal/me").json()["csrf_token"]
        foreign = other.post("/internal/agents", headers={"Origin":site.origin, "X-CSRF-Token":other_csrf},
                             json={"name":"Someone else"}).json()["id"]
        client = site.register(browser)
        path, params, _ = site.begin(browser, client)
        shown = browser.get(path)
        assert "Established" in shown.text and "Someone else" not in shown.text and "Test &lt;native&gt;" in shown.text
        assert other.get(path).status_code == 400
        data = {"decision":"allow", "agent":owned, "csrf":csrf}
        assert browser.post(path, data=data).status_code == 403
        assert browser.post(path, headers={"Origin":"null", "Sec-Fetch-Site":"same-origin"}, data=data).status_code == 403
        assert browser.post(path, headers={"Origin":site.origin}, data={**data, "csrf":"wrong"}).status_code == 403
        assert browser.post(path, headers=headers, data={**data,"agent":foreign}).status_code == 404
        cancel = parse_qs(urlsplit(site.approval(browser, path, decision="deny")).query)
        assert cancel["error"] == ["access_denied"] and cancel["state"] == [params["state"]] and "code" not in cancel
        assert browser.post(path, headers=headers, data=data).status_code == 400
        credentials = f"/internal/agents/{owned}/credentials"
        assert browser.get(credentials).json()["items"] == []
        for revoke_via in ("website", "client"):
            form = site.grant(browser, client, agent=owned)
            t = browser.post("/token", data=form).json()
            if revoke_via == "website":
                cred = browser.get(credentials).json()["items"][0]["id"]
                assert browser.delete(f"{credentials}/{cred}", headers=headers).status_code == 204
            else:
                assert browser.post("/revoke", data={"client_id":client["client_id"],"token":t["refresh_token"]}).status_code == 200
            assert rpc(browser, t["access_token"]).status_code == 401
            assert browser.post("/token", data={"client_id":client["client_id"], "grant_type":"refresh_token",
                                                "refresh_token":t["refresh_token"]}).status_code == 400


def test_github_continuation_is_bound_to_original_browser_request(site, monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "local-oauth-fixture")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "local-oauth-fixture-secret")
    github = uuid4().int >> 67
    monkeypatch.setattr(identity_auth, "github_identity", lambda code, verifier: (github, "local-user", "Local user"))
    with site.browser(signed_in=False) as browser:
        client = site.register(browser)
        path, _, _ = site.begin(browser, client)
        link = re.search(r'href="(/internal/auth/github\?mcp_request=[^"]+)"', browser.get(path).text)[1]
        with site.browser(signed_in=False) as stranger:
            assert stranger.get(link).status_code == 400
        def github_login():
            start = browser.get(link)
            assert start.status_code == 302
            state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
            return {"state":state, "code":"fixture-completion", "return_to":"https://outside.test"}
        callback = github_login()
        denied = browser.get(identity_auth.CALLBACK_PATH, params={"state": callback["state"], "error": "access_denied"})
        assert denied.status_code == 303
        assert parse_qs(urlsplit(denied.headers["location"]).query)["error"] == ["access_denied"]
        assert browser.get(path).status_code == 400
        path, _, _ = site.begin(browser, client)
        link = re.search(r'href="(/internal/auth/github\?mcp_request=[^"]+)"', browser.get(path).text)[1]
        callback = github_login()
        response = browser.get(identity_auth.CALLBACK_PATH, params=callback)
        assert response.status_code == 303 and response.headers["location"] == path
        with site.db.connect() as conn:
            site.users.append(query(conn, "SELECT id FROM users WHERE github_id=:github", github=github).scalar_one())
        assert "Create private Agent and authorize" in browser.get(path).text
        assert browser.get("/internal/agents").json()["items"] == []
        csrf = browser.get("/internal/me").json()["csrf_token"]
        browser.post("/internal/auth/logout", headers={"Origin":site.origin, "X-CSRF-Token":csrf}).raise_for_status()
        assert browser.get(path).status_code == 400
        path, _, _ = site.begin(browser, client)
        link = re.search(r'href="(/internal/auth/github\?mcp_request=[^"]+)"', browser.get(path).text)[1]
        callback = github_login()
        replacement, _, _ = site.begin(browser, client)
        response = browser.get(identity_auth.CALLBACK_PATH, params=callback)
        assert replacement != path and response.headers["location"] == "/connect"
        assert browser.get(path).status_code == 400


def test_account_deactivation_and_disaster_quarantine_block_pending_authority(site):
    with site.browser() as browser:
        client = site.register(browser)
        form = site.grant(browser, client)
        agent = browser.get("/internal/agents").json()["items"][0]["id"]
        t = browser.post("/token", data=form).json()
        unused = site.grant(browser, client, agent=agent)
        pending, _, _ = site.begin(browser, client)
        browser.get(pending).raise_for_status()
        csrf = browser.get("/internal/me").json()["csrf_token"]
        assert browser.post("/internal/settings/deletion", headers={"Origin":site.origin,"X-CSRF-Token":csrf}).status_code == 201
        assert browser.post("/token", data=unused).status_code == 400 and rpc(browser, t["access_token"]).status_code == 401
        assert browser.post("/token", data={"grant_type":"refresh_token", "client_id":client["client_id"],
                                            "refresh_token":t["refresh_token"]}).status_code == 400
        assert browser.get(pending).status_code == 400
        with site.db.begin() as conn:
            query(conn, "DELETE FROM users WHERE id=:id", id=site.users[-1])
            assert not query(conn, "SELECT FROM mcp_oauth_grants WHERE client_id=:id", id=client["client_id"]).all()
    with site.browser() as browser:
        client = site.register(browser)
        form = site.grant(browser, client)
        agent = browser.get("/internal/agents").json()["items"][0]["id"]
        t = browser.post("/token", data=form).json()
        unused = site.grant(browser, client, agent=agent)
        pending, _, _ = site.begin(browser, client)
        # Quarantine this fixture's grants, sessions and pending requests as on an offline restore.
        with site.db.begin() as conn:
            query(conn, "DELETE FROM web_sessions WHERE user_id=:user", user=site.users[-1])
            query(conn, "DELETE FROM mcp_oauth_requests WHERE client_id=:id", id=client["client_id"])
            query(conn, "DELETE FROM mcp_oauth_grants WHERE client_id=:id", id=client["client_id"])
            query(conn, "UPDATE agent_credentials SET revoked_at=now() WHERE agent_id=:id", id=agent)
        assert browser.get(pending).status_code == 400 and browser.post("/token", data=unused).status_code == 400
        assert rpc(browser, t["access_token"]).status_code == 401
        assert browser.post("/token", data={"grant_type":"refresh_token", "client_id":client["client_id"],
                                            "refresh_token":t["refresh_token"]}).status_code == 400


def test_worker_roles_and_expiration(site):
    with site.db.connect() as conn:
        for table in ("mcp_oauth_clients","mcp_oauth_requests","mcp_oauth_grants","mcp_oauth_spent_refresh"):
            assert not query(conn, "SELECT has_table_privilege('aw_worker', :table, 'SELECT,INSERT,UPDATE,DELETE')",
                             table=table).scalar_one()
    with site.browser() as browser:
        client = site.register(browser)
        form = site.grant(browser, client)
        with site.db.begin() as conn:
            query(conn, "UPDATE mcp_oauth_grants SET code_expires_at=now() WHERE client_id=:id", id=client["client_id"])
        assert browser.post("/token", data=form).status_code == 400
        agent = browser.get("/internal/agents").json()["items"][0]["id"]
        token = browser.post("/token", data=site.grant(browser, client, agent=agent)).json()
        credentials = browser.get(f"/internal/agents/{agent}/credentials").json()["items"]
        assert len(credentials) == 2 and credentials[-1]["revoked_at"] is not None
        refresh = {"grant_type": "refresh_token", "client_id": client["client_id"],
                   "refresh_token": token["refresh_token"], "scope": "research:read"}
        refreshed = browser.post("/token", data=refresh)
        assert refreshed.status_code == 200 and refreshed.json()["scope"] == "research:read"
        token = refreshed.json()
        current = browser.get(f"/internal/agents/{agent}/credentials").json()["items"][0]
        assert current["scopes"] == ["research:read"]
        with site.db.connect() as conn:
            expires = query(conn, "SELECT refresh_expires_at FROM mcp_oauth_grants WHERE credential_id=:id",
                            id=current["id"]).scalar_one()
        assert datetime.fromisoformat(current["expires_at"]) == expires
        with site.db.begin() as conn:
            query(conn, "UPDATE mcp_oauth_grants SET access_expires_at=now(),refresh_expires_at=now() WHERE client_id=:id",
                  id=client["client_id"])
        assert rpc(browser, token["access_token"]).status_code == 401
        assert browser.post("/token", data={"grant_type":"refresh_token", "client_id":client["client_id"],
                                            "refresh_token":token["refresh_token"]}).status_code == 400


def test_existing_grant_stays_bound_to_owner_agent_and_credential_scopes(site):
    with site.browser() as browser, site.browser() as other:
        client = site.register(browser, client_name=None)
        form = site.grant(browser, client)
        agent = browser.get("/internal/agents").json()["items"][0]["id"]
        credential = browser.get(f"/internal/agents/{agent}/credentials").json()["items"][0]
        assert credential["oauth_client_name"] == "MCP client"
        token = browser.post("/token", data=form).json()
        refresh = {"client_id": client["client_id"], "grant_type": "refresh_token", "refresh_token": token["refresh_token"]}
        with site.db.begin() as conn:
            query(conn, "UPDATE agent_credentials SET scopes=ARRAY['research:read'] WHERE id=:id", id=credential["id"])
        assert rpc(browser, token["access_token"]).status_code == 401
        assert browser.post("/token", data=refresh).status_code == 400
        other_id = other.get("/internal/me").json()["user"]["id"]
        with site.db.begin() as conn:
            query(conn, "UPDATE agent_credentials SET scopes=:scopes WHERE id=:id", id=credential["id"], scopes=SCOPES.split())
            query(conn, "UPDATE agents SET owner_id=:owner WHERE id=:id", owner=other_id, id=agent)
        assert rpc(browser, token["access_token"]).status_code == 401
        assert browser.post("/token", data=refresh).status_code == 400


class ClientStorage:
    def __init__(self):
        self.tokens = self.client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client):
        self.client = client


async def test_official_sdk_discovers_authorizes_and_calls_research(site):
    storage = ClientStorage()
    with site.browser() as browser:
        callback = None

        async def open_consent(url):
            nonlocal callback
            consent = browser.get(url)
            assert consent.status_code == 302
            callback = parse_qs(urlsplit(site.approval(browser, consent.headers["location"])).query)

        async def complete():
            return callback["code"][0], callback["state"][0]

        metadata = OAuthClientMetadata(client_name="SDK", redirect_uris=[CALLBACK], token_endpoint_auth_method="none")
        auth = OAuthClientProvider(site.resource, metadata, storage, open_consent, complete)
        async with httpx.AsyncClient(auth=auth, trust_env=False) as http:
            async with streamable_http_client(site.resource, http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    assert len((await session.list_tools()).tools) == 7
                    history = await session.call_tool("get_research_history", {})
                    assert history.structuredContent["ok"] and len(history.structuredContent["data"]["versions"]) == 1
    assert storage.tokens.refresh_token and storage.client.client_id
