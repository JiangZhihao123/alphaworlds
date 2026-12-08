"""Score six frozen local research procedures on paired synthetic markets."""
from concurrent.futures import ProcessPoolExecutor
import csv
import hashlib
import hmac
import json
import os
from pathlib import Path
from uuid import UUID

for name in ("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "OMP_NUM_THREADS", "POLARS_MAX_THREADS", "MKL_NUM_THREADS"):
    os.environ[name] = "1"

import numpy as np
from alphaworlds_core.dsl import FEATURE_COLUMNS, FAMILIES
from alphaworlds_core.worlds import generate_controlled

ROOT = Path(__file__).resolve().parent
ARMS = ("1a", "1b", "2a", "2b", "3a", "3b")


def true_inputs(node):
    if node["op"] == "feature":
        return {FEATURE_COLUMNS.index(node["name"])}
    return set().union(*(true_inputs(child) for child in node.get("args", [])))


def load_methods():
    hashes = json.loads((ROOT / "hashes.json").read_text())
    methods = {}
    for arm in ARMS:
        path = ROOT / arm / "method.py"
        data = path.read_bytes()
        assert hashlib.sha256(data).hexdigest() == hashes[arm]
        namespace = {"__name__": arm}
        exec(compile(data, str(path), "exec"), namespace)
        methods[arm] = namespace["fit"]
    return methods


def score_family(panel, salt, family):
    methods = load_methods()
    rows = []
    for rep in range(10):
        digest = hmac.digest(salt, f"aw-history-v2/{panel}/{family}/{rep}".encode(), "sha256")
        world_id = UUID(bytes=digest[:16], version=4)
        ic = 0 if family == "null" else (0.05, 0.15)[rep % 2]
        world = generate_controlled(world_id=world_id, seed=int.from_bytes(digest[16:], "big"),
                                    mode="blind", family=family, target_ic=ic)
        x = world.observations.select(FEATURE_COLUMNS).to_numpy()[:-1]
        y = np.diff(np.log(world.observations["close"].to_numpy()))
        x.setflags(write=False)
        y.setflags(write=False)
        truth = true_inputs(world.truth["expression"])
        for arm, fit in methods.items():
            predict, features = fit(x, y)
            assert isinstance(features, list) and features == sorted(set(features)) and len(features) <= 5
            assert all(isinstance(i, (int, np.integer)) and 0 <= i < 32 for i in features)
            found = set(features)
            losses = []
            for path in world.paths:
                xp = path.select(FEATURE_COLUMNS).to_numpy()
                xp.setflags(write=False)
                # Only forecasts returned at the final row of the visible prefix
                # enter the metric, even though the batch is also checked.
                preds = np.array([np.asarray(predict(xp[:t]))[-1] for t in range(1, len(xp)+1)])
                batch = np.asarray(predict(xp))
                assert batch.shape == preds.shape == (512,) and np.isfinite(preds).all()
                np.testing.assert_allclose(preds, batch, rtol=1e-8, atol=1e-12)
                losses.append(np.mean((preds - path["target_return"].to_numpy())**2))
            rows.append(dict(panel=panel, world=str(world_id), family=family, rep=rep, arm=arm,
                             mse=float(np.mean(losses)), feature_f1=(2*len(found & truth)/(len(truth)+len(found)) if truth else None),
                             claim=int(bool(features)), features=" ".join(map(str,features)),
                             true_inputs=" ".join(map(str,sorted(truth)))))
    print(f"panel {panel} {family} complete", flush=True)
    return rows


def summarize(rows, panel):
    results = {}
    for metric in ("mse_reduction_pct", "f1_gain", "null_claim_gain"):
        fams = FAMILIES if metric == "mse_reduction_pct" else [f for f in FAMILIES if (f == "null") == (metric == "null_claim_gain")]
        values = np.empty((len(fams),10,3))
        for j,fam in enumerate(fams):
            for rep in range(10):
                arms = {r["arm"]:r for r in rows if r["family"]==fam and r["rep"]==rep}
                for i in range(3):
                    a,b = [arms[f"{i+1}{arm}"] for arm in "ab"]
                    if metric == "mse_reduction_pct":
                        val = 100*(a["mse"]-b["mse"])/a["mse"]
                    elif metric == "f1_gain":
                        val = b["feature_f1"]-a["feature_f1"]
                    else:
                        val = b["claim"]-a["claim"]
                    values[j,rep,i] = val
        wc = values.mean(axis=2)
        idx = np.random.default_rng(712+panel).integers(10, size=(len(fams),10000,10))
        boot = wc[np.arange(len(fams))[:,None,None],idx].mean(axis=(0,2))
        results[metric] = dict(mean=float(wc.mean()), ci95=np.quantile(boot,[.025,.975]).tolist(),
                               pairs=values.mean(axis=(0,1)).tolist())
    return results


def main():
    salt=(ROOT/"salt").read_bytes()
    assert hashlib.sha256(salt).hexdigest() == (ROOT/"salt.sha256").read_text().strip()
    load_methods()
    allrows=[]
    panels=[]
    with ProcessPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(score_family, panel, salt, fam) for panel in (1, 2) for fam in FAMILIES]
        for job in jobs:
            allrows.extend(job.result())
    for panel in (1, 2):
        panels.append(summarize([r for r in allrows if r["panel"] == panel], panel))
    with (ROOT/"scores.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=allrows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(allrows)
    (ROOT/"results.json").write_text(json.dumps(panels,indent=2)+"\n")


if __name__ == "__main__":
    main()
