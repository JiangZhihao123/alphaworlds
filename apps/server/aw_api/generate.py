"""Enqueue actual versioned world generation. A trusted worker publishes each result."""

import argparse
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


def main():
    from .research_queue import enqueue_generation

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("training", "blind"), default="training")
    parser.add_argument("--world-type", choices=("controlled", "realistic"), default="controlled")
    parser.add_argument("--count", type=int, default=1)
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count must be positive")
    for _ in range(args.count):
        print(enqueue_generation(world_type=args.world_type, mode=args.mode), flush=True)


if __name__ == "__main__":
    main()
