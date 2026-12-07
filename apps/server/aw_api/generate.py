"""Enqueue actual versioned world generation. A trusted worker publishes each result."""

import argparse
import json
import os
from uuid import UUID

import numpy as np

from alphaworlds_core.realistic import generate_realistic
from alphaworlds_core.worlds import generate_controlled


FAMILIES = ("null", "linear", "nonlinear", "interaction", "conditional", "dynamic")
TARGETS = (.01, .03, .05, .10, .20)


def build_world(job: dict):
    world_id = UUID(str(job["world_id"]))
    seed = job["seed"]
    # Selection is replayable and separated from the generator's internal random streams.
    selection = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(731,)))
    family = str(selection.choice(FAMILIES))
    target_ic = 0. if family == "null" else float(selection.choice(TARGETS))
    parameters = dict(world_id=world_id, seed=seed, mode=job["mode"], family=family, target_ic=target_ic)
    if job["world_type"] == "controlled":
        return generate_controlled(**parameters)
    if job["world_type"] == "realistic":
        return generate_realistic(source=os.environ["AW_MARKET_SOURCE"], **parameters)
    raise ValueError("Unknown generation domain")


def fill_blind_pool(*, world_type: str, max_stored_worlds: int) -> dict:
    """Queue at most one ordinary cohort, counting outstanding jobs and an operator inventory ceiling."""
    from alphaworlds_core.scoring import EVALUATOR_VERSION
    from .db import get_engine
    from .research_queue import enqueue_world
    from .research_sql import controls, query

    if world_type not in ("controlled", "realistic") or max_stored_worlds < 1:
        raise ValueError("Choose a supported pool and a positive world ceiling.")
    with get_engine().begin() as conn:
        # Both pool types share the operator's inventory ceiling.
        query(conn, "SELECT pg_advisory_xact_lock(173953983,3)")
        settings = controls(conn)
        counts = query(conn, """
            SELECT count(*) AS stored,
                count(*) FILTER (WHERE w.world_type=:kind AND w.mode='blind' AND w.status='ready'
                    AND w.rule_version=:version AND f.enabled AND NOT w.blind_reserved
                    AND w.comparison_draw_id IS NULL) AS ready,
                count(*) FILTER (WHERE w.world_type=:kind AND w.mode='blind'
                    AND w.status IN ('generating','validating') AND w.comparison_draw_id IS NULL) AS pending
            FROM worlds w LEFT JOIN world_families f ON f.id=w.family_id
        """, kind=world_type, version=EVALUATOR_VERSION).mappings().one()
        target = settings["cohort_size"]
        needed = max(0, min(target - counts["ready"] - counts["pending"], max_stored_worlds - counts["stored"]))
        queued = 0 if settings["paused"] else needed
        for _ in range(queued):
            enqueue_world(conn, world_type, "blind")
        return {**counts, "target": target, "queued": queued, "paused": settings["paused"]}


def main():
    from .research_queue import enqueue_generation

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("training", "blind"))
    parser.add_argument("--world-type", choices=("controlled", "realistic"), default="controlled")
    amount = parser.add_mutually_exclusive_group()
    amount.add_argument("--count", type=int, default=1)
    amount.add_argument("--fill-blind-pool", type=int, metavar="MAX_STORED_WORLDS",
                        help="Top up one ordinary blind cohort within a project-wide world inventory limit.")
    args = parser.parse_args()
    if args.fill_blind_pool is not None:
        if args.mode == "training" or args.fill_blind_pool < 1:
            parser.error("--fill-blind-pool requires blind mode and a positive project inventory limit")
        print(json.dumps(fill_blind_pool(world_type=args.world_type, max_stored_worlds=args.fill_blind_pool)))
        return
    if args.count < 1:
        parser.error("--count must be positive")
    for _ in range(args.count):
        print(enqueue_generation(world_type=args.world_type, mode=args.mode or "training"), flush=True)


if __name__ == "__main__":
    main()
