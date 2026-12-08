"""Replay the preregistered comparison of six trusted internal research methods."""
import argparse
import csv
import hashlib
import hmac
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "packages/alphaworlds-core/src"))
for var in ("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "OMP_NUM_THREADS",
            "MKL_NUM_THREADS", "POLARS_MAX_THREADS"):
    os.environ[var] = "1"

import numpy as np
from alphaworlds_core.dsl import FEATURE_COLUMNS, FAMILIES
from alphaworlds_core.worlds import generate_controlled

ARMS = tuple(f"{pair}{role}" for pair in (1, 2, 3) for role in "ab")
COUNTS = {family: 40 if family == "null" else 10 for family in FAMILIES}
METHODS = {}


def true_inputs(node):
    if node["op"] == "feature":
        return {FEATURE_COLUMNS.index(node["name"])}
    return set().union(*(true_inputs(child) for child in node.get("args", [])))


def load_methods(hashes):
    for arm in ARMS:
        path = ROOT / arm / "method.py"
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != hashes[arm]:
            raise ValueError(f"method hash mismatch for {arm}")
        namespace = {"__name__": arm}
        exec(compile(data, str(path), "exec"), namespace)
        METHODS[arm] = namespace["fit"]


def causal_mse(predict, path):
    xp = path.select(FEATURE_COLUMNS).to_numpy()
    xp.setflags(write=False)
    preds = np.empty(512)
    if len(xp) != len(preds):
        raise ValueError("expected exactly 512 hidden steps")
    for t in range(1, len(xp) + 1):
        prefix = np.asarray(predict(xp[:t]))
        if prefix.shape != (t,) or prefix.dtype.kind not in "fiu" or not np.isfinite(prefix).all():
            raise ValueError(f"invalid forecast for prefix length {t}")
        preds[t - 1] = prefix[-1]
    np.testing.assert_allclose(preds, prefix, rtol=1e-8, atol=1e-12)
    return np.mean((preds - path["target_return"].to_numpy()) ** 2)


def score_world(spec, salt):
    panel, family, rep = spec
    digest = hmac.digest(salt, f"aw-validation-v3/{panel}/{family}/{rep}".encode(), "sha256")
    seed = int.from_bytes(digest[16:], "big")
    world_id = UUID(bytes=digest[:16], version=4)
    world = generate_controlled(world_id=world_id, seed=seed,
                                mode="blind", family=family,
                                target_ic=0 if family == "null" else (0.05, 0.15)[rep % 2])
    x = world.observations.select(FEATURE_COLUMNS).to_numpy()[:-1]
    y = np.diff(np.log(world.observations["close"].to_numpy()))
    x.setflags(write=False)
    y.setflags(write=False)
    truth = true_inputs(world.truth["expression"])
    if len(world.paths) != 3 or bool(truth) != (family != "null"):
        raise ValueError("generated world violates the trial contract")
    scores = {}
    for arm, fit in METHODS.items():
        try:
            predict, features = fit(x, y)
            if (not isinstance(features, list) or len(features) > 5
                or any(type(i) is bool or not isinstance(i, (int, np.integer))
                       or not 0 <= i < len(FEATURE_COLUMNS) for i in features)
                or features != sorted(set(features))):
                raise ValueError("invalid feature declaration")
            mse = float(np.mean([causal_mse(predict, path) for path in world.paths]))
            if not np.isfinite(mse) or mse <= 0:
                raise ValueError("nonpositive or nonfinite hidden MSE")
            f1 = 2 * len(set(features) & truth) / (len(features) + len(truth)) if truth else None
            scores[arm] = dict(mse=mse, f1=f1, claim=int(bool(features)))
        except Exception as exc:
            raise RuntimeError(f"panel {panel}, arm {arm}, world {world_id}: {exc}") from exc
    return seed, str(world_id), scores


def summarize(panel, worlds):
    rng_seed = 912 + panel
    metric_specs = {
        "null_claim_change": ("claim", ["null"]),
        "positive_f1_change": ("f1", [f for f in FAMILIES if f != "null"]),
        "relative_mse_reduction_pct": ("mse", list(FAMILIES)),
    }
    metrics = {}
    absolute = []
    for name, (key, families) in metric_specs.items():
        rng = np.random.default_rng(rng_seed)
        blocks = []
        sampled = []
        totals = []
        for family in families:
            values = np.array([[worlds[panel, family, r][arm][key] for arm in ARMS]
                               for r in range(COUNTS[family])])
            totals.append(values)
            a, b = values[:, ::2], values[:, 1::2]
            deltas = 100 * (a - b) / a if key == "mse" else b - a
            blocks.append(deltas)
            per_world = deltas.mean(axis=1)
            draws = rng.integers(len(values), size=(10000, len(values)))
            sampled.append(per_world[draws].sum(axis=1))
        values = np.concatenate(totals)
        diffs = np.concatenate(blocks)
        bootstrap = np.sum(sampled, axis=0) / len(diffs)
        ci = np.quantile(bootstrap, [0.025, 0.975]).tolist()
        passed = {"claim": ci[1] < 0, "f1": ci[0] > -0.03, "mse": ci[0] > -0.10}[key]
        metrics[name] = dict(mean=float(diffs.mean()), ci95=ci, passed=passed,
                             pair_deltas=diffs.mean(axis=0).tolist())
        groups = {arm: values[:, i] for i, arm in enumerate(ARMS)}
        groups.update(a=values[:, ::2], b=values[:, 1::2])
        for group, scores in groups.items():
            absolute.append(dict(panel=panel, group=group, metric=key, numerator=float(scores.sum()),
                                 denominator=scores.size, mean=float(scores.mean())))
    return dict(panel=panel, bootstrap_seed=rng_seed, metrics=metrics, absolute=absolute,
                passed=all(m["passed"] for m in metrics.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--salt", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    hashes = json.loads((ROOT / "hashes.json").read_text())
    load_methods(hashes)
    salt = args.salt.read_bytes()
    salt_hash = hashlib.sha256(salt).hexdigest()
    if salt_hash != (ROOT / "salt.sha256").read_text().strip():
        raise ValueError("salt does not match the preregistration")
    specs = [(panel, f, r) for panel in (1, 2) for f in FAMILIES for r in range(COUNTS[f])]
    seeds = set()
    worlds = {}
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers, initializer=load_methods, initargs=(hashes,)) as pool:
        for spec, (seed, world_id, scores) in zip(specs, pool.map(score_world, specs, repeat(salt)), strict=True):
            if seed in seeds:
                raise ValueError("duplicate world seed")
            seeds.add(seed)
            worlds[spec] = scores
            panel, family, _ = spec
            rows.extend(dict(panel=panel, world_id=world_id, family=family, arm=arm, **score)
                        for arm, score in scores.items())
            if len(worlds) % 10 == 0:
                print(f"{len(worlds)}/{len(specs)} worlds", flush=True)
    panels = [summarize(panel, worlds) for panel in (1, 2)]
    with (ROOT / "scores.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    result = dict(hashes=hashes, salt_sha256=salt_hash, unique_worlds=len(seeds), panels=panels,
                  passed=all(panel["passed"] for panel in panels))
    (ROOT / "results.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
