import csv
import hashlib
import hmac
import os
from pathlib import Path
import runpy
from uuid import UUID

for key in ("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "OMP_NUM_THREADS", "POLARS_MAX_THREADS"):
    os.environ[key] = "1"
import numpy as np
from alphaworlds_core.dsl import FEATURE_COLUMNS, FAMILIES
from alphaworlds_core.worlds import generate_controlled

ROOT = Path(__file__).resolve().parent
ARMS = ("1a", "2a", "3a")


def lag_candidate(x, y):
    n = len(x)
    a, b = 3*n//5, 4*n//5
    # Forecast t+1 using the feature at t-lag. Fit labels stop before the split.
    v = np.column_stack([x[5-lag:a-1-lag] for lag in range(1, 6)])
    center = v.mean(axis=0)
    z = v-center
    fit_y = y[5:a-1]
    mean = fit_y.mean()
    cov = (fit_y-mean) @ z
    var = np.maximum((z*z).sum(axis=0), 1e-15)
    best = int(np.argmax(np.abs(cov)/np.sqrt(var)))
    col = best % x.shape[1]
    lag = 1 + best//x.shape[1]
    slope = cov[best]/var[best]

    def forecast(data):
        out = np.full(len(data), mean)
        if len(data) > lag:
            out[lag:] += slope*(data[:-lag,col]-center[best])
        return out

    pred = forecast(x)
    for block in (slice(a,b-1),slice(b,n)):
        s, target = pred[block], y[block]
        if ((s-s.mean()) @ (target-target.mean()) <= 0 or
                np.mean((s-target)**2) >= np.mean((mean-target)**2)):
            return None
    return col, forecast


def inputs(node):
    if node["op"] == "feature":
        return {FEATURE_COLUMNS.index(node["name"])}
    return set().union(*(inputs(child) for child in node.get("args", [])))


def main():
    fits = {arm: runpy.run_path(str(ROOT.parent/"feedback_validation_v3"/arm/"method.py"))["fit"] for arm in ARMS}
    salt = (ROOT/"salt").read_bytes()
    assert hashlib.sha256(salt).hexdigest() == (ROOT/"salt.sha256").read_text().strip()
    rows = []
    for panel in (1,2):
        for family in FAMILIES:
            for rep in range(20 if family == "null" else 8):
                addr = hmac.digest(salt, f"weak-lag-1/{panel}/{family}/{rep}".encode(),"sha256")
                wid=UUID(bytes=addr[:16],version=4)
                w=generate_controlled(world_id=wid,seed=int.from_bytes(addr[16:],"big"),mode="blind",
                                      family=family,target_ic=0 if family=="null" else .05)
                x=w.observations.select(FEATURE_COLUMNS).to_numpy()[:-1]
                y=np.diff(np.log(w.observations["close"].to_numpy()))
                candidate=lag_candidate(x,y)
                truth=inputs(w.truth["expression"])
                for arm,fit in fits.items():
                    predict,claims=fit(x,y)
                    changed=not claims and candidate is not None
                    col,alternative=candidate if changed else (None,predict)
                    losses=[[],[]]
                    for path in w.paths:
                        xp=path.select(FEATURE_COLUMNS).to_numpy()
                        target=path["target_return"].to_numpy()
                        old = np.asarray(predict(xp))
                        new = alternative(xp) if changed else old
                        if changed:
                            np.testing.assert_array_equal(new, [alternative(xp[:t])[-1] for t in range(1,len(xp)+1)])
                        for values,out in zip((old,new),losses):
                            assert values.shape==target.shape and np.isfinite(values).all()
                            out.append(float(np.mean((values-target)**2)))
                    rows.append(dict(panel=panel,world=str(wid),family=family,arm=arm,
                                     old_hit=int(bool(set(claims)&truth)),new_hit=int(bool(set(claims)&truth) or col in truth),
                                     old_claim=int(bool(claims)),new_claim=int(bool(claims) or changed),
                                     old_mse=np.mean(losses[0]),new_mse=np.mean(losses[1])))
    with (ROOT/"scores.csv").open("w",newline="") as f:
        wr=csv.DictWriter(f,fieldnames=rows[0],lineterminator="\n")
        wr.writeheader()
        wr.writerows(rows)
    for panel in (1,2):
        subset=[r for r in rows if r["panel"]==panel]
        for fams,metric in ((set(FAMILIES)-{"null"},"hit"),({"null"},"claim")):
            sample=[r for r in subset if r["family"] in fams]
            print(panel,metric,len(sample),[sum(r[g+"_"+metric] for r in sample) for g in ("old","new")])
        print(panel,"relative MSE reduction pct",100*np.mean([1-r["new_mse"]/r["old_mse"] for r in subset]))


if __name__ == "__main__":
    main()
