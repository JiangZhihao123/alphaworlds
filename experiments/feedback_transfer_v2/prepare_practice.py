"""Re-create shared observations and the additional feedback packet in separate folders."""

import argparse
import hashlib
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import numpy as np
import polars as pl

from alphaworlds_core.dsl import FEATURE_COLUMNS
from alphaworlds_core.feedback import training_feedback
from alphaworlds_core.scoring import fit_training_scale, score_submission
from alphaworlds_core.worlds import generate_controlled
from baseline import fit


def prepare(output: Path, pair: int):
    families = ("null", "linear", "nonlinear", "interaction", "conditional", "dynamic") * 2
    for folder in ("practice", "feedback"):
        (output / folder).mkdir(parents=True, exist_ok=True)
    for j, i in enumerate(np.random.default_rng(95480 + pair).permutation(12)):
        family = families[i]
        key = f"aw-feedback-history-v2-practice-{pair}-{j}"
        world = generate_controlled(
            world_id=uuid5(NAMESPACE_URL, key),
            seed=int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big"),
            mode="training", family=family, target_ic=0 if family == "null" else (0.05 if i < 6 else 0.15),
        )
        obs = world.observations
        x = obs.select(FEATURE_COLUMNS).to_numpy()[:-1]
        y = np.diff(np.log(obs["close"].to_numpy()))
        np.savez(output / "practice" / f"{j:02}.npz", x=x, y=y)
        predict, _ = fit(x, y)

        def forecasts(frame):
            scores = predict(frame.select(FEATURE_COLUMNS).to_numpy())
            return frame.select("row_id").with_columns(pl.Series("score", scores))

        result = score_submission(
            paths=world.paths, scores=[forecasts(p) for p in world.paths],
            world_type="controlled", has_target=world.truth["has_signal"],
            decision="insufficient_evidence", confidence_alpha=0.5,
            training_scale=fit_training_scale(forecasts(obs.head(256))),
        )
        feedback = training_feedback(mode="training", truth=world.truth, result=result)
        (output / "feedback" / f"{j:02}.json").write_text(json.dumps(feedback, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("pair", type=int, choices=(1, 2, 3))
    args = parser.parse_args()
    prepare(args.output, args.pair)
