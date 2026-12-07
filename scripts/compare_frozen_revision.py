"""Offline paired replay of the two archived AlphaWorlds BYO predictors."""
import hashlib
from uuid import NAMESPACE_URL, uuid5

import numpy as np

from alphaworlds_core.worlds import generate_controlled


def main():
    families = ("null", "linear", "nonlinear", "interaction", "conditional", "dynamic")
    wins = 0
    changes = []
    for index in range(60):
        family = families[index % len(families)]
        key = f"alphaworlds:byo-paired-replay:v1:{index}"
        seed = int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big")
        bundle = generate_controlled(world_id=uuid5(NAMESPACE_URL, key), seed=seed,
                                     mode="blind", family=family, target_ic=0 if family == "null" else 0.10)
        squared_errors = np.zeros(2)
        for path in bundle.paths:
            # Both original programs only use the current row, so apply their exact
            # intercepts and slopes to each bar without exposing labels as inputs.
            x = path["feature_13"].to_numpy()
            z = path["feature_27"].to_numpy()
            original = -4.707218407284153e-05 - 0.00028288674598327655 * x
            revised = -3.455899761571538e-05 - 0.0002888576340377203 * x + 0.0002119023672398516 * z
            y = path["target_return"].to_numpy()
            squared_errors += [np.mean((pred - y) ** 2) for pred in (original, revised)]
        changes.append(100 * (squared_errors[1] / squared_errors[0] - 1))
        wins += int(squared_errors[1] < squared_errors[0])
    # Equal weight per world. The unit of replication is the world, not the bar.
    deltas = np.array(changes)
    rng = np.random.default_rng(20261208)
    draws = rng.choice(deltas, (10000, len(deltas)), replace=True).mean(axis=1)
    print(f"worlds={len(deltas)} revised_lower_error={wins} mean_MSE_change_pct={deltas.mean():.6f} "
          f"bootstrap95={np.quantile(draws, [0.025, 0.975])}")


if __name__ == "__main__":
    main()
