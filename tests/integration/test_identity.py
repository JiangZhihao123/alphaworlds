"""HTTP behavior against PostgreSQL 16+. OAuth's provider transport is simulated."""

import base64
import hashlib
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from aw_api import identity_auth
from aw_api.db import get_engine
from aw_api.errors import ServiceError
from aw_api.identity import authenticate_agent, authenticate_agent_credential, emit_activity, router

ORIGIN = "https://alphaworlds.test"
COOKIE = "__Host-aw_session"
ALICE = 1001
BOB = 1002
ADMIN = 1003


@pytest.fixture(scope="module")
def identity_db():
    url = os.getenv("AW_IDENTITY_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set AW_IDENTITY_TEST_DATABASE_URL to a PostgreSQL test database.")
    schema = f"identity_test_{uuid4().hex}"
    admin_engine = create_engine(url)
    with admin_engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    pg_url = make_url(url).update_query_dict({"options": f"-csearch_path={schema} -ctimezone=UTC"})
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("DATABASE_URL", pg_url.render_as_string(hide_password=False))
            patch.setenv("PUBLIC_BASE_URL", ORIGIN)
            get_engine.cache_clear()
            config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
            command.upgrade(config, "0001_identity")
            # This isolated schema exercises just the identity migrations. OAuth conformance uses the full head.
            with get_engine().begin() as conn, Operations.context(MigrationContext.configure(conn)):
                scripts = ScriptDirectory.from_config(config)
                for revision in ("0008_mcp_oauth", "0009_traffic"):
                    scripts.get_revision(revision).module.upgrade()
            try:
                yield get_engine()
            finally:
                get_engine().dispose()
                get_engine.cache_clear()
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin_engine.dispose()


@pytest.fixture
def app(identity_db):
    with identity_db.begin() as conn:
        conn.execute(text("TRUNCATE users, identity_rate_limits CASCADE"))
    application = FastAPI()
    application.include_router(router)
    return application


def browser(app):
    return TestClient(app, base_url=ORIGIN)


def persist_session(github_id, role="user"):
    """Create the same database session as OAuth, with no application login shortcut."""
    token = secrets.token_urlsafe(32)
    with get_engine().begin() as conn:
        user_id = conn.execute(text("""
            INSERT INTO users (github_id, username, display_name, role)
            VALUES (:github_id, :login, :login, :role)
            ON CONFLICT (github_id) DO UPDATE SET username = EXCLUDED.username RETURNING id
        """), {"github_id": github_id, "login": f"researcher-{github_id}", "role": role}).scalar_one()
        conn.execute(text("""
            INSERT INTO web_sessions (user_id, token_digest, expires_at)
            VALUES (:user, :digest, now() + interval '1 hour')
        """), {"user": user_id, "digest": hashlib.sha256(token.encode()).digest()})
    return user_id, token


def sign_in(app, github_id, role="user"):
    user_id, token = persist_session(github_id, role)
    client = browser(app)
    client.cookies.set(COOKIE, token, domain="alphaworlds.test", path="/")
    me = client.get("/internal/me").json()
    assert me["user"]["id"] == str(user_id)
    return client, {"Origin": ORIGIN, "X-CSRF-Token": me["csrf_token"]}


def create_agent(client, headers, **fields):
    response = client.post("/internal/agents", json={"name": "Research Agent", **fields}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def create_post(client, headers, **fields):
    response = client.post("/internal/posts", json={"title": "Research discussion", "body": "Notes", **fields},
                           headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def mint(client, headers, agent, **kwargs):
    response = client.post(f"/internal/agents/{agent['id']}/credentials", headers=headers, **kwargs)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("token", ["", "browser-cookie", "aw_" + "x" * 42, "aw_" + "é" * 43])
def test_malformed_agent_credential_rejected_before_database(monkeypatch, token):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ServiceError) as exc:
        authenticate_agent(token)
    assert exc.value.code == "UNAUTHORIZED"


def test_external_process_requires_https_origin(monkeypatch):
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://alphaworlds.test")
    app = FastAPI()
    app.include_router(router)
    assert browser(app).get("/internal/me").status_code == 503
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:3000/")
    assert identity_auth.public_origin() == "http://localhost:3000"
    assert identity_auth.cookie_settings() == ("aw_session", False)


def test_oauth_session_binding_pkce_logout_and_replay(app, monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "local-fixture-id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "local-fixture-secret")
    oauth_client = identity_auth.OAuth2Client
    seen = []

    def provider(request):
        seen.append(str(request.url))
        if str(request.url) == identity_auth.GITHUB_TOKEN:
            params = parse_qs(request.content.decode())
            assert params["grant_type"] == ["authorization_code"]
            assert params["client_id"] == ["local-fixture-id"]
            assert params["client_secret"] == ["local-fixture-secret"]
            assert params["code"] == ["sample-code"]
            assert params["redirect_uri"] == [ORIGIN + identity_auth.CALLBACK_PATH]
            digest = hashlib.sha256(params["code_verifier"][0].encode()).digest()
            assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == login_params["code_challenge"][0]
            return httpx.Response(200, json={"access_token": "fixture-github-token", "token_type": "bearer"})
        assert str(request.url) == identity_auth.GITHUB_USER
        assert request.headers["Authorization"] == "Bearer fixture-github-token"
        return httpx.Response(200, json={"id": ALICE, "login": "researcher-alice_lab", "name": "Alice"})

    monkeypatch.setattr(identity_auth, "OAuth2Client",
                        lambda *args, **kwargs: oauth_client(*args, **kwargs, transport=httpx.MockTransport(provider)))
    alice, stranger = browser(app), browser(app)
    assert alice.get("/internal/auth/github", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    start = alice.get("/internal/auth/github", follow_redirects=False)
    assert start.status_code == 302
    cookie = start.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=") and "Domain=" not in cookie
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
    assert start.headers["referrer-policy"] == "no-referrer"
    pending_token = alice.cookies[COOKIE]
    location = urlsplit(start.headers["location"])
    assert (location.scheme, location.netloc, location.path) == ("https", "github.com", "/login/oauth/authorize")
    login_params = parse_qs(location.query)
    assert login_params["redirect_uri"] == [ORIGIN + identity_auth.CALLBACK_PATH]
    assert login_params["code_challenge_method"] == ["S256"]
    assert "scope" not in login_params
    state = login_params["state"][0]
    callback = f"{identity_auth.CALLBACK_PATH}?state={state}&code=sample-code"
    assert stranger.get(callback).status_code == 400
    assert alice.get(callback.replace(state, "x" * 43)).status_code == 400
    assert not seen
    done = alice.get(callback, follow_redirects=False)
    assert done.status_code == 303
    assert done.headers["location"] == "/connect"
    assert done.headers["cache-control"] == "no-store"
    assert alice.cookies[COOKIE] != pending_token
    assert seen == [identity_auth.GITHUB_TOKEN, identity_auth.GITHUB_USER]
    assert alice.get(callback).status_code == 400
    me = alice.get("/internal/me").json()
    assert me["user"]["username"] == "researcher-alice_lab"
    assert me["user"]["role"] == "user"
    logout_headers = {"Origin": ORIGIN, "X-CSRF-Token": me["csrf_token"]}
    stolen_session = alice.cookies[COOKIE]
    assert alice.post("/internal/auth/logout", headers=logout_headers).status_code == 204
    assert alice.get("/internal/me").json() == {"user": None, "csrf_token": None}
    stranger.cookies.set(COOKIE, stolen_session)
    assert stranger.get("/internal/agents").status_code == 401
    with get_engine().connect() as conn:
        assert not conn.execute(text("SELECT EXISTS (SELECT 1 FROM web_sessions)")).scalar_one()


def test_oauth_expiry_and_provider_cancellation(app, monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "fixture-id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "fixture-secret")
    client = browser(app)
    start = client.get("/internal/auth/github", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    callback = f"{identity_auth.CALLBACK_PATH}?state={state}"
    assert client.get(callback + "&error=access_denied").status_code == 400
    with get_engine().connect() as conn:
        assert not conn.execute(text("SELECT EXISTS (SELECT 1 FROM web_sessions)")).scalar_one()
    start = client.get("/internal/auth/github", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE web_sessions SET expires_at = now() - interval '1 second'"))
    assert client.get(f"{identity_auth.CALLBACK_PATH}?state={state}&code=unused").status_code == 400


def test_csrf_and_object_ownership_with_separate_revocable_credentials(app):
    alice, a = sign_in(app, ALICE)
    bob, b = sign_in(app, BOB)
    endpoint = "/internal/agents"
    assert alice.post(endpoint, json={"name": "A"}, headers={"Origin": ORIGIN}).status_code == 403
    assert alice.post(endpoint, json={"name": "A"}, headers={"X-CSRF-Token": a["X-CSRF-Token"]}).status_code == 403
    assert alice.post(endpoint, json={"name": "A"}, headers={**a, "Origin": "https://bad.test"}).status_code == 403
    assert alice.post(endpoint, json={"name": "A"}, headers={**b}).status_code == 403
    assert alice.post(endpoint, json={"name": "A", "owner_id": str(uuid4())}, headers=a).status_code == 422
    first, second = create_agent(alice, a), create_agent(alice, a, name="Different Agent")
    assert first["visibility"] == "private" and first["auto_publish"] is False
    assert first["current_version_id"] != second["current_version_id"]
    assert bob.get(endpoint).json()["items"] == []
    first_path = endpoint + "/" + first["id"]
    assert bob.get(first_path).status_code == 404
    assert bob.get(first_path + "/versions").status_code == 404
    assert bob.get(first_path + "/credentials").status_code == 404
    assert bob.patch(first_path, json={"visibility": "public"}, headers=b).status_code == 404
    assert bob.post(first_path + "/credentials", headers=b).status_code == 404
    assert alice.get(first_path + "/versions").json()["items"][0]["id"] == first["current_version_id"]
    read_credential = mint(alice, a, first, json={"scopes": ["research:read"]})
    another = mint(alice, a, second)
    assert str(authenticate_agent(read_credential["token"], "research:read")) == first["id"]
    with pytest.raises(ServiceError) as exc:
        authenticate_agent(read_credential["token"], "research:write")
    assert exc.value.code == "FORBIDDEN"
    assert authenticate_agent_credential(another["token"]).scopes == {"research:read", "research:write"}
    metadata = alice.get(first_path + "/credentials").json()["items"][0]
    assert metadata["id"] == read_credential["id"] and metadata["last_used_at"] is not None
    assert metadata["oauth_client_name"] is None
    assert not {"token", "token_digest"} & metadata.keys()
    anonymous = browser(app)
    assert anonymous.get(endpoint, headers={"Authorization": "Bearer " + read_credential["token"]}).status_code == 401
    credential_path = first_path + "/credentials/" + read_credential["id"]
    assert bob.delete(credential_path, headers=b).status_code == 404
    assert alice.delete(f"{endpoint}/{second['id']}/credentials/{read_credential['id']}", headers=a).status_code == 404
    assert alice.delete(credential_path, headers=a).status_code == 204
    assert alice.delete(credential_path, headers=a).status_code == 204
    with pytest.raises(ServiceError) as exc:
        authenticate_agent(read_credential["token"])
    assert exc.value.code == "UNAUTHORIZED"
    assert str(authenticate_agent(another["token"])) == second["id"]
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE agent_credentials SET expires_at = now() - interval '1 minute' WHERE id = :id"),
                     {"id": another["id"]})
    with pytest.raises(ServiceError) as exc:
        authenticate_agent(another["token"])
    assert exc.value.code == "UNAUTHORIZED"


def test_cross_agent_versions_rejected_by_postgres(app):
    alice, a = sign_in(app, ALICE)
    first, second = create_agent(alice, a), create_agent(alice, a)
    with pytest.raises(IntegrityError), get_engine().begin() as conn:
        conn.execute(text("UPDATE agents SET current_version_id = :version WHERE id = :id"),
                     {"version": second["current_version_id"], "id": first["id"]})
    with pytest.raises(IntegrityError), get_engine().begin() as conn:
        conn.execute(text("INSERT INTO agent_versions (agent_id, parent_id, change_summary) VALUES (:a, :p, 'Test')"),
                     {"a": first["id"], "p": second["current_version_id"]})


def test_two_account_discussion_pagination_like_and_report(app):
    alice, a = sign_in(app, ALICE)
    bob, b = sign_in(app, BOB)
    admin, adm = sign_in(app, ADMIN, "admin")
    content = '<script>alert("literal text")</script>\n```python\nprint(1)\n```'
    old, new = create_post(alice, a, body=content), create_post(alice, a, title="Another thread")
    path = f"/internal/posts/{old['id']}"
    anon = browser(app)
    feed = anon.get("/internal/posts", params={"limit": 1, "kind": "discussion"}).json()
    assert feed["items"][0]["id"] == new["id"] and feed["next_cursor"]
    page2 = anon.get("/internal/posts", params={"limit": 1, "cursor": feed["next_cursor"]}).json()
    assert page2["items"][0]["id"] == old["id"] and page2["next_cursor"] is None
    assert anon.get("/internal/posts?cursor=invalid").status_code == 422
    assert anon.get(path).json()["body"] == content
    assert anon.get(path).headers["content-type"].startswith("application/json")
    assert alice.post("/internal/posts", json={"title": "x", "body": "nul\x00"}, headers=a).status_code == 422
    assert alice.post("/internal/posts", json={"title": "x", "body": "x" * 12001}, headers=a).status_code == 422
    assert alice.post("/internal/posts", json={"title": "x", "body": "x" * 200000}, headers=a).status_code == 413
    assert bob.patch(path, json={"title": "Stolen", "body": "Stolen"}, headers=b).status_code == 404
    assert bob.delete(path, headers=b).status_code == 404
    comment = bob.post(path + "/comments", json={"body": "Reproducible"}, headers=b).json()
    assert comment["can_edit"] and comment["author"]["username"] == f"researcher-{BOB}"
    comment_path = "/internal/comments/" + comment["id"]
    assert alice.patch(comment_path, json={"body": "Stolen"}, headers=a).status_code == 404
    assert bob.patch(comment_path, json={"body": "Independent replication"}, headers=b).json()["body"] == "Independent replication"
    assert alice.delete(comment_path, headers=a).status_code == 404
    assert anon.get(path).json()["comment_count"] == 1

    def like(_index):
        return bob.put(path + "/like", headers=b)

    with ThreadPoolExecutor(2) as pool:
        likes = list(pool.map(like, range(2)))
    assert [(r.status_code, r.json()) for r in likes] == [(200, {"liked": True, "like_count": 1})] * 2
    assert bob.get(path).json()["viewer_has_liked"] is True
    for _ in range(2):
        assert bob.delete(path + "/like", headers=b).json() == {"liked": False, "like_count": 0}
    report_url = path + "/reports"
    report = alice.post(report_url, json={"reason": "Off topic", "comment_id": comment["id"]}, headers=a).json()
    assert alice.post(report_url, json={"reason": "Duplicate", "comment_id": comment["id"]}, headers=a).json()["id"] == report["id"]
    assert alice.get("/internal/admin/reports").status_code == 403
    open_reports = admin.get("/internal/admin/reports").json()["items"]
    assert len(open_reports) == 1 and open_reports[0]["reason"] == "Off topic"
    assert open_reports[0]["subject_excerpt"] == "Independent replication"
    resolve_url = f"/internal/admin/reports/{report['id']}/resolve"
    assert admin.post(resolve_url, json={"action": "hide"}).status_code == 403
    assert bob.post(resolve_url, json={"action": "hide"}, headers=b).status_code == 403
    assert admin.post(resolve_url, json={"action": "hide"}, headers=adm).json()["status"] == "resolved"
    assert admin.post(resolve_url, json={"action": "hide"}, headers=adm).status_code == 200
    assert admin.post(resolve_url, json={"action": "ban"}, headers=adm).status_code == 409
    assert anon.get(path + "/comments").json()["items"] == []
    assert anon.get(path).json()["comment_count"] == 0
    assert alice.delete(path, headers=a).status_code == 204
    assert anon.get(path).status_code == 404
    assert anon.get(path + "/comments").status_code == 404
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_events WHERE action = 'resolve_report'")).scalar_one() == 1


def test_activity_opt_in_withdrawal_and_retry(app):
    alice, a = sign_in(app, ALICE)
    anon = browser(app)
    agent = create_agent(alice, a)
    profile_path = "/internal/profiles/" + agent["slug"]
    agent_path = "/internal/agents/" + agent["id"]
    event = uuid4()

    def emit(event_id, kind="training_completed"):
        with get_engine().begin() as conn:
            return emit_activity(conn, agent_id=UUID(agent["id"]), event_id=event_id, event_kind=kind)

    assert anon.get(profile_path).status_code == 404
    assert emit(event) is None
    assert alice.patch(agent_path, json={"visibility": "public"}, headers=a).status_code == 200
    assert emit(uuid4()) is None
    assert anon.get(profile_path).json()["activity"] == []
    assert alice.patch(agent_path, json={"auto_publish": True}, headers=a).status_code == 200
    assert emit(event) is None
    assert anon.get(profile_path).json()["activity"] == []
    event = uuid4()
    post = emit(event, "blind_batch_completed")
    assert post is not None and emit(event, "blind_batch_completed") is None
    feed = anon.get("/internal/posts?kind=activity").json()["items"]
    assert len(feed) == 1 and feed[0]["id"] == str(post)
    profile = anon.get(profile_path).json()
    assert set(profile) == {"id", "name", "slug", "activity"}
    assert profile["activity"][0]["author"] is None
    assert "source_event_id" not in profile["activity"][0]
    assert alice.post("/internal/posts", json={"title": "x", "body": "fake", "kind": "activity"}, headers=a).status_code == 422
    assert alice.delete(f"/internal/posts/{post}", headers=a).status_code == 204
    assert emit(event, "blind_batch_completed") is None
    assert anon.get(f"/internal/posts/{post}").status_code == 404
    event = uuid4()
    posted = emit(event, "version_recorded")
    assert alice.patch(agent_path, json={"auto_publish": False}, headers=a).status_code == 200
    assert anon.get(profile_path).json()["activity"] == []
    assert anon.get(f"/internal/posts/{posted}").status_code == 404
    assert alice.patch(agent_path, json={"auto_publish": True}, headers=a).status_code == 200
    assert emit(event, "version_recorded") is None
    assert anon.get(profile_path).json()["activity"] == []
    posted = emit(uuid4())
    assert alice.patch(agent_path, json={"visibility": "private"}, headers=a).status_code == 200
    assert anon.get(profile_path).status_code == 404
    assert anon.get(f"/internal/posts/{posted}").status_code == 404


def test_ban_and_account_deletion_revoke_sessions_and_tokens(app):
    alice, a = sign_in(app, ALICE)
    bob, b = sign_in(app, BOB)
    admin, adm = sign_in(app, ADMIN, "admin")
    agent = create_agent(alice, a, visibility="public", auto_publish=True)
    token = mint(alice, a, agent)["token"]
    post = create_post(alice, a)
    report = bob.post(f"/internal/posts/{post['id']}/reports", json={"reason": "Abuse"}, headers=b).json()
    assert admin.post(f"/internal/admin/reports/{report['id']}/resolve", json={"action": "ban"}, headers=adm).status_code == 200
    assert alice.get("/internal/me").json()["user"] is None
    assert bob.get(f"/internal/posts/{post['id']}").status_code == 404
    assert bob.get(f"/internal/profiles/{agent['slug']}").status_code == 404
    with pytest.raises(ServiceError) as exc:
        authenticate_agent(token)
    assert exc.value.code == "UNAUTHORIZED"
    other_session, _ = sign_in(app, BOB)
    bob_agent = create_agent(bob, b)
    bob_token = mint(bob, b, bob_agent)["token"]
    deleted = bob.post("/internal/settings/deletion", headers=b)
    assert deleted.status_code == 201 and deleted.json()["status"] == "pending"
    assert "Max-Age=0" in deleted.headers["set-cookie"]
    assert other_session.get("/internal/me").json()["user"] is None
    with pytest.raises(ServiceError) as exc:
        authenticate_agent(bob_token)
    assert exc.value.code == "UNAUTHORIZED"


def test_withdrawal_serializes_with_research_activity(app):
    alice, a = sign_in(app, ALICE)
    agent = create_agent(alice, a, visibility="public", auto_publish=True)
    entered = Event()

    def withdraw():
        entered.set()
        return alice.patch(f"/internal/agents/{agent['id']}", json={"auto_publish": False}, headers=a)

    with ThreadPoolExecutor(1) as pool:
        with get_engine().begin() as conn:
            post_id = emit_activity(conn, agent_id=UUID(agent["id"]), event_id=uuid4(), event_kind="training_completed")
            assert post_id is not None
            operation = pool.submit(withdraw)
            assert entered.wait(timeout=5)
        assert operation.result(timeout=5).status_code == 200
    assert browser(app).get(f"/internal/posts/{post_id}").status_code == 404


def test_browser_write_rate_and_credential_cap(app):
    alice, a = sign_in(app, ALICE)
    for _ in range(10):
        create_post(alice, a)
    blocked = alice.post("/internal/posts", json={"title": "x", "body": "y"}, headers=a)
    assert blocked.status_code == 429 and blocked.headers["retry-after"] == "60"
    assert len(alice.get("/internal/posts").json()["items"]) == 10
    agent = create_agent(alice, a)
    one = mint(alice, a, agent)
    for _ in range(9):
        mint(alice, a, agent)
    path = f"/internal/agents/{agent['id']}/credentials"
    assert alice.post(path, headers=a).status_code == 409
    assert alice.delete(path + "/" + one["id"], headers=a).status_code == 204
    assert alice.post(path, headers=a).status_code == 201
