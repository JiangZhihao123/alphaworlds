"""A bounded operational refill is safe to repeat while workers and Agents use the pool."""

from concurrent.futures import ThreadPoolExecutor

from aw_api import worker
from aw_api.generate import fill_blind_pool
from aw_api.research_sql import query
from test_research import db, db_role, make_agent, research_db, world


def test_refill_counts_real_queued_ready_and_consumed_worlds(db):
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
        assert paused["paused"] and paused["ready"] == 0 and paused["queued"] == 0
    with db.begin() as conn:
        query(conn, "UPDATE research_controls SET paused=false")
    with db_role("aw_worker"):
        assert fill_blind_pool(world_type="realistic", max_stored_worlds=7)["queued"] == 2
        stock = fill_blind_pool(world_type="realistic", max_stored_worlds=7)
        assert (stock["stored"], stock["pending"], stock["queued"]) == (7, 2, 0)
        assert fill_blind_pool(world_type="controlled", max_stored_worlds=7)["queued"] == 0
