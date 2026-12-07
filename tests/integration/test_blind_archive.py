"""Upgrade and late completion of historical cohorts on an isolated PostgreSQL database."""

import json
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.exc import ProgrammingError

from alphaworlds_core.scoring import EVALUATOR_VERSION
from aw_api import comparisons, research, worker
from aw_api.db import get_engine
from aw_api.main import create_app
from aw_api.research_sql import jsonb, query
from test_research import ORIGIN, ROOT, browser, db, db_role, make_agent, publish, research_db, submit, world


def test_old_completed_and_late_reports_leave_only_a_private_original(db):
    cfg = Config(str(ROOT / "alembic.ini"))
    command.downgrade(cfg, "0005_scoring_rules")
    agent, version, owner = make_agent(db)
    wid = publish(db, "blind")
    closed, pending = uuid4(), uuid4()
    # A distinctive stored value makes both structured and rendered disclosure observable.
    historical = {"by_world_type": {"controlled": {"n_worlds": 5}}, "snapshot_marker": "old-aggregate-579"}
    with db.begin() as conn:
        for batch in (closed, pending):
            query(conn, """
                INSERT INTO evaluation_batches(id,agent_id,agent_version_id,world_type,evaluator_version,target_count)
                VALUES (:batch,:agent,:version,'controlled',:evaluator,5)
            """, batch=batch, agent=agent, version=version, evaluator=EVALUATOR_VERSION)
            if batch == closed:
                query(conn, """
                    INSERT INTO batch_members(batch_id,agent_id,world_id,slot) VALUES (:batch,:agent,:world,1)
                """, batch=batch, agent=agent, world=wid)
                query(conn, """
                    INSERT INTO assignments(agent_id,agent_version_id,world_id,world_type,mode,evaluator_version,batch_id)
                    VALUES (:agent,:version,:world,'controlled','blind',:evaluator,:batch)
                """, batch=batch, agent=agent, version=version, world=wid, evaluator=EVALUATOR_VERSION)
                query(conn, """
                    UPDATE evaluation_batches SET status='completed',completed_at=now(),metrics=:metrics WHERE id=:batch
                """, batch=batch, metrics=jsonb(historical))
    command.upgrade(cfg, "head")
    with db_role("aw_worker"), get_engine().begin() as conn:
        query(conn, """
            UPDATE evaluation_batches SET status='completed',completed_at=now(),metrics=:metrics WHERE id=:batch
        """, batch=pending, metrics=jsonb(historical))
    with db.connect() as conn:
        archives = query(conn, "SELECT batch_id,original_metrics FROM private.archived_blind_metrics").all()
        assert dict(archives) == {closed: historical, pending: historical}
    for role in ("aw_app", "aw_worker"):
        with db_role(role), get_engine().connect() as conn:
            public = query(conn, "SELECT metrics FROM evaluation_batches WHERE id=:batch", batch=pending).scalar_one()
            assert public == {"unavailable_reason": "historical_disclosure_policy"}
            with pytest.raises(ProgrammingError):
                query(conn, "SELECT original_metrics FROM private.archived_blind_metrics").all()
    client, csrf = browser(db, owner)
    history = client.get(f"/internal/agents/{agent}/history")
    history.raise_for_status()
    assert history.json()["batches"][0]["metrics"] is None and history.json()["metrics"] == []
    credential = client.post(f"/internal/agents/{agent}/credentials", json={}, headers=csrf)
    credential.raise_for_status()
    headers = {"Accept": "application/json, text/event-stream", "Authorization": "Bearer " + credential.json()["token"]}
    with TestClient(create_app(), base_url=ORIGIN) as mcp:
        for name, args in (("get_research_history", {}), ("get_evaluation", {"batch_id": str(pending)})):
            response = mcp.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args},
            })
            response.raise_for_status()
            result = response.json()["result"]
            assert result["isError"] is False
            assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
            data = result["structuredContent"]["data"]
            projection = data["batches"][0] if name == "get_research_history" else data
            assert projection["metrics"] is None
            assert projection["metrics_unavailable_reason"] == "historical_disclosure_policy"
            assert "old-aggregate-579" not in response.text


def test_last_evaluation_of_uncertified_matched_draw_is_archived(db):
    agent, _, _ = make_agent(db)
    with db.begin() as conn:
        query(conn, "UPDATE research_controls SET cohort_size=20")
    with db_role("aw_worker"):
        draw = comparisons.prepare_draw("controlled", n_bars=128, test_bars=48)
    predictor = {"kind": "expression", "expression": {"op": "feature", "name": "feature_00"}}
    for slot in range(20):
        with db_role("aw_app"):
            assignment = world(agent, "blind")
            submit(agent, assignment, decision="found", predictor=predictor)
        if slot == 19:
            # Recover the fully assigned draw before the last score has been committed.
            batch = assignment["batch_id"]
            with db.begin() as conn:
                query(conn, "UPDATE evaluation_batches SET release_certified=false WHERE id=:id", id=batch)
        with db_role("aw_worker"):
            assert worker.run_one(job_type="evaluate")
    with db_role("aw_app"):
        result = research.call_tool(agent, "get_evaluation", {"batch_id": batch})
        assert result["status"] == "completed"
        assert result["metrics"] is result["comparison_key"] is None
        assert result["metrics_unavailable_reason"] == "historical_disclosure_policy"
    with db.connect() as conn:
        original = query(conn, "SELECT original_metrics FROM private.archived_blind_metrics WHERE batch_id=:id",
                         id=batch).scalar_one()
        assert original["n_worlds"] == 20
        assert comparisons.comparison_key(conn, batch, draw, original, "controlled") is not None
