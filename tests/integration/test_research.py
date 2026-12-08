"""Real PostgreSQL, storage, controlled worlds, scoring and browser sessions for AC-06/07/08."""

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, ProgrammingError

from alphaworlds_core.feedback import training_feedback
from alphaworlds_core.predictor import predict_expression
from alphaworlds_core.realistic import generate_realistic
from alphaworlds_core.scoring import EVALUATOR_VERSION, score_submission
from alphaworlds_core.worlds import generate_controlled
from aw_api import comparisons, identity, research, research_queue as queue, scientific_rule, storage, worker
from aw_api.db import get_engine
from aw_api.errors import ServiceError
from aw_api.research_models import canonical_json
from aw_api.research_sql import query

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "https://research.alphaworlds.test"


@pytest.fixture(scope="module")
def research_db(tmp_path_factory):
    """Only a newly-created database gets migrated or truncated. No deployment URL fallback."""
    url = os.getenv("AW_RESEARCH_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set AW_RESEARCH_TEST_DATABASE_URL to a PostgreSQL test connection with CREATEDB.")
    database = f"aw_research_test_{uuid4().hex}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        query(conn, f"CREATE DATABASE {database}")
    pg_url = make_url(url).set(database=database)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", pg_url.render_as_string(hide_password=False))
        patch.setenv("AW_STORAGE", "filesystem")
        patch.setenv("AW_ENV", "test")
        patch.setenv("PUBLIC_BASE_URL", ORIGIN)
        patch.setenv("AW_DOWNLOAD_SECRET", secrets.token_urlsafe(40))
        for kind in ("OBSERVATION", "PRIVATE", "PREDICTOR"):
            patch.setenv(f"AW_{kind}_DIR", str(tmp_path_factory.mktemp(kind.lower())))
        get_engine.cache_clear()
        try:
            config = Config(str(ROOT / "alembic.ini"))
            command.upgrade(config, "head")
            yield get_engine()
        finally:
            get_engine().dispose()
            get_engine.cache_clear()
            with admin.connect() as conn:
                query(conn, f"DROP DATABASE {database} WITH (FORCE)")
            admin.dispose()


@pytest.fixture
def db(research_db):
    with research_db.begin() as conn:
        query(conn, "TRUNCATE users,worlds,world_families,jobs,identity_rate_limits CASCADE")
        query(conn, """
            UPDATE research_controls SET paused=false,agent_concurrency=2,worker_concurrency=2,
                requests_per_minute=1000,cohort_size=5
        """)
    return research_db


def make_agent(db, *, public=False, owner=None):
    agent, version, user = uuid4(), uuid4(), owner or uuid4()
    with db.begin() as conn:
        if owner is None:
            query(conn, """
                INSERT INTO users(id,github_id,username,display_name) VALUES (:user,:github,'tester','Test researcher')
            """, user=user, github=secrets.randbelow(2**62) + 1)
        query(conn, """
            INSERT INTO agents(id,owner_id,name,slug,visibility,auto_publish,current_version_id)
            VALUES (:agent,:user,'Study',:slug,:visibility,:activity,:version)
        """, agent=agent, user=user, slug=str(agent), visibility="public" if public else "private",
              activity=public, version=version)
        query(conn, """
            INSERT INTO agent_versions(id,agent_id,change_summary) VALUES (:version,:agent,'Initial version')
        """, version=version, agent=agent)
    return agent, version, user


def publish(db, mode, family="null", *, market_source=None, world_id=None):
    world_id = world_id or uuid4()
    inputs = dict(world_id=world_id, seed=481, mode=mode, family=family,
                  target_ic=0.0 if family == "null" else 0.1, n_bars=48, n_assets=1, test_bars=24, n_paths=3)
    if market_source is None:
        bundle = generate_controlled(**inputs)
    else:
        bundle = generate_realistic(source=market_source, **inputs)
    manifest, ref = storage.store_world(world_id, bundle)
    # Unknown generator metadata, including nested metadata, cannot enter an application projection.
    manifest["private_ref"] = "secret-index"
    manifest["evaluation_rules"]["private_ref"] = "secret-index"
    with db.begin() as conn:
        queue.publish_world(conn, world_id=world_id, mode=mode, world_type=manifest["world_type"],
                            family_code=bundle.truth["mechanism_id"], generator_version=bundle.truth["generator_version"],
                            manifest=manifest, bundle_ref=ref, rule_version=EVALUATOR_VERSION)
    return world_id


def world(agent, mode="training", **fields):
    return research.call_tool(agent, "get_world", {"mode": mode, "request_id": str(uuid4()), **fields})


def submit(agent, item, **changes):
    payload = {"assignment_id": item["assignment_id"], "agent_version_id": item["agent_version_id"],
               "decision": "not_found", "confidence_alpha": 0.2, "evidence": {}, "request_id": str(uuid4())}
    return research.call_tool(agent, "submit_discovery", payload | changes)


def expect(code, operation, *args, **kwargs):
    with pytest.raises(ServiceError) as caught:
        operation(*args, **kwargs)
    assert caught.value.code == code
    return caught.value


def scored_input(job):
    item = queue.get_job_input(job["id"], job["lease_token"])
    saved = storage.read_world(item["world_id"], item["bundle_ref"])
    scores = None
    runtime = "causal-expression/1" if item["predictor_hash"] else "no-predictor/1"
    assert queue.bind_runtime(job["id"], job["lease_token"], runtime=runtime)
    if item["predictor_hash"]:
        predictor = storage.load_predictor(item["predictor_hash"])
        assert predictor["kind"] == "expression"
        scores = [predict_expression(predictor["expression"], storage.predictor_inputs(p)) for p in saved.paths]
    raw = score_submission(paths=saved.paths, scores=scores, world_type=item["world_type"],
                           has_target=saved.truth["has_signal"], decision=item["decision"],
                           confidence_alpha=item["confidence_alpha"])
    raw["execution"] = {"runtime": runtime, "predictor_sha256": item["predictor_hash"], "split_sha256": item["bundle_ref"]}
    safe = training_feedback(mode="training", truth=saved.truth, result=raw) if item["mode"] == "training" else None
    return {"private_result": raw, "training_feedback": safe, "store_report": True}


def finish(job):
    result = scored_input(job)
    assert queue.finish_evaluation(job["id"], job["lease_token"], **result)
    return result["private_result"]


@pytest.fixture
def erasure_databases(monkeypatch, tmp_path):
    names = {
        "creator": "AW_RESEARCH_TEST_DATABASE_URL", "migrate": "AW_TEST_DATABASE_URL",
        "app": "AW_TEST_APP_DATABASE_URL", "worker": "AW_TEST_WORKER_DATABASE_URL",
    }
    if not all(os.getenv(setting) for setting in names.values()):
        pytest.skip("Account erasure needs disposable PostgreSQL creator, maintenance, app and worker logins.")
    urls = {role: make_url(os.environ[setting]) for role, setting in names.items()}
    suffix = uuid4().hex
    source, restored = f"aw_erase_test_{suffix}", f"aw_restore_test_{suffix}"
    creator = create_engine(urls["creator"], isolation_level="AUTOCOMMIT")
    source_creator = create_engine(urls["creator"].set(database=source))

    def url(role, database=source):
        return urls[role].set(database=database).render_as_string(hide_password=False)

    with creator.connect() as c:
        query(c, f"CREATE DATABASE {source}")
    try:
        with source_creator.begin() as c:
            query(c, "GRANT CREATE ON SCHEMA public TO aw_migrate")
            query(c, f"GRANT CREATE ON DATABASE {source} TO aw_migrate")
        source_creator.dispose()
        monkeypatch.setenv("AW_ENV", "test")
        monkeypatch.setenv("AW_STORAGE", "filesystem")
        monkeypatch.setenv("PUBLIC_BASE_URL", ORIGIN)
        monkeypatch.setenv("AW_DOWNLOAD_SECRET", secrets.token_urlsafe(40))
        for kind in ("OBSERVATION", "PREDICTOR", "PRIVATE"):
            monkeypatch.setenv(f"AW_{kind}_DIR", str(tmp_path / "live" / kind.lower()))
        monkeypatch.setenv("DATABASE_URL", url("migrate"))
        command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
        monkeypatch.setenv("DATABASE_URL", url("app"))
        migration, work = [create_engine(url(role)) for role in ("migrate", "worker")]
        get_engine.cache_clear()
        monkeypatch.setattr(queue, "get_engine", lambda: work)
        monkeypatch.setattr(scientific_rule, "get_engine", lambda: work)

        def snapshot():
            for engine in (migration, work, get_engine()):
                engine.dispose()
            with creator.connect() as c:
                query(c, f"CREATE DATABASE {restored} TEMPLATE {source}")

        try:
            yield migration, work, snapshot, url, restored
        finally:
            for engine in (migration, work, get_engine()):
                engine.dispose()
            get_engine.cache_clear()
    finally:
        source_creator.dispose()
        with creator.connect() as c:
            query(c, f"DROP DATABASE IF EXISTS {restored} WITH (FORCE)")
            query(c, f"DROP DATABASE {source} WITH (FORCE)")
        creator.dispose()


def test_account_erasure_fences_worker_and_replays_older_checkpoint(erasure_databases, monkeypatch, tmp_path):
    migration, work, snapshot, url, restored = erasure_databases
    alice, _, owner = make_agent(migration, public=True)
    bob, _, stranger = make_agent(migration, public=True)
    a, headers = browser(migration, owner)
    b, other_headers = browser(migration, stranger)
    session = a.cookies["__Host-aw_session"]
    credential = a.post(f"/internal/agents/{alice}/credentials", headers=headers).raise_for_status().json()["token"]
    post = {"title": "Generated discussion", "body": "Generated content"}
    thread = a.post("/internal/posts", headers=headers, json=post).raise_for_status().json()["id"]
    other = b.post("/internal/posts", headers=other_headers, json=post).raise_for_status().json()["id"]
    for client, h, p in ((a, headers, other), (b, other_headers, thread), (b, other_headers, other)):
        client.post(f"/internal/posts/{p}/comments", headers=h, json={"body": "Generated reply"}).raise_for_status()
    for _ in range(2):
        world_id = uuid4()
        bundle = generate_controlled(world_id=world_id, seed=37, mode="training", family="null",
                                     target_ic=0, n_bars=48, n_assets=1, test_bars=24, n_paths=3)
        bundle.provenance["scoring_rule"] = scientific_rule.freeze_rule(bundle)
        manifest, ref = storage.store_world(world_id, bundle)
        with work.begin() as c:
            queue.publish_world(c, world_id=world_id, world_type="controlled", mode="training", family_code="null",
                                generator_version=bundle.truth["generator_version"], manifest=manifest,
                                bundle_ref=ref, rule_version=EVALUATOR_VERSION)

    def predictor(name):
        return {"kind": "expression", "expression": {"op": "feature", "name": name}}

    shared = predictor("feature_00")
    unique = predictor("feature_01")
    first = submit(alice, world(alice), decision="found", predictor=shared)
    remaining = submit(bob, world(bob), decision="found", predictor=shared)
    assert worker.run_one(job_type="evaluate") and worker.run_one(job_type="evaluate")
    first_id, other_id = (UUID(item["evaluation_id"]) for item in (first, remaining))
    reports = tmp_path / "live/private/reports"
    assert list((reports / str(first_id)).iterdir()) and list((reports / str(other_id)).iterdir())
    snapshot()

    late = submit(alice, world(alice), decision="found", predictor=unique)
    late_id = UUID(late["evaluation_id"])
    storage.store_report(late_id, {"previous_attempt": True})
    job = queue.claim_job(lease_seconds=4, job_type="evaluate")
    assert job["target_id"] == late_id
    item = queue.get_job_input(job["id"], job["lease_token"])
    wrote, release = Event(), Event()
    original_store = storage.store_report

    def blocked_store(evaluation, result):
        key = original_store(evaluation, result)
        wrote.set()
        assert release.wait(10)
        return key

    monkeypatch.setattr(storage, "store_report", blocked_store)
    journal = tmp_path / "journal"
    journal.mkdir(mode=0o700)
    bad_path = tmp_path / "file-instead-of-artifact-directory"
    bad_path.touch()

    def erase(request_id, *, role="migrate", database=None, restore=False, **overrides):
        arguments = [sys.executable, "-m", "aw_api.erase_account", str(request_id), "--journal", str(journal)]
        if restore:
            arguments.append("--restore")
        database_url = url(role, database) if database else url(role)
        return subprocess.run(arguments, cwd=ROOT, capture_output=True, text=True, timeout=15,
                              env={**os.environ, "DATABASE_URL": database_url,
                                   "PYTHONPATH": "apps/server:packages/alphaworlds-core/src", **overrides})

    with ThreadPoolExecutor(max_workers=3) as pool:
        finishing = pool.submit(worker._evaluate, job, item, Event())
        try:
            assert wrote.wait(5)
            requested = a.post("/internal/settings/deletion", headers=headers).raise_for_status().json()
            request_id = requested["id"]
            assert requested["status"] == "pending"
            a.cookies.set("__Host-aw_session", session, domain="research.alphaworlds.test", path="/")
            assert a.get("/internal/me").json()["user"] is None
            expect("UNAUTHORIZED", identity.authenticate_agent, credential)
            expect("NOT_FOUND", research.call_tool, alice, "get_research_history", {})
            assert b.get(f"/internal/posts/{thread}").status_code == 404
            assert b.get(f"/internal/posts/{other}").status_code == 200
            shutil.copytree(tmp_path / "live", tmp_path / "restored")

            failed = pool.submit(erase, request_id, AW_PREDICTOR_DIR=str(bad_path))
            deadline = time.monotonic() + 8
            entry = journal / f"{request_id}.json"
            while not entry.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert entry.is_file() and not failed.done()
            assert len(list((reports / str(late_id)).glob("*.json"))) == 2
            while time.monotonic() < deadline:
                with migration.connect() as c:
                    if query(c, "SELECT clock_timestamp() >= :expires", expires=job["lease_until"]).scalar_one():
                        break
                time.sleep(0.02)
            else:
                pytest.fail("The worker lease did not expire while finalization was paused.")
        finally:
            release.set()
        assert finishing.result(timeout=5) is False
        failure = failed.result(timeout=10)
        assert failure.returncode == 1 and "NotADirectoryError" in failure.stderr
        with migration.connect() as c:
            assert query(c, "SELECT status FROM deletion_requests").scalar_one() == "pending"
            assert not query(c, "SELECT 1 FROM private.evaluation_results WHERE evaluation_id=:id", id=late_id).scalar()
        for role in ("app", "worker"):
            assert "aw_migrate" in erase(request_id, role=role).stderr
        assert "does not exist" in erase(uuid4()).stderr
        completions = list(pool.map(erase, (request_id, request_id)))
        assert all(completion.returncode == 0 for completion in completions), completions
        assert {completion.stdout.strip().split()[-1] for completion in completions} == {"completed", "already_completed"}

    def assert_erased(engine, root):
        with engine.connect() as c:
            for table, key in (("users", "id"), ("agents", "owner_id"), ("web_sessions", "user_id"),
                               ("comments", "author_id"), ("research_account_controls", "owner_id")):
                assert not query(c, f"SELECT 1 FROM {table} WHERE {key}=:owner", owner=owner).scalar()
            assert not query(c, "SELECT 1 FROM jobs WHERE target_id IN (:first,:late)", first=first_id, late=late_id).scalar()
            assert not query(c, "SELECT 1 FROM audit_events WHERE subject_id IN (:user,:agent)", user=owner, agent=alice).scalar()
            assert query(c, "SELECT action FROM audit_events WHERE subject_id=:agent", agent=bob).scalar_one() == "activity_published"
            assert not query(c, "SELECT 1 FROM identity_rate_limits WHERE actor=:owner", owner=str(owner)).scalar()
            receipt = query(c, "SELECT user_id,status,completed_at FROM deletion_requests").one()
            assert receipt.user_id is None and receipt.status == "completed" and receipt.completed_at is not None
            assert query(c, "SELECT author_id FROM comments WHERE post_id=:post", post=other).scalar_one() == stranger
            assert query(c, "SELECT count(*) FROM worlds").scalar_one() == 2
            assert query(c, "SELECT evaluation_id FROM private.evaluation_results").scalar_one() == other_id
        for removed in (first_id, late_id):
            assert not (root / f"private/reports/{removed}").exists()
        for source, exists in ((unique, False), (shared, True)):
            checksum = storage.digest(canonical_json(source))
            assert (root / f"predictor/sha256/{checksum}.json").exists() == exists
        assert (root / f"private/reports/{other_id}").is_dir()
        assert len(list((root / "observation").rglob("*.parquet"))) == 2

    assert_erased(migration, tmp_path / "live")
    assert not queue.heartbeat(job["id"], job["lease_token"])
    assert not queue.finish_evaluation(job["id"], job["lease_token"], private_result={}, training_feedback=None,
                                       store_report=True)
    replay = erase(request_id, database=restored, restore=True,
                   AW_PRIVATE_DIR=str(tmp_path / "restored/private"),
                   AW_PREDICTOR_DIR=str(tmp_path / "restored/predictor"))
    assert replay.returncode == 0 and replay.stdout.strip().endswith(" completed"), replay.stderr
    restored_engine = create_engine(url("migrate", restored))
    try:
        assert_erased(restored_engine, tmp_path / "restored")
    finally:
        restored_engine.dispose()


def expire(db, job):
    with db.begin() as conn:
        query(conn, "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=:id", id=job["id"])


def browser(db, user=None, admin=False):
    app = FastAPI()
    app.include_router(identity.router)
    app.include_router(research.router)
    app.include_router(storage.router)
    client = TestClient(app, base_url=ORIGIN)
    if user is None:
        return client, {}
    token = secrets.token_urlsafe(32)
    with db.begin() as conn:
        if admin:
            query(conn, "UPDATE users SET role='admin' WHERE id=:id", id=user)
        query(conn, """
            INSERT INTO web_sessions(user_id,token_digest,expires_at) VALUES (:user,:hash,now()+interval '1 hour')
        """, user=user, hash=hashlib.sha256(token.encode("ascii")).digest())
    client.cookies.set("__Host-aw_session", token, domain="research.alphaworlds.test", path="/")
    me = client.get("/internal/me").json()
    assert me["user"]["id"] == str(user)
    return client, {"Origin": ORIGIN, "X-CSRF-Token": me["csrf_token"]}


def test_concurrent_replays_worker_restart_training_and_owner_report(db):
    agent, version, owner = make_agent(db, public=True)
    other, _, stranger = make_agent(db)
    wid = publish(db, "training", family="linear")
    key = str(uuid4())
    with ThreadPoolExecutor(max_workers=8) as pool:
        assigned = list(pool.map(lambda _: world(agent, request_id=key), range(12)))
    item = assigned[0]
    assert {a["assignment_id"] for a in assigned} == {item["assignment_id"]}
    expect("CONFLICT", world, agent, mode="blind", request_id=key)
    assert str(wid) == item["world_id"]
    assert "secret-index" not in json.dumps(item)
    assert research.call_tool(agent, "get_world_schema", {"assignment_id": item["assignment_id"]})["schema_version"] == "1.0"
    expect("NOT_FOUND", world, other, assignment_id=item["assignment_id"])
    expect("NOT_READY", research.call_tool, agent, "get_feedback", {"assignment_id": item["assignment_id"]})

    predictor = {"expression": {"op": "feature", "name": "feature_00"}, "kind": "expression"}
    args = {"decision": "found", "confidence_alpha": 0.82, "predictor": predictor, "request_id": str(uuid4())}
    with ThreadPoolExecutor(max_workers=8) as pool:
        submissions = list(pool.map(lambda _: submit(agent, item, **args), range(16)))
    assert all(s == submissions[0] for s in submissions)
    expect("CONFLICT", submit, agent, item, **(args | {"confidence_alpha": 0.81}))
    expect("NOT_FOUND", submit, other, item)
    ev = submissions[0]["evaluation_id"]
    expect("NOT_FOUND", research.call_tool, other, "get_evaluation", {"evaluation_id": ev})

    # The first worker exits entirely without finishing; a fresh process/pool can recover its record.
    code = ("import json; from aw_api.research_queue import claim_job; "
            "print(json.dumps(claim_job(job_type='evaluate'),default=str))")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "apps/server"),
                                                         str(ROOT / "packages/alphaworlds-core/src")])}
    process = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, check=True,
                             capture_output=True, text=True, timeout=30)
    dead = json.loads(process.stdout)
    assert queue.bind_runtime(dead["id"], dead["lease_token"], runtime="causal-expression/1")
    assert queue.heartbeat(dead["id"], dead["lease_token"])
    assert queue.claim_job() is None
    expire(db, dead)
    assert not queue.heartbeat(dead["id"], dead["lease_token"])
    job = queue.claim_job()
    assert str(job["id"]) == dead["id"] and str(job["lease_token"]) != dead["lease_token"] and job["attempts"] == 2
    assert queue.get_job_input(dead["id"], dead["lease_token"]) is None
    assert not queue.finish_evaluation(dead["id"], dead["lease_token"], private_result={}, training_feedback=None)
    assert not queue.fail_job(dead["id"], dead["lease_token"], code="INTERNAL_RETRYABLE", retryable=True)
    assert not queue.bind_runtime(dead["id"], dead["lease_token"], runtime="changed")
    with pytest.raises(RuntimeError, match="frozen"):
        queue.bind_runtime(job["id"], job["lease_token"], runtime="causal-expression/2")
    inputs = queue.get_job_input(job["id"], job["lease_token"])
    assert inputs["predictor_hash"] == hashlib.sha256(canonical_json(predictor)).hexdigest()
    assert storage.load_predictor(inputs["predictor_hash"]) == predictor
    raw = finish(job)
    assert not queue.finish_evaluation(job["id"], job["lease_token"], private_result={}, training_feedback=None)
    feedback = research.call_tool(agent, "get_feedback", {"assignment_id": item["assignment_id"]})
    assert feedback["ground_truth"]["family"] == "linear"
    assert feedback["evaluation"]["metrics"] == raw["metrics"]
    assert [p["return_ic"] for p in feedback["validation_check"]["held_out_paths"]] == [
        p["metrics"]["return_ic"] for p in raw["paths"]
    ]
    assert submit(agent, item, **args) == submissions[0]
    expect("CONFLICT", submit, agent, item)
    with db.connect() as conn:
        assert [query(conn, f"SELECT count(*) FROM {table}").scalar_one() for table in
                ("assignments", "submissions", "evaluations", "jobs", "training_reports", "posts")] == [1]*6
    client, _ = browser(db, owner)
    report_path = f"/internal/agents/{agent}/history/{item['assignment_id']}"
    detail = client.get(report_path)
    assert detail.status_code == 200 and detail.json()["feedback"] == feedback
    assert detail.headers["cache-control"] == "no-store"
    assert browser(db, stranger)[0].get(report_path).status_code == 404
    assert browser(db)[0].get(report_path).status_code == 401
    downloaded = client.get(item["download_url"])
    assert downloaded.status_code == 200 and hashlib.sha256(downloaded.content).hexdigest() == item["manifest"]["sha256"]
    with db.begin() as conn:
        query(conn, "UPDATE worlds SET status='retired' WHERE id=:id", id=wid)
    assert world(agent, assignment_id=item["assignment_id"])["world_id"] == str(wid)
    expect("NO_WORLD_AVAILABLE", world, agent)


def test_blind_cohort_seals_once_and_evolution_gets_disjoint_worlds(db, tmp_path):
    agent, v1, owner = make_agent(db, public=True)
    other, _, _ = make_agent(db)
    initial = {publish(db, "blind") for _ in range(4)}
    expect("NO_WORLD_AVAILABLE", world, agent, "blind")
    initial.add(publish(db, "blind", "linear"))
    items = [world(agent, "blind")]
    extra = publish(db, "blind")
    with db.begin() as c:
        query(c, "UPDATE research_controls SET cohort_size=6")
    items += [world(agent, "blind") for _ in range(4)]
    batch = items[0]["batch_id"]
    assert {i["batch_id"] for i in items} == {batch}
    assert {UUID(i["world_id"]) for i in items} == initial
    expect("NOT_READY", world, agent, "blind")
    expect("NOT_FOUND", research.call_tool, other, "get_evaluation", {"batch_id": batch})
    client, _ = browser(db, owner)
    for n, item in enumerate(items):
        ev = submit(agent, item)["evaluation_id"]
        job = queue.claim_job()
        # A feedback projection on blind is rejected, even for a current token.
        worker_input = queue.get_job_input(job["id"], job["lease_token"])
        core = {k: worker_input[k] for k in ("world_type", "evaluator_version", "decision", "confidence_alpha")}
        with pytest.raises(ValueError, match="exclusively"):
            queue.finish_evaluation(job["id"], job["lease_token"], private_result=core, training_feedback={})
        finish(job)
        individual = research.call_tool(agent, "get_evaluation", {"evaluation_id": ev})
        assert individual["status"] == "completed" and individual["metrics"] is None
        expect("TRUTH_UNAVAILABLE", research.call_tool, agent, "get_feedback", {"assignment_id": item["assignment_id"]})
        group = research.call_tool(agent, "get_evaluation", {"batch_id": batch})
        assert group["completed_count"] == n+1 and group["target_count"] == len(initial)
        if n < 4:
            assert group["metrics"] is None
        report = client.get(f"/internal/agents/{agent}/history/{item['assignment_id']}").json()
        assert report["metrics"] is None and report["feedback"] is None
    assert group["metrics"]["n_worlds"] == 5 and group["status"] == "completed"
    conditioned = group["metrics"]["by_world_type"]["controlled"]["metrics"]
    for key in ("fpr", "tpr", "miss_rate", "precision", "brier_score", "recovery_pearson", "recovery_spearman"):
        assert conditioned[key]["value"] is None and conditioned[key]["n_worlds"] is None
        assert conditioned[key]["ci95"] is None and conditioned[key]["reason"]
    snapshot = group["metrics"]
    assert all(k not in json.dumps(snapshot) for k in ("has_target", "private_ref", "row_id", "paths", "oracle"))
    with db.connect() as c:
        assert query(c, "SELECT count(*) FROM posts").scalar_one() == 1
        assert query(c, "SELECT count(*) FROM training_reports").scalar_one() == 0
        assert query(c, "SELECT count(*) FROM private.evaluation_results").scalar_one() == 5
    # The local research change is self-reported. A version event and a new cohort cannot reuse v1 worlds.
    skill = tmp_path / "research-method.json"
    skill.write_text('{"rolling_window":16}')
    previous_config = hashlib.sha256(skill.read_bytes()).hexdigest()
    skill.write_text('{"rolling_window":32,"validate":"walk-forward"}')
    new_config = hashlib.sha256(skill.read_bytes()).hexdigest()
    assert new_config != previous_config
    request = {"parent_version_id": str(v1), "change_summary": "Added a held-out walk-forward check",
               "config_hash": new_config, "request_id": str(uuid4())}
    with ThreadPoolExecutor(max_workers=5) as pool:
        versions = list(pool.map(lambda _: research.call_tool(agent, "record_evolution", request), range(5)))
    assert all(v == versions[0] for v in versions)
    v2 = versions[0]["agent_version_id"]
    expect("CONFLICT", research.call_tool, agent, "record_evolution", request | {"config_hash": "different"})
    expect("NOT_FOUND", research.call_tool, other, "record_evolution", request)
    expect("NO_WORLD_AVAILABLE", world, agent, "blind", agent_version_id=v2)
    fresh = {extra} | {publish(db, "blind") for _ in range(5)}
    new = [world(agent, "blind") for _ in range(6)]
    assert {UUID(i["world_id"]) for i in new} == fresh
    assert all(i["agent_version_id"] == v2 and i["batch_id"] != batch for i in new)
    for item in new[:-2]:
        submit(agent, item)
        finish(queue.claim_job())
    for item in new[-2:]:
        submit(agent, item)
    with ThreadPoolExecutor(max_workers=2) as workers:
        assert len(list(workers.map(finish, [queue.claim_job(), queue.claim_job()]))) == 2
    with db.connect() as conn:
        assert query(conn, "SELECT count(*) FROM posts WHERE kind='activity'").scalar_one() == 3
    evolved_batch = research.call_tool(agent, "get_evaluation", {"batch_id": new[0]["batch_id"]})
    assert evolved_batch["status"] == "completed" and evolved_batch["completed_count"] == 6
    assert research.call_tool(agent, "get_evaluation", {"batch_id": batch})["metrics"] == snapshot
    hist = research.call_tool(agent, "get_research_history", {"agent_version_id": str(v1), "limit": 2})
    assert len(hist["assignments"]) == 2 and hist["next_cursor"]
    assert hist["batches"][0]["comparison_key"] is None
    more = research.call_tool(agent, "get_research_history", {"agent_version_id": str(v1), "limit": 2,
                                                                "cursor": hist["next_cursor"]})
    assert {i["assignment_id"] for i in hist["assignments"]}.isdisjoint(i["assignment_id"] for i in more["assignments"])
    assert next(v for v in hist["versions"] if v["id"] == v2)["parent_id"] == str(v1)
    expect("VALIDATION_ERROR", research.call_tool, other, "get_research_history", {"cursor": hist["next_cursor"]})


def test_worker_claims_only_its_installed_evaluator(db, monkeypatch):
    agent, _, _ = make_agent(db)
    publish(db, "training")
    item = world(agent)
    submission = submit(agent, item)
    with monkeypatch.context() as other_release:
        other_release.setattr(queue, "EVALUATOR_VERSION", "other-installed-evaluator")
        assert queue.claim_job(job_type="evaluate") is None
    with db.connect() as conn:
        row = query(conn, "SELECT attempts,status FROM jobs WHERE target_id=:evaluation",
                    evaluation=submission["evaluation_id"]).one()
        assert tuple(row) == (0, "queued")
    job = queue.claim_job(job_type="evaluate")
    assert str(job["target_id"]) == submission["evaluation_id"]
    finish(job)
    assert research.call_tool(agent, "get_feedback", {"assignment_id": item["assignment_id"]})["mode"] == "training"


def test_blind_reservations_per_account_survive_agent_deletion_and_end_at_erasure(db):
    first, _, owner = make_agent(db)
    sibling, sibling_version, _ = make_agent(db, owner=owner)
    other, _, other_owner = make_agent(db)
    stock = {publish(db, "blind") for _ in range(5)}
    with db_role("aw_app"), ThreadPoolExecutor(max_workers=2) as pool:
        items = list(pool.map(lambda agent: world(agent, "blind"), (first, other)))
        assert items[0]["batch_id"] != items[1]["batch_id"]
        expect("NO_WORLD_AVAILABLE", world, sibling, "blind")
        with pytest.raises(IntegrityError) as duplicate, get_engine().begin() as c:
            batch = query(c, """INSERT INTO evaluation_batches(agent_id,agent_version_id,world_type,evaluator_version,target_count)
                                VALUES (:agent,:version,'controlled',:rule,5) RETURNING id""",
                          agent=sibling, version=sibling_version, rule=research.EVALUATOR_VERSION).scalar_one()
            query(c, """INSERT INTO batch_members(batch_id,agent_id,world_id,slot)
                        VALUES (:batch,:agent,:world,1)""", batch=batch, agent=sibling, world=next(iter(stock)))
        assert duplicate.value.orig.diag.constraint_name == "blind_world_reservations_pkey"
        new_version = research.call_tool(first, "record_evolution", {
            "request_id": str(uuid4()), "change_summary": "Change method",
        })
        expect("NO_WORLD_AVAILABLE", world, first, "blind", agent_version_id=new_version["agent_version_id"])
        for item, agent in zip(items, (first, other), strict=True):
            recovered = world(agent, "blind", assignment_id=item["assignment_id"])
            assert recovered["batch_id"] == item["batch_id"]
        with get_engine().begin() as c, pytest.raises(ProgrammingError):
            query(c, "DELETE FROM blind_world_reservations")
        with get_engine().begin() as c, pytest.raises(ProgrammingError):
            query(c, "UPDATE worlds SET blind_reserved=false")
    with db_role("aw_worker"), get_engine().begin() as c, pytest.raises(ProgrammingError):
        query(c, "UPDATE worlds SET blind_reserved=false")
    with db.begin() as c:
        for item in items:
            assert set(query(c, "SELECT world_id FROM batch_members WHERE batch_id=:batch",
                             batch=item["batch_id"]).scalars()) == stock
        query(c, "DELETE FROM agents WHERE id=:agent", agent=first)
        assert set(query(c, "SELECT world_id FROM blind_world_reservations WHERE owner_id=:owner",
                         owner=owner).scalars()) == stock
    with db_role("aw_app"):
        expect("NO_WORLD_AVAILABLE", world, sibling, "blind")
    with db.begin() as c:
        query(c, "DELETE FROM users WHERE id=:owner", owner=owner)
        assert query(c, "SELECT DISTINCT owner_id FROM blind_world_reservations").scalars().all() == [other_owner]
    fresh, _, _ = make_agent(db)
    assert world(fresh, "blind")["world_id"] in {str(w) for w in stock}
    shared = publish(db, "training")
    assert world(fresh)["world_id"] == world(other)["world_id"] == str(shared)


def test_two_agents_racing_for_same_account_stock(db):
    first, _, owner = make_agent(db)
    second, _, _ = make_agent(db, owner=owner)
    stock = {publish(db, "blind") for _ in range(5)}

    def claim(agent):
        try:
            return world(agent, "blind")["batch_id"]
        except ServiceError as exc:
            assert exc.code == "NO_WORLD_AVAILABLE"
            return None

    with db_role("aw_app"), ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, (first, second)))
    assert claims.count(None) == 1
    with db.begin() as c:
        assert set(query(c, "SELECT world_id FROM blind_world_reservations").scalars()) == stock
        assert query(c, "SELECT count(*) FROM evaluation_batches").scalar_one() == 1


def test_same_registered_draw_can_be_used_by_two_owners(db):
    first, _, owner = make_agent(db)
    other, _, _ = make_agent(db)
    sibling, _, _ = make_agent(db, owner=owner)
    with db_role("aw_worker"):
        draw = comparisons.prepare_draw("controlled", n_bars=128, test_bars=48)
    with db_role("aw_app"), ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(lambda agent: world(agent, "blind"), (first, other))
        expect("NO_WORLD_AVAILABLE", world, sibling, "blind")
        expect("NOT_FOUND", research.call_tool, first, "get_evaluation", {"batch_id": b["batch_id"]})
    with db.connect() as c:
        for batch in (a["batch_id"], b["batch_id"]):
            assert query(c, "SELECT comparison_draw_id FROM evaluation_batches WHERE id=:b", b=batch).scalar_one() == draw
            assert query(c, """SELECT count(*) FROM batch_members m JOIN worlds w ON w.id=m.world_id
                                WHERE m.batch_id=:b AND w.comparison_draw_id=:draw""", b=batch, draw=draw).scalar_one() == 5
    for agent, current in ((first, a), (other, b)):
        for slot in range(5):
            with db_role("aw_app"):
                item = current if slot == 0 else world(agent, "blind")
                assert item["batch_id"] == current["batch_id"]
                submit(agent, item)
            with db_role("aw_worker"):
                assert worker.run_one(job_type="evaluate")
        with db_role("aw_app"):
            report = research.call_tool(agent, "get_evaluation", {"batch_id": current["batch_id"]})
            assert report["status"] == "completed" and report["metrics"]["n_worlds"] == 5
            assert report["comparison_key"] is None


def test_existing_worlds_and_open_batches_across_upgrade(db, monkeypatch):
    agent, version, _ = make_agent(db)
    cfg = Config(str(ROOT / "alembic.ini"))
    command.downgrade(cfg, "0005_scoring_rules")
    old = "alpha-evaluator-v0.1.0"
    members = [publish(db, "blind") for _ in range(5)]
    unused = publish(db, "blind")
    with db.begin() as c:
        query(c, "UPDATE worlds SET rule_version=:old WHERE id=ANY(CAST(:ids AS uuid[]))", old=old, ids=members)
        batch = query(c, """INSERT INTO evaluation_batches(agent_id,agent_version_id,world_type,evaluator_version,target_count)
                            VALUES (:agent,:version,'controlled',:old,5) RETURNING id""",
                      agent=agent, version=version, old=old).scalar_one()
        query(c, """INSERT INTO batch_members(batch_id,agent_id,world_id,slot)
                    SELECT :batch,:agent,id,slot FROM unnest(CAST(:ids AS uuid[])) WITH ORDINALITY AS m(id,slot)""",
              agent=agent, batch=batch, ids=members)
        assignment = query(c, """INSERT INTO assignments(agent_id,agent_version_id,world_id,mode,world_type,evaluator_version,batch_id)
                                 VALUES (:agent,:version,:world,'blind','controlled',:old,:batch) RETURNING id""",
                           agent=agent, version=version, world=members[0], old=old, batch=batch).scalar_one()
    command.upgrade(cfg, "head")
    with db.connect() as c:
        assert query(c, "SELECT blind_reserved FROM worlds WHERE id=:unused", unused=unused).scalar_one()
        assert not query(c, "SELECT release_certified FROM evaluation_batches WHERE id=:batch", batch=batch).scalar_one()
    monkeypatch.delenv("AW_DRAIN_EVALUATOR_VERSIONS", raising=False)
    original = world(agent, "blind", assignment_id=str(assignment))
    predictor = {"kind": "expression", "expression": {"op": "feature", "name": "feature_12"}}
    checksum = hashlib.sha256(canonical_json(predictor)).hexdigest()
    command_args = dict(predictor=predictor, decision="found", request_id="historical-submission")
    error = expect("CONFLICT", submit, agent, original, **command_args)
    assert not error.retryable and "fresh world" in error.message
    assert not (Path(os.environ["AW_PREDICTOR_DIR"]) / "sha256" / f"{checksum}.json").exists()
    with db.connect() as c:
        assert query(c, "SELECT count(*) FROM jobs").scalar_one() == 0
    for _ in range(4):
        publish(db, "blind")
    expect("NO_WORLD_AVAILABLE", world, agent, "blind")
    publish(db, "blind")
    current = world(agent, "blind")
    assert current["batch_id"] != str(batch) and current["evaluator_version"] == EVALUATOR_VERSION
    monkeypatch.setenv("AW_DRAIN_EVALUATOR_VERSIONS", old)
    continued = world(agent, "blind")
    assert continued["batch_id"] == str(batch) and continued["world_id"] == str(members[1])
    assert continued["evaluator_version"] == original["evaluator_version"] == old
    accepted = submit(agent, original, **command_args)
    monkeypatch.delenv("AW_DRAIN_EVALUATOR_VERSIONS")
    assert submit(agent, original, **command_args) == accepted
    assert queue.claim_job(job_type="evaluate") is None


def test_finite_infrastructure_retries_invalid_revision_and_admin_controls(db):
    agent, _, owner = make_agent(db)
    _, _, admin_id = make_agent(db)
    operator, csrf = browser(db, admin_id, admin=True)
    member, user_csrf = browser(db, owner)
    assert operator.get("/internal/admin/status").json()["budget"]["agent_concurrency"] == 2
    assert member.get("/internal/admin/jobs").status_code == 403
    body = {"world_type": "controlled", "mode": "training"}
    assert operator.post("/internal/admin/generate", json=body).status_code == 403
    assert operator.post("/internal/admin/generate", json=body, headers=csrf | {"Origin": "https://other.test"}).status_code == 403
    assert member.patch("/internal/admin/budget", json={"paused": True}, headers=user_csrf).status_code == 403
    publish(db, "training")
    item = world(agent)
    r1 = submit(agent, item)
    # A healthy runner at capacity may defer the same evaluation longer than its failure budget.
    for _ in range(5):
        pending = queue.claim_job()
        assert pending["attempts"] == 1
        assert queue.defer_busy_runner(pending["id"], pending["lease_token"])
        assert not queue.defer_busy_runner(pending["id"], pending["lease_token"])
        with db.begin() as conn:
            query(conn, "UPDATE jobs SET next_run_at=clock_timestamp() WHERE id=:id", id=pending["id"])
    for attempt in range(1, 5):
        job = queue.claim_job()
        assert job["attempts"] == attempt and str(job["target_id"]) == r1["evaluation_id"]
        assert queue.fail_job(job["id"], job["lease_token"], code="INTERNAL_RETRYABLE", retryable=True)
        assert queue.claim_job() is None
        status = research.call_tool(agent, "get_evaluation", {"evaluation_id": r1["evaluation_id"]})
        assert status["status"] == ("retry_wait" if attempt < 4 else "failed")
        assert status["metrics"] is None and status["error"]["code"] == "INTERNAL_RETRYABLE"
        expect("NOT_READY", research.call_tool, agent, "get_feedback", {"assignment_id": item["assignment_id"]})
        expect("CONFLICT", submit, agent, item)
        if attempt < 4:
            with db.begin() as c:
                wait = query(c, "SELECT next_run_at-updated_at FROM jobs WHERE id=:id", id=job["id"]).scalar_one()
                assert wait.total_seconds() == pytest.approx(5 * 2**(attempt-1), abs=.01)
                query(c, "UPDATE jobs SET next_run_at=clock_timestamp() WHERE id=:id", id=job["id"])
    retry = f"/internal/admin/jobs/{job['id']}/retry"
    assert operator.patch("/internal/admin/budget", json={"paused": True}, headers=csrf).json()["paused"]
    assert operator.post(retry, json={}, headers=csrf).status_code == 429
    assert world(agent, assignment_id=item["assignment_id"])["world_id"] == item["world_id"]
    assert operator.patch("/internal/admin/budget", json={"paused": False}, headers=csrf).status_code == 200
    assert operator.post(retry, json={}, headers=csrf).json()["status"] == "queued"
    assert operator.post(retry, json={}, headers=csrf).status_code == 409
    resumed = queue.claim_job()
    assert resumed["id"] == job["id"] and resumed["attempts"] == 1
    assert queue.fail_job(resumed["id"], resumed["lease_token"], code="INVALID_SUBMISSION", retryable=False)
    assert operator.post(retry, json={}, headers=csrf).status_code == 409
    assert research.call_tool(agent, "get_evaluation", {"evaluation_id": r1["evaluation_id"]})["status"] == "invalid"

    account_path = f"/internal/admin/accounts/{owner}/budget"
    assert operator.patch(account_path, json={"paused": True}, headers=csrf).status_code == 200
    expect("RATE_LIMITED", submit, agent, item)
    operator.patch(account_path, json={"paused": False}, headers=csrf).raise_for_status()
    r2 = submit(agent, item)
    assert r2["submission_id"] != r1["submission_id"]
    operator.patch(account_path, json={"paused": True}, headers=csrf).raise_for_status()
    assert queue.claim_job() is None
    operator.patch(account_path, json={"paused": False}, headers=csrf).raise_for_status()
    finish(queue.claim_job())
    expect("CONFLICT", submit, agent, item)
    with db.connect() as c:
        assert list(query(c, "SELECT revision FROM submissions ORDER BY revision").scalars()) == [1, 2]
        assert query(c, "SELECT count(*) FROM private.evaluation_results").scalar_one() == 1
        assert query(c, "SELECT count(*) FROM posts").scalar_one() == 0
        assert query(c, "SELECT count(*) FROM audit_events WHERE action='research.retry'").scalar_one() == 1


def test_skip_locked_capacity_seed_recovery_and_fenced_world_publication(db):
    _, _, admin_id = make_agent(db)
    site, auth = browser(db, admin_id, admin=True)
    ids = site.post("/internal/admin/generate", json={"world_type": "controlled", "mode": "training", "count": 3},
                    headers=auth).json()["job_ids"]
    assert len(ids) == 3 and len(set(ids)) == 3
    with db.begin() as c:
        first = query(c, """
            SELECT id FROM jobs ORDER BY next_run_at,created_at,id LIMIT 1 FOR UPDATE
        """).scalar_one()
        job = queue.claim_job(job_type="generate")
        assert job and job["id"] != first
    with ThreadPoolExecutor(max_workers=4) as p:
        claimed = [j for j in p.map(lambda _: queue.claim_job(), range(4)) if j]
    assert len(claimed) == 1 and claimed[0]["id"] != job["id"]
    assert queue.claim_job() is None
    item = queue.get_job_input(job["id"], job["lease_token"])
    assert item["type"] == "generate"
    expire(db, job)
    # Lock the other still-queued job to choose the recovered job explicitly.
    with db.begin() as c:
        query(c, "SELECT id FROM jobs WHERE status='queued' FOR UPDATE").all()
        replacement = queue.claim_job()
    assert replacement["id"] == job["id"] and replacement["attempts"] == 2
    recovered = queue.get_job_input(replacement["id"], replacement["lease_token"])
    assert recovered == item
    bundle = generate_controlled(world_id=item["world_id"], seed=item["seed"], mode="training", family="null",
                                 target_ic=0.0, n_bars=48, test_bars=24)
    manifest, ref = storage.store_world(item["world_id"], bundle)
    args = dict(family_code=bundle.truth["mechanism_id"], generator_version=bundle.truth["generator_version"],
                manifest=manifest, bundle_ref=ref, rule_version=EVALUATOR_VERSION)
    assert not queue.finish_generation(job["id"], job["lease_token"], **args)
    assert queue.finish_generation(replacement["id"], replacement["lease_token"], **args)
    assert not queue.finish_generation(replacement["id"], replacement["lease_token"], **args)
    assert site.get(f"/internal/worlds/{item['world_id']}").json()["status"] == "ready"
    other = claimed[0]
    assert queue.fail_job(other["id"], other["lease_token"], code="GENERATION_REJECTED", retryable=False)
    assert site.get(f"/internal/worlds/{other['target_id']}").status_code == 404
    assert site.get("/internal/admin/jobs?status=failed").json()["items"][0]["id"] == str(other["id"])
    assert site.get("/internal/admin/status").json()["queue"]["failed"] == 1
    retry = site.post(f"/internal/admin/jobs/{other['id']}/retry", json={}, headers=auth)
    assert retry.json()["status"] == "queued"


def test_agent_eligibility_rate_bounds_credentials_and_frozen_python_content(db):
    agent, version, owner = make_agent(db)
    other, wrong_version, stranger = make_agent(db)
    _, _, admin_id = make_agent(db)
    site, auth = browser(db, admin_id, admin=True)
    site.patch("/internal/admin/budget", json={"agent_concurrency": 1}, headers=auth).raise_for_status()
    first, second = publish(db, "training"), publish(db, "training")
    with db.begin() as c:
        query(c, "UPDATE worlds SET status='retired' WHERE id=:id", id=first)
    item = world(agent)
    assert item["world_id"] == str(second)
    expect("NO_WORLD_AVAILABLE", world, agent)
    expect("NOT_FOUND", world, agent, agent_version_id=str(wrong_version))
    expect("CONFLICT", submit, agent, item, agent_version_id=str(wrong_version))
    source = "# π\ndef predict(history):\n    return history\n"
    predictor = {"kind": "python", "source": source}
    expect("VALIDATION_ERROR", submit, agent, item, decision="found")
    expect("VALIDATION_ERROR", submit, agent, item, confidence_alpha=True)
    expect("VALIDATION_ERROR", submit, agent, item, evidence={"x": "z" * (16*1024)})
    expect("VALIDATION_ERROR", submit, agent, item, predictor={"kind": "python", "source": "π" * 131073})
    r = submit(agent, item, decision="found", predictor=predictor)
    with db.begin() as c:
        checksum = query(c, "SELECT predictor_hash FROM submissions WHERE id=:id", id=r["submission_id"]).scalar_one()
    assert storage.load_predictor(checksum) == predictor
    assert checksum == hashlib.sha256(canonical_json(predictor)).hexdigest()
    publish(db, "training")
    fresh = world(agent)
    expect("RATE_LIMITED", submit, agent, fresh)
    # A quarantined account cannot start a queued evaluation.
    with db.begin() as c:
        query(c, "UPDATE users SET status='banned' WHERE id=:id", id=owner)
    assert queue.claim_job() is None
    expect("NOT_FOUND", research.call_tool, agent, "get_research_history", {})
    assert site.get("/internal/worlds").json()["items"]
    assert site.get("/internal/agents/" + str(other) + "/history").status_code == 404

    site.patch("/internal/admin/budget", json={"requests_per_minute": 1}, headers=auth).raise_for_status()
    research.call_tool(other, "get_research_history", {})
    err = expect("RATE_LIMITED", research.call_tool, other, "get_research_history", {})
    assert 1 <= err.retry_after_seconds <= 60
    assert browser(db, stranger)[0].get(f"/internal/agents/{other}/history").status_code == 200


@contextmanager
def db_role(role):
    """Use deployment login URLs when supplied, or exercise equivalent PostgreSQL SET ROLE privileges."""
    original = make_url(os.environ["DATABASE_URL"])
    deployed = os.getenv({"aw_app": "AW_TEST_APP_DATABASE_URL", "aw_worker": "AW_TEST_WORKER_DATABASE_URL"}[role])
    if deployed:
        url = make_url(deployed).set(database=original.database)
    else:
        url = original.update_query_dict({"options": f"-crole={role}"})
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
        get_engine.cache_clear()
        try:
            with get_engine().connect() as c:
                assert query(c, "SELECT current_user").scalar_one() == role
            yield
        finally:
            get_engine().dispose()
            get_engine.cache_clear()


def test_deployment_roles_private_boundaries_and_atomic_failure(db, monkeypatch, tmp_path):
    with db.connect() as c:
        roles = query(c, "SELECT rolname FROM pg_roles WHERE rolname IN ('aw_app','aw_worker')").scalars().all()
    if len(roles) != 2:
        pytest.skip("Provision aw_app and aw_worker on the disposable PostgreSQL test cluster for the grants test.")
    agent, _, _ = make_agent(db, public=True)
    _, _, admin_id = make_agent(db)
    operator, csrf = browser(db, admin_id, admin=True)
    with db_role("aw_worker"):
        publish(get_engine(), "training", "linear")
        with get_engine().connect() as c, pytest.raises(ProgrammingError):
            query(c, "SELECT token_digest FROM web_sessions")
    with db_role("aw_app"):
        site = operator.get("/internal/admin/status")
        assert site.status_code == 200 and "queue" in site.json()
        operator.patch("/internal/admin/budget", json={"cohort_size": 7}, headers=csrf).raise_for_status()
        item = world(agent)
        predictor = {"kind": "expression", "expression": {"op": "feature", "name": "feature_01"}}
        args = {"predictor": predictor, "request_id": "recover-from-failed-storage", "decision": "found"}
        inaccessible = tmp_path / "file-instead-of-directory"
        inaccessible.write_bytes(b"")
        with monkeypatch.context() as patch:
            patch.setenv("AW_PREDICTOR_DIR", str(inaccessible))
            expect("INTERNAL_RETRYABLE", submit, agent, item, **args)
        with db.connect() as c:
            assert query(c, "SELECT count(*) FROM submissions").scalar_one() == 0
            assert query(c, "SELECT count(*) FROM jobs").scalar_one() == 0
        ev = submit(agent, item, **args)["evaluation_id"]
        for forbidden in ("private.world_truths", "private.generation_inputs", "private.evaluation_results",
                          "private.evaluation_runtime"):
            with get_engine().connect() as c, pytest.raises(ProgrammingError):
                query(c, f"SELECT * FROM {forbidden}")
        for forbidden in ("SELECT code FROM world_families", "SELECT lease_token FROM jobs",
                          "UPDATE training_reports SET feedback='{}' WHERE false"):
            with get_engine().connect() as c, pytest.raises(ProgrammingError):
                query(c, forbidden)
    with db_role("aw_worker"):
        job = queue.claim_job()
        assert queue.heartbeat(job["id"], job["lease_token"])
        finish(job)
    with db_role("aw_app"):
        result = research.call_tool(agent, "get_evaluation", {"evaluation_id": ev})
        assert result["status"] == "completed" and result["metrics"]["n_paths"] == 3
        assert research.call_tool(agent, "get_feedback", {"assignment_id": item["assignment_id"]})["mode"] == "training"
        response = operator.post("/internal/admin/generate", json={"world_type": "realistic", "mode": "blind"}, headers=csrf)
        assert response.status_code == 202
    with db_role("aw_worker"):
        pending = queue.claim_job()
        assert queue.get_job_input(pending["id"], pending["lease_token"])["world_type"] == "realistic"
        assert queue.fail_job(pending["id"], pending["lease_token"], code="GENERATION_REJECTED", retryable=False)
    with db_role("aw_app"):
        operator.post(f"/internal/admin/jobs/{pending['id']}/retry", json={}, headers=csrf).raise_for_status()


def test_lease_expiring_while_completion_waits_for_consent_rolls_back(db):
    agent, _, _ = make_agent(db, public=True)
    publish(db, "training")
    item = world(agent)
    ev = submit(agent, item)["evaluation_id"]
    job = queue.claim_job()
    result = scored_input(job)
    with ThreadPoolExecutor(max_workers=1) as worker:
        with db.begin() as blocker:
            query(blocker, "SELECT id FROM agents WHERE id=:agent FOR UPDATE", agent=agent)
            assert queue.heartbeat(job["id"], job["lease_token"], lease_seconds=2)
            finishing = worker.submit(queue.finish_evaluation, job["id"], job["lease_token"], **result)
            deadline = time.monotonic() + 5
            while not query(blocker, """
                SELECT EXISTS (SELECT 1 FROM pg_locks l WHERE NOT l.granted
                    AND pg_backend_pid()=ANY(pg_blocking_pids(l.pid)))
            """).scalar_one():
                assert time.monotonic() < deadline, "The worker never reached the consent row lock"
                time.sleep(.01)
            query(blocker, """
                SELECT pg_sleep(greatest(0,extract(epoch FROM lease_until-clock_timestamp()))::float + .05)
                FROM jobs WHERE id=:job
            """, job=job["id"])
        assert finishing.result(timeout=5) is False
    with db.connect() as c:
        assert query(c, "SELECT count(*) FROM private.evaluation_results").scalar_one() == 0
        assert query(c, "SELECT count(*) FROM training_reports").scalar_one() == 0
        assert query(c, "SELECT count(*) FROM posts").scalar_one() == 0
        assert query(c, "SELECT count(*) FROM audit_events WHERE id=:ev", ev=ev).scalar_one() == 0
    expect("NOT_READY", research.call_tool, agent, "get_feedback", {"assignment_id": item["assignment_id"]})
    replacement = queue.claim_job()
    assert replacement["id"] == job["id"] and replacement["lease_token"] != job["lease_token"]
    finish(replacement)
    assert research.call_tool(agent, "get_feedback", {"assignment_id": item["assignment_id"]})["mode"] == "training"


def test_realistic_sealed_projection_over_mcp_and_owner_history(db):
    from aw_api.main import create_app

    configured = os.getenv("AW_MARKET_SOURCE")
    market_source = Path(configured) if configured else ROOT / "data" / "pool_hourly_data.parquet"
    if not configured and not market_source.is_file():
        pytest.skip("Set AW_MARKET_SOURCE to the licensed hourly archive for the Realistic cohort test.")

    # Every published declaration-by-label cell has at least five worlds.
    agent, _, owner = make_agent(db)
    found = set()
    for family, count, declared_found in (("linear", 12, 7), ("null", 10, 5)):
        for i in range(count):
            wid = uuid5(NAMESPACE_URL, f"urn:alphaworlds:test:realistic-wire:{family}:{i}")
            publish(db, "blind", family, market_source=market_source, world_id=wid)
            if i < declared_found:
                found.add(str(wid))
    count = 22
    with db.begin() as conn:
        query(conn, "UPDATE research_controls SET cohort_size=:count", count=count)
    predictor = {"kind": "expression", "expression": {"op": "feature", "name": "feature_00"}}
    for _ in range(count):
        item = world(agent, "blind", world_type="realistic")
        decision = "found" if item["world_id"] in found else "not_found"
        submit(agent, item, decision=decision, confidence_alpha=0.5, predictor=predictor)
        finish(queue.claim_job())
    batch_id = item["batch_id"]
    with db.connect() as conn:
        frozen = query(conn, "SELECT metrics FROM evaluation_batches WHERE id=:batch", batch=batch_id).scalar_one()
    assert frozen["evaluator_version"] == EVALUATOR_VERSION
    published = frozen["by_world_type"]["realistic"]["metrics"]
    for key, expected, n in (("injected_claim_rate", 7/12, 12), ("uninjected_claim_rate", 0.5, 10)):
        assert set(published[key]) == {"value", "n_worlds", "ci95", "reason"}
        assert published[key]["value"] == pytest.approx(expected, abs=.001)
        assert published[key]["n_worlds"] == n and published[key]["reason"] is None
    mean = published["injected_recovery_pearson"]
    assert isinstance(mean["value"], (int, float)) and mean["n_worlds"] == 12
    assert mean["ci95"] is None and mean["reason"] is None

    client, csrf = browser(db, owner)
    owner_page = client.get(f"/internal/agents/{agent}/history")
    owner_page.raise_for_status()
    assert owner_page.json()["batches"][0]["metrics"] == frozen
    credential = client.post(f"/internal/agents/{agent}/credentials", json={}, headers=csrf)
    credential.raise_for_status()
    headers = {"Accept": "application/json, text/event-stream", "Authorization": "Bearer " + credential.json()["token"]}
    with TestClient(create_app(), base_url=ORIGIN) as mcp:
        response = mcp.post("/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "get_evaluation", "arguments": {"batch_id": batch_id}},
        })
        response.raise_for_status()
        result = response.json()["result"]
    assert result["isError"] is False
    assert result["structuredContent"]["data"]["metrics"] == frozen
    assert json.loads(result["content"][0]["text"])["data"]["metrics"] == frozen

    # A separate Agent needs a fresh pool with the same planned mix and a rare observable submission group.
    # Marginal label counts remain large while the joint disclosure criterion fails.
    other, _, _ = make_agent(db)
    for family, n in (("linear", 12), ("null", 10)):
        for i in range(n):
            wid = uuid5(NAMESPACE_URL, f"urn:alphaworlds:test:realistic-wire:independent:{family}:{i}")
            publish(db, "blind", family, market_source=market_source, world_id=wid)
    for i in range(count):
        item = world(other, "blind", world_type="realistic")
        submit(other, item, decision="not_found", confidence_alpha=0.5, predictor=None if i == 0 else predictor)
        finish(queue.claim_job())
    withheld = research.call_tool(other, "get_evaluation", {"batch_id": item["batch_id"]})
    conditioned = withheld["metrics"]["by_world_type"]["realistic"]["metrics"]
    hidden = {"value": None, "n_worlds": None, "ci95": None, "reason": "insufficient_cohort_support"}
    for key in ("injected_claim_rate", "uninjected_claim_rate", "injected_recovery_pearson", "injected_recovery_spearman"):
        assert conditioned[key] == hidden
