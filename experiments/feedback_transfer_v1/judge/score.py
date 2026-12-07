"""Offline, paired AlphaWorlds feedback trial. Run from repository root.

.venv/bin/python -IB /tmp/aw-feedback-trial/judge/score.py SHA256_A SHA256_B
Consumes frozen, manually reviewed local research code only.
"""
import argparse
import csv
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from uuid import UUID

THREADS = dict.fromkeys(("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
                         "OMP_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS",
                         "POLARS_MAX_THREADS", "NUMEXPR_NUM_THREADS"), "1")
os.environ.update(THREADS)
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FILES = {"A": ROOT / "arm-a/method.py", "B": ROOT / "arm-b/method.py", "baseline": ROOT / "baseline.py"}
ARMS = (*FILES, "mean")
FAMILIES = ("null", "linear", "nonlinear", "interaction", "conditional", "dynamic")
TIMEOUT = 120
SALT_SHA = "6e7383428789a113a90f01d01b2c60e25b9b32dd48b9e78e2416e51814109bdb"
BASE_SHA = "3615a3885edf6c9a8015124fa0983b3460d23b7db2826bcbf96b54dd23f6d3c5"
PROTOCOL_SHA = "081cff9d4efaa7cba79693115cb1043f0cec5f00cd69fddac43d8618e83f8999"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run_method(name, sha):
    with np.load(io.BytesIO(sys.stdin.buffer.read()), allow_pickle=False) as supplied:
        x, y, features = (supplied[k] for k in ("x", "y", "features"))
    x.setflags(write=False)
    y.setflags(write=False)
    features.setflags(write=False)
    if name == "mean":
        mean = y.mean()
        predict = lambda rows: np.full(len(rows), mean)
    else:
        path = FILES[name]
        source = path.read_bytes()
        if digest(source) != sha:
            raise ValueError("frozen source mismatch")
        namespace = {"__name__": "frozen_method"}
        exec(compile(source, str(path), "exec"), namespace)
        predict = namespace["fit"](x, y)
    def checked(rows):
        forecast = np.asarray(predict(rows))
        if forecast.shape != (len(rows),) or forecast.dtype.kind not in "fiu" or not np.isfinite(forecast).all():
            raise ValueError("invalid prediction")
        return forecast
    batch = checked(features)
    singles = np.array([checked(features[i:i+1])[0] for i in range(len(features))])
    np.testing.assert_allclose(batch, singles, rtol=1e-10, atol=1e-14)
    stream = io.BytesIO()
    np.save(stream, singles, allow_pickle=False)
    sys.stdout.buffer.write(stream.getvalue())


def forecast_all(x, y, features, hashes):
    inputs = io.BytesIO()
    np.savez(inputs, x=x, y=y, features=features)
    for arm in ARMS:
        p = subprocess.run([sys.executable, "-IB", str(Path(__file__).resolve()), "--worker", arm, hashes.get(arm, "-")],
                           input=inputs.getvalue(), stdout=subprocess.PIPE, timeout=TIMEOUT, check=True,
                           cwd=HERE, env={**THREADS, "PATH": os.defpath, "LC_ALL": "C"})
        yield arm, np.load(io.BytesIO(p.stdout), allow_pickle=False)


def address(salt, panel, family, repetition):
    # UUID and seed occupy different halves of HMAC-SHA256 of this unique trial address.
    key = f"aw-feedback-trial/v1/blind/{panel}/{family}/{repetition}".encode("ascii")
    raw = hmac.digest(salt, key, "sha256")
    return UUID(bytes=raw[:16], version=4), int.from_bytes(raw[16:], "big")


def summarize(records, panel):
    rng = np.random.default_rng(712 + panel)
    panels = [[r for r in records if r["panel"] == panel and r["family"] == f] for f in FAMILIES]
    assert all(len(f) == 10 for f in panels)
    indices = rng.integers(10, size=(len(FAMILIES), 10000, 10))
    result = {"n_worlds": 60, "bootstrap_seed": 712 + panel, "mean_mse": {}, "percent_reductions": {}}
    for arm in ARMS:
        result["mean_mse"][arm] = float(np.mean([r[f"mse_{arm}"] for fam in panels for r in fam]))
    for reference, method in (("A","B"), ("baseline","A"), ("baseline","B"), ("mean","A"), ("mean","B"), ("mean","baseline")):
        values = np.array([[100*(r[f"mse_{reference}"] - r[f"mse_{method}"])/r[f"mse_{reference}"]
                            for r in group] for group in panels])
        samples = values[np.arange(len(FAMILIES))[:,None,None], indices].mean(axis=(0,2))
        result["percent_reductions"][f"{method}_vs_{reference}"] = {
            "mean": float(values.mean()), "ci95": np.quantile(samples, [0.025, 0.975]).tolist(),
            "wins": int((values > 0).sum()), "ties": int((values == 0).sum()),
            "by_family": dict(zip(FAMILIES, values.mean(axis=1).tolist(), strict=True))}
    effect = result["percent_reductions"]["B_vs_A"]
    result["passes"] = bool(effect["mean"] > 0 and effect["ci95"][0] > 0)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("sha_a")
    parser.add_argument("sha_b")
    args = parser.parse_args()
    hashes = {"A": args.sha_a, "B": args.sha_b, "baseline": BASE_SHA}
    for arm, sha in hashes.items():
        if digest(FILES[arm].read_bytes()) != sha:
            raise ValueError(f"{arm} hash mismatch")
    salt = (HERE/"salt").read_bytes()
    if digest(salt) != SALT_SHA or (ROOT/"salt.sha256").read_text().strip() != SALT_SHA:
        raise ValueError("salt commitment mismatch")
    if digest((ROOT/"protocol").read_bytes()) != PROTOCOL_SHA:
        raise ValueError("protocol hash mismatch")
    repo = Path.cwd()
    sys.path.insert(0, str(repo/"packages/alphaworlds-core/src"))
    from alphaworlds_core.worlds import FEATURE_COLUMNS, GENERATOR_VERSION, generate_controlled
    import scipy
    import polars
    # Practice-only preflight before creating the first test world.
    with np.load(sorted((ROOT/"practice").glob("*.npz"))[0]) as p:
        list(forecast_all(p["x"][:-128], p["y"][:-128], p["x"][-128:], hashes))
    rows = []
    for panel in (1, 2):
        for family in FAMILIES:
            for rep in range(10):
                world_id, seed = address(salt, panel, family, rep)
                ic = 0 if family == "null" else (0.05, 0.15)[rep%2]
                world = generate_controlled(world_id=world_id, seed=seed, mode="blind", family=family,
                                            target_ic=ic, n_bars=8000, n_assets=1, n_paths=3, test_bars=512)
                obs = world.observations
                x = obs.select(FEATURE_COLUMNS).to_numpy()[:-1]
                y = np.diff(np.log(obs["close"].to_numpy()))
                features = np.concatenate([p.select(FEATURE_COLUMNS).to_numpy() for p in world.paths])
                labels = np.stack([p["target_return"].to_numpy() for p in world.paths])
                row = {"panel": panel, "family": family, "rep": rep, "world_id": str(world_id), "target_ic": ic}
                for name, forecasts in forecast_all(x, y, features, hashes):
                    losses = np.square(forecasts.reshape(3,512) - labels).mean(axis=1)
                    row[f"mse_{name}"] = float(losses.mean())
                    for path, loss in enumerate(losses):
                        row[f"path_{path}_mse_{name}"] = float(loss)
                row["B_vs_A_pct"] = 100*(row["mse_A"]-row["mse_B"])/row["mse_A"]
                rows.append(row)
            print(f"panel {panel}: {family} complete", flush=True)
    summaries = [summarize(rows, panel) for panel in (1,2)]
    csv_path = HERE/"worlds.csv"
    with csv_path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    results = {"panels": summaries, "passes_both": all(p["passes"] for p in summaries),
               "hashes": hashes, "salt_hex": salt.hex(), "salt_sha256": SALT_SHA,
               "protocol_sha256": PROTOCOL_SHA, "score_sha256": digest(Path(__file__).read_bytes()),
               "csv_sha256": digest(csv_path.read_bytes()), "generator": GENERATOR_VERSION,
               "repo_commit": subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip(),
               "python": platform.python_version(), "numpy": np.__version__, "polars": polars.__version__,
               "scipy": scipy.__version__, "cpu": platform.machine(), "thread_limits": THREADS,
               "timeout_sec_per_method_world": TIMEOUT, "row_equivalence": "all 1536 hidden rows per method per world"}
    (HERE/"results.json").write_text(json.dumps(results, indent=2, allow_nan=False)+"\n")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        run_method(*sys.argv[2:])
    else:
        main()
