"""Real generated draws, role-separated PostgreSQL, scorer, owner projection and browser."""

import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import ProgrammingError

from aw_api import comparisons, research, storage, worker
from aw_api.db import get_engine
from aw_api.research_sql import query
from test_research import ORIGIN, ROOT, browser, db_role, expect, make_agent, research_db, submit, world


@pytest.fixture(scope="module")
def mcp_service(research_db):
    from aw_api.main import create_app

    with pytest.MonkeyPatch.context() as env, TestClient(create_app(), base_url=ORIGIN) as transport:
        env.delenv("AW_CONTROLLED_REFERENCE_FILE", raising=False)
        yield transport


@pytest.fixture(scope="module")
def study(research_db, tmp_path_factory, mcp_service):
    db = research_db
    agent, initial, owner = make_agent(db)
    _, _, stranger = make_agent(db)
    client, csrf = browser(db, owner)
    with db_role("aw_app"):
        token = client.post(f"/internal/agents/{agent}/credentials", json={}, headers=csrf).raise_for_status().json()["token"]

    def mcp(name, **arguments):
        result = mcp_service.post("/mcp", headers={"Accept": "application/json, text/event-stream",
                                  "Authorization": "Bearer " + token}, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments},
        }).raise_for_status().json()["result"]
        assert result["isError"] is False
        return result["structuredContent"]["data"]
    with db.begin() as conn:
        query(conn, "UPDATE research_controls SET cohort_size=20,requests_per_minute=1000")
    python_path = os.pathsep.join([str(ROOT / "apps/server"), str(ROOT / "packages/alphaworlds-core/src")])
    with db_role("aw_worker"):
        # The same trusted CLI used by the operator, before either version requests a world.
        cmd = [sys.executable, "-m", "aw_api.comparisons", "--world-type", "controlled", "--count", "2"]
        result = subprocess.run(cmd, env={**os.environ, "PYTHONPATH": python_path}, check=True,
                                capture_output=True, text=True, timeout=180)
        assert len({UUID(line) for line in result.stdout.splitlines()}) == 2
    method = tmp_path_factory.mktemp("method") / "config.json"
    versions, batches, world_ids = [], [], []
    for i, name in enumerate(("initial", "updated", "other difficulty", "singleton", "other geometry")):
        version = str(initial)
        if i:
            method.write_text(json.dumps({"research_feature": i}))
            with db_role("aw_app"):
                version = mcp("record_evolution", parent_version_id=versions[-1], change_summary=f"Study method {name}",
                              config_hash=hashlib.sha256(method.read_bytes()).hexdigest(), request_id=str(uuid4()))["agent_version_id"]
        versions.append(version)
        if i >= 2:
            with db_role("aw_worker"):
                comparisons.prepare_draw("controlled", target_ic=.10 if i == 2 else .20, test_bars=256 if i == 4 else 512)
            if i == 4:
                with db_role("aw_app"):
                    expect("NO_WORLD_AVAILABLE", world, agent, "blind", agent_version_id=versions[-2])
        batch_ids, ids = set(), set()
        for j in range(20):
            with db_role("aw_app"):
                item = mcp("get_world", mode="blind", request_id=str(uuid4()))
                assert item["agent_version_id"] == version
                assert not {"blind_reserved", "comparison_draw_id", "family", "target_ic"} & item.keys()
                batch_ids.add(item["batch_id"])
                ids.add(item["world_id"])
                predictor = {"kind": "expression", "expression": {"op": "feature", "name": f"feature_{i:02}"}}
                decision = "insufficient_evidence" if i == 3 and j == 19 else "found"
                ev = mcp("submit_discovery", assignment_id=item["assignment_id"], agent_version_id=version,
                         decision=decision, predictor=predictor, confidence_alpha=.5, evidence={}, request_id=str(uuid4()))
            with db_role("aw_worker"):
                assert worker.run_one(job_type="evaluate")
            with db_role("aw_app"):
                assert research.call_tool(agent, "get_evaluation", {"evaluation_id": ev["evaluation_id"]})["metrics"] is None
                if j == 18:
                    open_batch = research.call_tool(agent, "get_evaluation", {"batch_id": item["batch_id"]})
                    assert open_batch["metrics"] is open_batch["comparison_key"] is None
        assert len(batch_ids) == 1 and len(ids) == 20
        assert all(ids.isdisjoint(previous) for previous in world_ids)
        world_ids.append(ids)
        with db_role("aw_app"):
            batch = mcp("get_evaluation", batch_id=batch_ids.pop())
            assert batch["status"] == "completed"
            batches.append(batch)
    return agent, client, stranger, versions, batches


def test_certified_protocol_and_private_projection(research_db, study):
    db = research_db
    agent, client, stranger, versions, batches = study
    first, second, harder, withheld, shorter = batches
    keys = [b["comparison_key"] for b in (first, second, harder, shorter)]
    assert all(UUID(k).version == 4 for k in keys) and keys[0] == keys[1] and len(set(keys)) == 3
    assert withheld["comparison_key"] is None
    cell = withheld["metrics"]["by_world_type"]["controlled"]["metrics"]["recovery_pearson"]
    assert cell == {"value": None, "n_worlds": None, "ci95": None, "reason": "insufficient_cohort_support"}

    # Recompute the joint distribution and layout from the actual hash-verified private bundles.
    histograms = []
    observed = set()
    with db.connect() as conn:
        for batch in batches:
            histogram = Counter()
            items = query(conn, """SELECT w.id,w.obs_hash,t.bundle_ref FROM batch_members m JOIN worlds w ON w.id=m.world_id
                                   JOIN private.world_truths t ON t.world_id=w.id WHERE m.batch_id=:batch""",
                          batch=batch["batch_id"]).all()
            for wid, digest, ref in items:
                saved = storage.read_world(wid, ref)
                cfg = saved.provenance["config"]
                assert digest not in observed and cfg["world_id"] == str(wid)
                observed.add(digest)
                histogram[(saved.truth["mechanism_id"], saved.truth["target_ic"], saved.observations.height,
                           tuple((p.height, p["asset_id"].n_unique()) for p in saved.paths),
                           saved.provenance["scoring_rule"]["calibration_version"])] += 1
            histograms.append(histogram)
        assert len(observed) == 100 and len(histograms[0]) == 6
        assert histograms[0] == histograms[1] == histograms[3]
        assert histograms[0] != histograms[2] and histograms[0] != histograms[4]
        draw = query(conn, "SELECT comparison_draw_id FROM evaluation_batches WHERE id=:b", b=first["batch_id"]).scalar_one()
        for field in ("evaluator_version", "calibration_version"):
            with pytest.raises(ValueError, match="scoring protocol"):
                comparisons.comparison_key(conn, first["batch_id"], draw, first["metrics"] | {field: "mismatch"}, "controlled")

    url = f"/internal/agents/{agent}/cohorts"
    with db_role("aw_app"):
        data = client.get(url, params={"limit": 1}).raise_for_status().json()
        assert [p["agent_version_id"] for p in data["points"]] == [v for i, v in enumerate(versions) if i != 3]
        assert data["items"] == [shorter] and data["next_cursor"]
        next_page = client.get(url, params={"limit": 1, "cursor": data["next_cursor"]}).json()
        assert next_page["points"] == data["points"] and next_page["items"] == [withheld]
        filtered = client.get(url, params={"agent_version_id": versions[0]}).json()
        assert filtered["points"] == [] and filtered["items"] == [first]
        for i in (0, 1):
            assert data["points"][i]["recovery"] == batches[i]["metrics"]["by_world_type"]["controlled"]["metrics"]["recovery_pearson"]
            assert data["points"][i]["recovery"]["n_worlds"] == 15
        assert all(x not in json.dumps(data) for x in ("mechanism_id", "target_ic", "protocol_id", "strata", "draw_id", "seed"))
        assert browser(db, stranger)[0].get(url).status_code == 404 and browser(db)[0].get(url).status_code == 401
        for sql in ("SELECT design FROM private.comparison_protocols", "SELECT protocol_id FROM comparison_draws",
                    "UPDATE evaluation_batches SET comparison_key=NULL"):
            with get_engine().begin() as conn, pytest.raises(ProgrammingError):
                query(conn, sql)
    with db_role("aw_worker"), get_engine().begin() as conn, pytest.raises(ProgrammingError):
        query(conn, "UPDATE private.comparison_protocols SET design='{}'")


@contextmanager
def server(args, env, log):
    with log.open("w") as stream:
        proc = subprocess.Popen(args, env=env, stdout=stream, stderr=subprocess.STDOUT)
        try:
            yield proc
        finally:
            proc.terminate()
            proc.wait(timeout=15)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_owner_version_chart_in_browser(study, tmp_path):
    web = Path(os.environ.get("AW_COMPARISON_WEB_DIR", ROOT / "apps/web"))
    standalone = web / ".next/standalone/server.js"
    if not standalone.is_file():
        pytest.skip("Build the standalone Next.js site and copy its static files to run the owner browser check")
    agent, client, _, versions, batches = study
    case = tmp_path / "owner.json"
    case.write_text(json.dumps({"agent": str(agent), "owner_cookie": client.cookies.get("__Host-aw_session"),
                                "versions": versions, "batches": batches}))
    case.chmod(0o600)
    api_port, web_port = free_port(), free_port()
    origin, api = f"http://127.0.0.1:{web_port}", f"http://127.0.0.1:{api_port}"
    with db_role("aw_app"), ExitStack() as stack:
        env = {**os.environ, "PUBLIC_BASE_URL": origin, "INTERNAL_API_URL": api,
               "PYTHONPATH": os.pathsep.join([str(ROOT / "apps/server"), str(ROOT / "packages/alphaworlds-core/src")])}
        stack.enter_context(server([sys.executable, "-m", "uvicorn", "aw_api.main:app", "--port", str(api_port)],
                                   env, tmp_path / "api.log"))
        stack.enter_context(server(["node", str(standalone)], {**env, "PORT": str(web_port), "HOSTNAME": "127.0.0.1"},
                                   tmp_path / "web.log"))
        with httpx.Client(trust_env=False) as http:
            for url in (api + "/health/live", origin + "/"):
                deadline = time.monotonic() + 25
                while time.monotonic() < deadline:
                    try:
                        if http.get(url).status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(.1)
                else:
                    pytest.fail("The local browser-test service did not start")
        subprocess.run(["node", str(web / "node_modules/@playwright/test/cli.js"), "test", "--config", "playwright.config.ts",
                        "--grep", "renders certified independent versions", "--output", str(tmp_path / "browser-results")],
                       cwd=web, env={**env, "WEB_BASE_URL": origin, "WEB_COMPARISON_CASE": str(case)}, check=True, timeout=90)


def test_realistic_draws_share_only_supported_injected_recovery(research_db):
    source = os.getenv("AW_MARKET_SOURCE")
    if not source:
        pytest.skip("Set AW_MARKET_SOURCE to the licensed hourly archive")
    db = research_db
    agent, _, _ = make_agent(db)
    reports = []
    for n in (20, 20, 5):
        with db.begin() as c:
            query(c, "UPDATE research_controls SET cohort_size=:n,requests_per_minute=1000", n=n)
        if reports:
            with db_role("aw_app"):
                research.call_tool(agent, "record_evolution", {"change_summary": "Change research window", "request_id": str(uuid4())})
        with db_role("aw_worker"):
            comparisons.prepare_draw("realistic", n_bars=128, test_bars=48)
        for _ in range(n):
            with db_role("aw_app"):
                a = world(agent, "blind", world_type="realistic")
                submit(agent, a, decision="found", predictor={"kind": "expression", "expression": {"op": "feature", "name": "feature_00"}})
            with db_role("aw_worker"):
                assert worker.run_one(job_type="evaluate")
        reports.append(research.call_tool(agent, "get_evaluation", {"batch_id": a["batch_id"]}))
    first, second, insufficient = reports
    assert first["comparison_key"] and first["comparison_key"] == second["comparison_key"]
    for report in (first, second):
        cells = report["metrics"]["by_world_type"]["realistic"]["metrics"]
        assert cells["injected_recovery_pearson"]["n_worlds"] == 15 and "fpr" not in cells
    assert insufficient["comparison_key"] is None
    assert insufficient["metrics"]["by_world_type"]["realistic"]["metrics"]["injected_recovery_pearson"]["value"] is None
