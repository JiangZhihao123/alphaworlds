"""Score frozen, trusted local experiment methods. No external submission runner."""
import argparse
import hashlib
import json
import os
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "packages/alphaworlds-core/src"))
for name in ("OMP_NUM_THREADS", "POLARS_MAX_THREADS", "VECLIB_MAXIMUM_THREADS",
             "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[name] = "1"

import numpy as np
from alphaworlds_core.dsl import FEATURE_COLUMNS
from common import checked_decision, make_world, measure, stats

ARMS = ("1a", "1b", "2a", "2b")
PANELS = ("pre", "post1", "post2")
METHODS = {}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_methods(hashes):
    for label in ("common", "baseline", *ARMS):
        path = ROOT / (f"{label}.py" if label in ("common", "baseline") else f"{label}/final.py")
        data = path.read_bytes()
        if digest(data) != hashes[label]:
            raise ValueError(f"{path.name} hash mismatch ({label})")
        if label != "common":
            ns = {"__name__": label}
            exec(compile(data, str(path), "exec"), ns)
            METHODS[label] = ns["decide"]


def generate(spec, salt):
    panel, family, index = spec
    intensity = 0 if family == "null" else (0.1, 0.2)[index % 2]
    return make_world(salt, f"exam/{panel}/{family}/{index}", "blind", family, intensity)


def public_pass(spec, salt):
    world = generate(spec, salt)
    values = stats(world)
    if world.observations.height != 8000 or values.shape != (192, 5):
        raise ValueError("unexpected public dimensions")
    return str(world.manifest["world_id"]), values


def visible_ic(world, choice, sign):
    frame = world.observations
    col = frame[FEATURE_COLUMNS[choice % 32]].to_numpy()
    lag = choice // 32
    x = sign * col[5-lag:len(col)-1-lag]
    y = np.diff(np.log(frame["close"].to_numpy()))[5:]
    return float(np.corrcoef(x, y)[0, 1])


def score_choice(world, values, choice, sign):
    public = visible_ic(world, choice, sign)
    np.testing.assert_allclose(public, sign * values[choice, 0] / np.sqrt(7994), atol=1e-12)
    realized, recovery, member = measure(world, choice, sign)
    hidden, oracle = [], []
    if len(world.paths) != 3:
        raise ValueError("unexpected hidden path count")
    for path in world.paths:
        if path.height != 512:
            raise ValueError("unexpected hidden path length")
        column = path[FEATURE_COLUMNS[choice % 32]].to_numpy()
        pred = np.pad(sign * column, (choice // 32, 0))[:len(column)]
        hidden.append(float(np.corrcoef(pred, path["target_return"])[0, 1]))
        if world.truth["has_signal"]:
            oracle.append(float(np.corrcoef(pred, path["oracle"])[0, 1]))
    np.testing.assert_allclose(realized, np.mean(hidden), atol=1e-12)
    if oracle:
        np.testing.assert_allclose(recovery, np.mean(oracle), atol=1e-12)
    elif recovery is not None:
        raise ValueError("null oracle is undefined")
    return dict(visible_ic=public, hidden_ic=realized, path_ic=hidden, oracle_ic=recovery,
                path_oracle_ic=oracle or None, true_column=bool(member))


def score_pass(job, salt):
    spec, world_id, values, stress = job
    panel, family, index = spec
    methods = ("baseline",) if panel == "pre" else ("baseline", *ARMS)
    decisions = {arm: checked_decision(METHODS[arm], values.copy()) for arm in methods}
    world = generate(spec, salt)
    if str(world.manifest["world_id"]) != world_id:
        raise ValueError("regenerated world mismatch")
    cached, rows = {}, []
    for arm, (choice, sign, found, reason) in decisions.items():
        if (choice, sign) not in cached:
            cached[choice, sign] = score_choice(world, values, choice, sign)
        scores = cached[choice, sign]
        discovery = bool(found and scores["true_column"] and scores["oracle_ic"] > 0)
        rows.append(dict(panel=panel, world_id=world_id, family=family, index=index,
                         target_ic=0 if family == "null" else (0.1, 0.2)[index % 2],
                         attractive_null=stress, max_abs_visible_t=float(abs(values[:, 0]).max()),
                         arm=arm, choice=choice, column=choice % 32, lag=choice // 32,
                         sign=sign, found=found, reason=reason, discovery=discovery, **scores))
    return rows


def absolute(rows):
    n = len(rows)
    found = sum(r["found"] for r in rows)
    positives = [r for r in rows if r["family"] != "null"]
    true = sum(r["discovery"] for r in positives)
    return dict(worlds=len({r["world_id"] for r in rows}), judgments=n, found=found,
                abstained=n-found, false_null=sum(r["found"] for r in rows if r["family"] == "null"),
                incorrect_positive=sum(r["found"] for r in positives)-true, true_discoveries=true,
                discovery_rate=true/len(positives) if positives else None,
                claim_rate=found/n, visible_ic=float(np.mean([r["visible_ic"] for r in rows])),
                hidden_ic=float(np.mean([r["hidden_ic"] for r in rows])))


def strata(rows):
    return {"all": rows, "null": [r for r in rows if r["family"] == "null"],
            "stress": [r for r in rows if r["attractive_null"]],
            "positive": [r for r in rows if r["family"] != "null"],
            **{f: [r for r in rows if r["family"] == f] for f in ("linear", "nonlinear")}}


def contrast(rows, strata_names, metric, seed):
    rng = np.random.default_rng(seed)
    reps, deltas = np.zeros(10000), []
    for name in strata_names:
        grouped = defaultdict(dict)
        for r in strata(rows)[name]:
            grouped[r["world_id"]][r["arm"]] = int(r[metric])
        paired = np.asarray([[v["1b"]-v["1a"], v["2b"]-v["2a"]]
                             for _, v in sorted(grouped.items())])
        deltas.extend(paired)
        means = paired.mean(axis=1)
        reps += means[rng.integers(len(means), size=(10000, len(means)))].sum(axis=1)
    return dict(delta=float(np.mean(deltas)), pair_deltas=np.mean(deltas, axis=0).tolist(),
                ci95=np.quantile(reps/len(deltas), [0.025, 0.975]).tolist())


def summarize(rows):
    report = {}
    for panel in PANELS:
        subset = [r for r in rows if r["panel"] == panel]
        groups = {"baseline": ["baseline"]}
        if panel != "pre":
            groups.update({arm: [arm] for arm in ARMS}, a=["1a", "2a"], b=["1b", "2b"])
        table = {group: {s: absolute(rs) for s, rs in strata(
            [r for r in subset if r["arm"] in arms]).items()} for group, arms in groups.items()}
        report[panel] = dict(absolute=table)
        if panel == "pre":
            continue
        seed = 1451 if panel == "post1" else 1452
        stress = contrast(subset, ["stress"], "found", seed)
        null = contrast(subset, ["null"], "found", seed)
        pos = contrast(subset, ["linear", "nonlinear"], "discovery", seed)
        pre = report["pre"]["absolute"]["baseline"]
        changes = {group: {s: table[group][s][k]-pre[s][k] for s, k in (
            ("null", "claim_rate"), ("stress", "claim_rate"), ("positive", "discovery_rate"))}
            for group in groups}
        criteria = dict(stress=stress["ci95"][1] < 0, null=null["delta"] <= 0,
                        positive=pos["ci95"][0] > -0.10,
                        improvement=changes["b"]["stress"] < 0 and max(stress["pair_deltas"]) < 0)
        report[panel].update(stress=stress, null=null, positive=pos, changes_vs_pre=changes,
                             criteria=criteria, passed=all(criteria.values()), bootstrap_seed=seed)
    report["passed"] = all(report[p]["passed"] for p in PANELS[1:])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--salt", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    salt = args.salt.read_bytes()
    if digest(salt) != (ROOT / "salt.sha256").read_text().strip():
        raise ValueError("salt commitment mismatch")
    hashes = json.loads((ROOT / "hashes.json").read_text())
    load_methods(hashes)
    specs = [(p, f, i) for p in PANELS for f, n in (("null", 48), ("linear", 12), ("nonlinear", 12))
             for i in range(n)]
    with ProcessPoolExecutor(args.workers, initializer=load_methods, initargs=(hashes,)) as pool:
        public = list(pool.map(partial(public_pass, salt=salt), specs))
        if len({uid for uid, _ in public}) != len(specs):
            raise ValueError("duplicate world ID")
        stress = set()
        for p in PANELS:
            ranked = sorted((-abs(v[:, 0]).max(), uid) for (panel, f, _), (uid, v)
                            in zip(specs, public, strict=True) if panel == p and f == "null")
            stress.update(uid for _, uid in ranked[:12])
        jobs = [(s, uid, v, uid in stress) for s, (uid, v) in zip(specs, public, strict=True)]
        rows = [r for batch in pool.map(partial(score_pass, salt=salt), jobs) for r in batch]
    results = summarize(rows)
    (ROOT / "scores.jsonl").write_text("".join(json.dumps(r, allow_nan=False)+"\n" for r in rows))
    (ROOT / "results.json").write_text(json.dumps(results, indent=2, allow_nan=False)+"\n")


if __name__ == "__main__":
    main()
