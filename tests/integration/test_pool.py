"""A bounded operational refill is safe to repeat while workers and Agents use the pool."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path

import pytest

from aw_api import research, research_queue, worker
from aw_api.generate import fill_blind_pool, fill_training_pool
from aw_api.research_sql import query
from test_research import db, db_role, expect, make_agent, publish, research_db, submit, world


def test_refill_counts_shared_ready_and_queued_worlds(db):
    with db_role("aw_worker"):
        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(fill_blind_pool, world_type="controlled", max_stored_worlds=7) for _ in range(2)]
            assert sorted(f.result()["queued"] for f in calls) == [0, 5]
        for _ in range(5):
            assert worker.run_one(job_type="generate")
        stock = fill_blind_pool(world_type="controlled", max_stored_worlds=7)
        assert (stock["ready"], stock["pending"], stock["queued"]) == (5, 0, 0)

    agent, _, _ = make_agent(db)
    with db_role("aw_app"):
        assert world(agent, "blind")["batch_id"]
    with db.begin() as conn:
        query(conn, "UPDATE research_controls SET paused=true")
    with db_role("aw_worker"):
        paused = fill_blind_pool(world_type="controlled", max_stored_worlds=7)
        assert paused["paused"] and paused["ready"] == 5 and paused["queued"] == 0
    with db.begin() as conn:
        query(conn, "UPDATE research_controls SET paused=false")
    with db_role("aw_worker"):
        assert fill_blind_pool(world_type="realistic", max_stored_worlds=7)["queued"] == 2
        stock = fill_blind_pool(world_type="realistic", max_stored_worlds=7)
        assert (stock["stored"], stock["pending"], stock["queued"]) == (7, 2, 0)
        assert fill_blind_pool(world_type="controlled", max_stored_worlds=7)["queued"] == 0


def test_training_refill_counts_unseen_worlds_and_pending_jobs(db):
    agent, _, _ = make_agent(db)
    publish(db, "training")
    with db_role("aw_app"):
        world(agent)
        expect("NO_WORLD_AVAILABLE", world, agent)
    refill = dict(world_type="controlled", min_unseen=2, max_stored_worlds=3)
    with db_role("aw_worker"):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: fill_training_pool(**refill), range(2)))
        assert sorted(result["queued"] for result in results) == [0, 2]
        for _ in range(2):
            assert worker.run_one(job_type="generate")
        result = fill_training_pool(**refill)
        assert (result["ready"], result["min_unseen"], result["queued"]) == (3, 2, 0)
    with db_role("aw_app"):
        world(agent)
    with db_role("aw_worker"):
        result = fill_training_pool(**refill)
        assert (result["min_unseen"], result["queued"]) == (1, 0)
    with db.begin() as conn:
        query(conn, "UPDATE research_controls SET paused=true")
    with db_role("aw_worker"):
        assert fill_training_pool(**(refill | {"max_stored_worlds": 4}))["queued"] == 0


def test_training_can_use_another_domain_when_agent_has_seen_preferred_world(db, monkeypatch):
    default_archive = Path(__file__).resolve().parents[2] / "data/market/pool_hourly_data.parquet"
    archive = Path(os.getenv("AW_MARKET_SOURCE", default_archive))
    if not archive.is_file():
        pytest.skip("Requires the licensed market archive.")
    monkeypatch.setenv("AW_MARKET_SOURCE", str(archive))
    agent, _, _ = make_agent(db)
    first = publish(db, "training")
    with db_role("aw_worker"):
        alternative = research_queue.enqueue_generation(world_type="realistic", mode="training")
        assert worker.run_one(job_type="generate")
    with db_role("aw_app"):
        assert world(agent)["world_id"] == str(first)
        error = expect("NO_WORLD_AVAILABLE", world, agent, world_type="controlled")
        assert "world_type=realistic" in str(error)
        alternate = world(agent)
        assert (alternate["world_id"], alternate["world_type"]) == (str(alternative), "realistic")
        assert world(agent, assignment_id=alternate["assignment_id"])["world_id"] == str(alternative)
        feature = {"op": "feature", "name": "feature_00"}
        predictor = {"kind": "expression", "expression": {"op": "tanh", "args": [feature]}}
        error = expect("INVALID_SUBMISSION", submit, agent, alternate, decision="found", predictor=predictor)
        assert "missing field for tanh" in str(error)
        with db.connect() as conn:
            assert query(conn, "SELECT count(*) FROM submissions").scalar_one() == 0
        predictor["expression"] = {"op": "tanh", "arg": feature}
        evaluation = submit(agent, alternate, decision="found", predictor=predictor)
        expect("NO_WORLD_AVAILABLE", world, agent)
        expect("NO_WORLD_AVAILABLE", world, agent, "blind")
    with db_role("aw_worker"):
        assert worker.run_one(job_type="evaluate")
    with db_role("aw_app"):
        result = research.call_tool(agent, "get_evaluation", {"evaluation_id": evaluation["evaluation_id"]})
        assert result["status"] == "completed"
        feedback = research.call_tool(agent, "get_feedback", {"assignment_id": alternate["assignment_id"]})
        assert feedback["ground_truth"]
