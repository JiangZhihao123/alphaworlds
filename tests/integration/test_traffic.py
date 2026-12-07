"""First-party traffic, cookie attribution and cohort reports on disposable PostgreSQL."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from email.utils import parsedate_to_datetime
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlsplit

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError, ProgrammingError

from aw_api import identity_auth, research_queue, traffic, worker
from aw_api.db import get_engine
from aw_api.main import create_app
from aw_api.research_sql import query
from test_research import (
    ORIGIN, ROOT, browser, db, db_role, erasure_databases, make_agent, research_db, submit, world,
)

VIEW = "/internal/traffic/view"
REPORT = "/internal/admin/traffic"
MARKER = "__Host-aw_traffic"
ZERO = dict(pageviews=0, visitor_days=0, connect_views=0, signups=0, first_trainers=0)


@pytest.fixture
def traffic_db(db):
    with db.begin() as conn:
        query(conn, "TRUNCATE traffic_daily")
    return db


def visit(client, page="/", source="direct", *, can_store=True, **headers):
    return client.post(VIEW, headers={"Origin": ORIGIN, **headers},
                       json={"page": page, "source": source, "can_store": can_store})


def test_only_fixed_same_origin_json_reaches_storage(traffic_db):
    client = TestClient(create_app(), base_url=ORIGIN)
    valid = {"page": "/", "source": "search", "can_store": True}
    for headers in ({}, {"Origin": "null"}, {"Origin": ORIGIN + "/"},
                    {"Origin": "https://other.test"}, [("Origin", ORIGIN), ("Origin", ORIGIN)]):
        assert client.post(VIEW, headers=headers, json=valid).status_code == 403
    headers = {"Origin": ORIGIN}
    for patch in ({"page": "/connect?agent=private"}, {"source": "unattributed"}, {"source": "https://other.test"},
                  {"can_store": "true"}, {"can_store": 1}, {"referrer": "secret-text"}):
        rejected = client.post(VIEW, headers=headers, json=valid | patch)
        assert rejected.status_code == 422 and "secret-text" not in rejected.text
    assert client.post(VIEW, headers=headers, json={"page": "/", "source": "search"}).status_code == 422
    assert client.post(VIEW, headers=headers, data=valid).status_code == 415
    assert client.post(VIEW, headers=headers | {"Content-Type": "application/json"},
                       content=iter([b" " * 256, b" " * 256, json.dumps(valid).encode()])).status_code == 413
    assert client.get(VIEW).status_code == 405
    with traffic_db.connect() as conn:
        assert query(conn, "SELECT count(*) FROM traffic_daily").scalar_one() == 0


def test_shared_cookie_first_source_utc_rollover_and_privacy(traffic_db, monkeypatch):
    # Keep the real HTTP client's cookie jar live while moving the server across midnight.
    day = datetime.now(UTC).date() + timedelta(days=2)
    first_day = day
    monkeypatch.setattr(traffic, "utc_today", lambda: day)
    app = create_app()
    a, b, cookieless = [TestClient(app, base_url=ORIGIN) for _ in range(3)]
    with db_role("aw_app"):
        first = visit(a, "/", "reddit_mcp")
        assert first.status_code == 204 and not first.content
        assert first.headers["cache-control"] == "no-store" and first.headers["x-robots-tag"] == "noindex"
        cookie = SimpleCookie(first.headers["set-cookie"])[MARKER]
        assert cookie.value == f"{day}.reddit_mcp" and cookie["path"] == "/" and not cookie["domain"]
        assert cookie["secure"] and cookie["httponly"] and cookie["samesite"].lower() == "lax"
        assert parsedate_to_datetime(cookie["expires"]) == datetime.combine(day + timedelta(days=1), time.min, UTC)
        assert visit(b, "/docs", "reddit_mcp").headers["set-cookie"] == first.headers["set-cookie"]
        for opts in ({}, {"can_store": False}):
            assert "set-cookie" not in visit(a, "/connect", "x", **opts).headers
        for signal in ({"DNT": "1"}, {"Sec-GPC": "1"}, {"Sec-GPC": "0, 1"}):
            for client in (a, cookieless):
                ignored = visit(client, "/research", "qa", **signal)
                assert ignored.status_code == 204 and "set-cookie" not in ignored.headers
        for _ in range(2):
            assert "set-cookie" not in visit(cookieless, "/worlds", "finrl", can_store=False).headers
        assert visit(cookieless, "/worlds", "finrl").status_code == 204
        day += timedelta(days=1)
        assert SimpleCookie(visit(a, "/connect", "github").headers["set-cookie"])[MARKER].value == f"{day}.github"
    with traffic_db.connect() as conn:
        assert set(query(conn, "SELECT day,source,page,pageviews,visitor_days FROM traffic_daily")) == {
            (first_day, "reddit_mcp", "/", 1, 1), (first_day, "reddit_mcp", "/connect", 2, 0),
            (first_day, "reddit_mcp", "/docs", 1, 1), (first_day, "finrl", "/worlds", 3, 1),
            (day, "github", "/connect", 1, 1),
        }


def test_atomic_page_counts_and_known_cookie_across_concurrent_views(traffic_db):
    client = TestClient(create_app(), base_url=ORIGIN)
    with db_role("aw_app"):
        visit(client, "/research", "ai").raise_for_status()
        with ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(lambda _: visit(client, "/research", "other"), range(18)))
        assert all(r.status_code == 204 and "set-cookie" not in r.headers for r in responses)
        with get_engine().connect() as conn:
            assert query(conn, "SELECT source,pageviews,visitor_days FROM traffic_daily").one() == ("ai", 19, 1)


def test_github_callback_records_only_first_signup_source(traffic_db, monkeypatch):
    monkeypatch.setenv("GITHUB_CLIENT_ID", "local-traffic-test")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "local-traffic-test")
    monkeypatch.setattr(identity_auth, "github_identity", lambda code, _: (int(code), "test-login", "Test User"))
    app = create_app()

    def login(github_id, source=None, *, marker=None, **headers):
        client = TestClient(app, base_url=ORIGIN)
        if source:
            visit(client, "/", source).raise_for_status()
        if marker:
            client.cookies.set(MARKER, marker, domain=urlsplit(ORIGIN).hostname, path="/")
        start = client.get("/internal/auth/github", follow_redirects=False)
        assert start.status_code == 302
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        result = client.get(identity_auth.CALLBACK_PATH, params={"code": str(github_id), "state": state},
                            headers=headers, follow_redirects=False)
        assert result.status_code == 303
        assert set(client.get("/internal/me").json()["user"]) == {"id", "username", "display_name", "role"}

    with traffic_db.begin() as conn:
        query(conn, "INSERT INTO users(github_id,username,display_name) VALUES(10,'legacy','Legacy')")
    with db_role("aw_app"):
        login(10, "github")
        login(11, "github")
        login(11, "reddit")
        login(11, "x", DNT="1")
        login(12)
        login(12, "reddit_mcp")
        login(13, "qa")
        login(14, "x", DNT="1")
        login(15, "github", **{"Sec-GPC": "1"})
        login(16, marker=f"{traffic.utc_today()}.unattributed")
        login(17, marker=f"{traffic.utc_today() - timedelta(days=1)}.x")
    with traffic_db.connect() as conn:
        assert dict(query(conn, "SELECT github_id, signup_source FROM users").all()) == {
            10: None, 11: "github", 12: "unattributed", 13: "qa", 14: None, 15: None,
            16: "unattributed", 17: "unattributed",
        }


def test_admin_and_cli_report_completed_training_for_the_signup_cohort(traffic_db, monkeypatch):
    monkeypatch.setenv("PGTZ", "Asia/Shanghai")
    db = traffic_db
    app = create_app()
    client = TestClient(app, base_url=ORIGIN)
    today = traffic.utc_today()
    midnight = datetime.combine(today, time.min, UTC)
    day7 = midnight - timedelta(days=6)
    assert client.get(REPORT).status_code == 401
    with db_role("aw_app"):
        with get_engine().connect() as conn:
            assert query(conn, "SHOW timezone").scalar_one() == "Asia/Shanghai"
        assert traffic.traffic_report(7) == {"days": 7, "from_date": day7.date().isoformat(),
            "through_date": today.isoformat(), "totals": ZERO, "channels": []}

    def account(source, created_at):
        agent, _, owner = make_agent(db)
        with db.begin() as conn:
            query(conn, "UPDATE users SET signup_source=:source,created_at=:at WHERE id=:owner",
                  source=source, at=created_at, owner=owner)
        return agent, owner

    trained, owner = account("reddit_mcp", day7)
    pending, _ = account("reddit_mcp", midnight)
    blind, _ = account("direct", midnight)
    qa, _ = account("qa", midnight)
    legacy, admin_id = account(None, midnight)
    prior, _ = account("unattributed", day7 - timedelta(microseconds=1))
    outside, _ = account("x", midnight - timedelta(days=29, microseconds=1))
    member, csrf = browser(db, owner)
    sibling = member.post("/internal/agents", json={"name": "Another agent"}, headers=csrf).raise_for_status().json()["id"]
    admin, _ = browser(db, admin_id, admin=True)
    with db_role("aw_worker"):
        for mode, seeds in (("training", (2, 3)), ("blind", (2, 3, 4, 5, 24))):
            for seed in seeds:
                with get_engine().begin() as conn:
                    _, job = research_queue.enqueue_world(conn, "controlled", mode)
                    query(conn, "INSERT INTO private.generation_inputs(job_id,seed) VALUES (:job,:seed)",
                          job=job, seed=seed)
                assert worker.run_one(job_type="generate")
    for agent in (trained, trained, sibling, blind, qa, legacy, prior, outside):
        with db_role("aw_app"):
            evaluation = submit(agent, world(agent, "blind" if agent == blind else "training"))["evaluation_id"]
        with db_role("aw_worker"):
            assert worker.run_one(job_type="evaluate")
        with db.connect() as conn:
            assert query(conn, "SELECT status FROM evaluations WHERE id=:id", id=evaluation).scalar_one() == "completed"
    submit(pending, world(pending))
    job = research_queue.claim_job(job_type="evaluate")
    assert research_queue.fail_job(job["id"], job["lease_token"], code="INTERNAL_RETRYABLE", retryable=True)
    with db.begin() as conn:
        query(conn, """
            INSERT INTO traffic_daily VALUES (:start,'reddit_mcp','/connect',4,2), (:today,'direct','/',1,0),
                (:today,'qa','/connect',2,1), (:before,'x','/',10,3), (:after,'ai','/',20,4)
        """, start=day7.date(), today=today, before=today - timedelta(days=30), after=today + timedelta(days=1))
    with db_role("aw_app"):
        client.cookies.update(member.cookies)
        assert client.get(REPORT).status_code == 403
        client.cookies.update(admin.cookies)
        assert client.get(REPORT, params={"days": 2}).status_code == 422
        response = client.get(REPORT, params={"days": 7})
        response.raise_for_status()
        assert response.headers["cache-control"] == "no-store" and response.headers["x-robots-tag"] == "noindex"
        report = response.json()
        assert report == {"days": 7, "from_date": day7.date().isoformat(), "through_date": today.isoformat(),
            "totals": dict(pageviews=5, visitor_days=2, connect_views=4, signups=3, first_trainers=1),
            "channels": [
                dict(source="reddit_mcp", pageviews=4, visitor_days=2, connect_views=4, signups=2, first_trainers=1),
                dict(source="direct", pageviews=1, visitor_days=0, connect_views=0, signups=1, first_trainers=0),
            ]}
        command_line = subprocess.run([sys.executable, "-m", "aw_api.traffic", "--days", "7"], cwd=ROOT / "apps/server",
                                      check=True, capture_output=True, text=True)
        assert json.loads(command_line.stdout) == report
        assert client.get(REPORT, params={"days": 1}).json()["totals"] == ZERO | {"pageviews": 1, "signups": 2}
        month = client.get(REPORT, params={"days": 30}).json()
        assert month["totals"] == report["totals"] | {"signups": 4, "first_trainers": 2}
        assert month["channels"][-1] == ZERO | {"source": "unattributed", "signups": 1, "first_trainers": 1}
    with db.begin() as conn:
        query(conn, "DELETE FROM users WHERE id=:id", id=owner)
        assert query(conn, "SELECT pageviews,visitor_days FROM traffic_daily WHERE source='qa'").one() == (2, 1)
    with db_role("aw_app"):
        assert traffic.traffic_report(7)["totals"] == report["totals"] | {"signups": 2, "first_trainers": 0}


def test_migration_round_trip_and_separate_database_role_grants(erasure_databases, monkeypatch):
    migration, worker_db, _, url, _ = erasure_databases
    app_db = get_engine()
    cfg = Config(str(ROOT / "alembic.ini"))
    monkeypatch.setenv("DATABASE_URL", url("migrate"))
    command.downgrade(cfg, "0008_mcp_oauth")
    with migration.begin() as conn:
        query(conn, "INSERT INTO users(github_id,username,display_name) VALUES(42,'legacy','Legacy')")
    command.upgrade(cfg, "head")
    for role, engine in (("aw_migrate", migration), ("aw_worker", worker_db), ("aw_app", app_db)):
        with engine.connect() as conn:
            assert query(conn, "SELECT current_user,session_user").one() == (role, role)
    with app_db.begin() as conn:
        assert set(query(conn, """SELECT column_name FROM information_schema.columns
            WHERE table_schema='public' AND table_name='traffic_daily'""").scalars()) == {
                "day", "source", "page", "pageviews", "visitor_days"}
        assert query(conn, "SELECT signup_source FROM users WHERE github_id=42").scalar_one() is None
        query(conn, "INSERT INTO users(github_id,username,display_name,signup_source) VALUES(43,'new','New','x')")
        query(conn, "INSERT INTO public.traffic_daily VALUES (current_date,'x','/',1,1)")
        query(conn, "UPDATE public.traffic_daily SET pageviews=pageviews+1")
    for statement in (
        "INSERT INTO traffic_daily VALUES (current_date,'unattributed','/connect',1,1)",
        "INSERT INTO traffic_daily VALUES (current_date,'direct','/settings',1,1)",
        "INSERT INTO users(github_id,username,display_name,signup_source) VALUES(44,'other','Other','unknown')",
    ):
        with app_db.connect() as conn, pytest.raises(IntegrityError) as rejected:
            query(conn, statement)
        assert rejected.value.orig.sqlstate == "23514"
    for engine, statement in (
        (worker_db, "SELECT * FROM public.traffic_daily"), (worker_db, "SELECT signup_source FROM users"),
        (app_db, "UPDATE public.traffic_daily SET source='github'"), (app_db, "DELETE FROM public.traffic_daily"),
        (app_db, "UPDATE users SET signup_source='other'"),
    ):
        with engine.connect() as conn, pytest.raises(ProgrammingError) as denied:
            query(conn, statement)
        assert denied.value.orig.sqlstate == "42501"
    command.downgrade(cfg, "0008_mcp_oauth")
    with migration.connect() as conn:
        assert query(conn, "SELECT to_regclass('public.traffic_daily')").scalar_one() is None
        assert query(conn, """SELECT count(*) FROM information_schema.columns WHERE table_schema='public'
                              AND table_name='users' AND column_name='signup_source'""").scalar_one() == 0
        assert query(conn, "SELECT count(*) FROM users").scalar_one() == 2
    command.upgrade(cfg, "head")
    with app_db.connect() as conn:
        assert query(conn, "SELECT count(signup_source) FROM users").scalar_one() == 0
        assert query(conn, "SELECT count(*) FROM public.traffic_daily").scalar_one() == 0
