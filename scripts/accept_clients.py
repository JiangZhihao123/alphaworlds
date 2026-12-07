"""Run native training acceptance, with evolution and a blind retest by default."""

import argparse
import asyncio
from datetime import UTC, datetime
import getpass
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
import numpy as np
import polars as pl

from accept_clients_native import TOOLS, AcceptanceError, native_client
from mcp_client_probe import TOKEN_VAR


def require(condition, message):
    if not condition:
        raise AcceptanceError(message)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def secure_url(value):
    url = urlsplit(value)
    return (url.hostname and url.username is None and url.password is None and not url.fragment and
            (url.scheme == "https" or url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}))


async def observations(world, schema):
    manifest = world["manifest"]
    require(world["world_type"] == manifest["world_type"] == "controlled" and
            manifest["world_id"] == world["world_id"] and manifest["mode"] == world["mode"],
            "Manifest does not describe the allocated world.")
    require(all(manifest[key] == schema[key] for key in ("columns", "predictor_contract", "temporal_rules")),
            "Assigned schema and manifest disagree.")
    length = manifest["byte_size"]
    require(0 < length <= 128 * 1024**2 and secure_url(world["download_url"]), "Invalid download contract.")
    ttl = (datetime.fromisoformat(world["expires_at"]) - datetime.now(UTC)).total_seconds()
    require(0 < ttl <= 901, "Expected a live, short-lived observation link.")
    buf = BytesIO()
    async with httpx.AsyncClient(timeout=40, trust_env=False) as http:
        async with http.stream("GET", world["download_url"]) as response:
            require(response.status_code == 200, f"Observation download returned HTTP {response.status_code}.")
            async for chunk in response.aiter_bytes():
                require(buf.tell() + len(chunk) <= length, "Download exceeds the declared size.")
                buf.write(chunk)
    require(buf.tell() == length and sha(buf.getbuffer()) == manifest["sha256"], "Observation integrity mismatch.")
    buf.seek(0)
    frame = pl.read_parquet(buf)
    columns = [col["name"] for col in schema["columns"]]
    require(frame.height == manifest["row_count"] and frame.columns == columns, "Parquet shape mismatch.")
    public = {"row_id", "asset_id", "timestamp", "open", "high", "low", "close", "volume",
              "funding_rate", "open_interest"}
    training = world["mode"] == "training"
    require(("target_return" in columns) == training and all(
        c in public or c == "target_return" or re.fullmatch(r"feature_[0-9]+", c) for c in columns),
        "Unexpected observation column.")
    return frame


def study(frame, method):
    # Historical next-close returns can also be calculated from the blind observation prefix.
    # Each block drops its final timestamp so a fit label cannot cross a validation boundary.
    frame = frame.sort("asset_id", "timestamp")
    if "target_return" not in frame.columns:
        frame = frame.with_columns((pl.col("close").shift(-1).over("asset_id") / pl.col("close"))
                                   .log().alias("target_return"))
    times = frame["timestamp"].unique().sort().to_list()
    windows = np.array_split(times, [len(times) // 2])
    windows = [windows[0], *np.array_split(windows[1], method["validation_blocks"])]
    features = sorted(c for c in frame.columns if c.startswith("feature_"))
    ic = []
    for timespan in windows:
        block = frame.filter(pl.col("timestamp").is_between(timespan[0], timespan[-1], closed="left"))
        correlations = block.select(pl.corr(c, "target_return").alias(c) for c in features).row(0)
        ic.append(np.asarray(correlations, dtype=float))
    require(all(np.isfinite(row).all() for row in ic), "Nonfinite feature correlation.")
    index = int(np.argmax(np.abs(ic[0])))
    sign = 1 if ic[0][index] >= 0 else -1
    validation = [float(sign * row[index]) for row in ic[1:]]
    passed = min(validation) >= method["minimum_ic"]
    node = {"op": "feature", "name": features[index]}
    if sign < 0:
        node = {"op": "mul", "args": [{"op": "constant", "value": -1}, node]}
    return {"predictor": {"kind": "expression", "expression": node},
            "decision": "found" if passed else "insufficient_evidence",
            "confidence_alpha": .65 if passed else .35,
            "evidence": {"method": "Select the strongest absolute linear correlation in the first half, "
                                   "then require signed replication in each later time block.",
                         "feature_count": len(features), "fit_ic": float(ic[0][index]), "validation_ic": validation,
                         "limitations": "Uncalibrated screening rule and subjective confidence."}}


async def run(args, token):
    out = args.output
    out.mkdir(mode=0o700, parents=False, exist_ok=False)
    trace_file = out / "trace.jsonl"
    def event(action, **values):
        record = {"utc": datetime.now(UTC).isoformat(), "action": action, **values}
        with trace_file.open("a") as f:
            f.write(json.dumps(record, allow_nan=False) + "\n")

    version = subprocess.check_output([args.client, "--version"], text=True, timeout=10).strip()
    event("start", client=version, application_commit=args.application_commit,
          workflow="training_only" if args.training_only else "training_evolution_blind",
          runner_sha256=sha(Path(__file__).read_bytes()),
          transport_sha256=sha(Path(__file__).with_name("accept_clients_native.py").read_bytes()))
    async with native_client(args.client, args.url, token) as peer:
        event("tools_verified", tools=sorted(TOOLS))

        async def call(name, arguments, *, denied=False):
            result = await peer.call(name, arguments)
            envelope = result["structuredContent"]
            code = envelope.get("error", {}).get("code")
            event(name, trace_id=str(UUID(envelope["trace_id"])), ok=envelope["ok"], error=code)
            if denied:
                require(result.get("isError") and envelope["ok"] is False and code == "TRUTH_UNAVAILABLE"
                        and "data" not in envelope, "Expected structured blind truth denial.")
                return
            require(not result.get("isError") and envelope["ok"] is True, f"{name} failed ({code}).")
            return envelope["data"]

        async def checked_history(*assignments):
            history = await call("get_research_history", {"limit": 10})
            for world, submission in assignments:
                require(any(row["assignment_id"] == world["assignment_id"] and row["mode"] == world["mode"] and
                            row["agent_version_id"] == world["agent_version_id"] and row["status"] == "completed" and
                            row["evaluation_id"] == submission["evaluation_id"] for row in history["assignments"]),
                        "Completed assignment/version missing from research history.")
            return history

        async def research(mode, version_id=None):
            alloc = {"mode": mode, "world_type": "controlled", "request_id": str(uuid4())}
            if version_id:
                alloc["agent_version_id"] = version_id
            world = await call("get_world", alloc)
            require(world["mode"] == mode and (not version_id or version_id == world["agent_version_id"]),
                    "Allocation mode or version mismatch.")
            key = {"assignment_id": world["assignment_id"]}
            schema = await call("get_world_schema", key)
            frame = await observations(world, schema)
            config = method_path.read_bytes()
            download = urlsplit(world["download_url"])
            event("observations_verified", mode=mode, **key, world_id=world["world_id"],
                  agent_version_id=world["agent_version_id"], rows=frame.height, columns=frame.width,
                  download_origin=f"{download.scheme}://{download.netloc}",
                  byte_size=world["manifest"]["byte_size"], sha256=world["manifest"]["sha256"])
            frozen = study(frame, json.loads(config))
            (out / f"{mode}-submission.json").write_bytes(canonical(frozen))
            submission = await call("submit_discovery", {
                **key, "agent_version_id": world["agent_version_id"], "request_id": str(uuid4()), **frozen})
            require(submission["status"] == "queued", "Submission was not queued.")
            event("queued", mode=mode, submission_id=submission["submission_id"],
                  evaluation_id=submission["evaluation_id"], decision=frozen["decision"],
                  predictor_sha256=sha(canonical(frozen["predictor"])), method_sha256=sha(config))
            while True:
                status = await call("get_evaluation", {"evaluation_id": submission["evaluation_id"]})
                require(status["evaluation_id"] == submission["evaluation_id"] and status["mode"] == mode,
                        "Evaluation identity mismatch.")
                if mode == "blind":
                    require(status["metrics"] is None, "Blind evaluation disclosed individual metrics.")
                event("poll", mode=mode, status=status["status"], retry_after_seconds=status.get("retry_after_seconds"))
                if status["status"] == "completed":
                    break
                require(status["status"] in {"queued", "running", "retry_wait"}, "Evaluation failed.")
                delay = status["retry_after_seconds"]
                require(delay > 0, "Invalid evaluation poll interval.")
                await asyncio.sleep(delay)

            feedback = await call("get_feedback", key, denied=mode == "blind")
            if mode == "training":
                metrics = feedback["evaluation"]
                require(feedback["mode"] == "training" and feedback["assignment_id"] == key["assignment_id"]
                        and feedback["ground_truth"]["expression"] and feedback["diagnosis"]
                        and metrics == status["metrics"] and metrics["decision"] == frozen["decision"]
                        and metrics["n_paths"] >= 3, "Training feedback does not match this frozen result.")
                details = {"n_paths": metrics["n_paths"], "evaluator_version": metrics["evaluator_version"]}
                if not args.training_only:
                    details.update(family=feedback["ground_truth"]["family"],
                                   recovery=metrics["metrics"]["recovery_pearson"]["value"])
                event("training_reveal", **details)
            return world, submission, feedback

        method_path = out / "method.json"
        base = {"minimum_ic": .04, "validation_blocks": 1}
        method_path.write_bytes(canonical(base))
        training, first, feedback = await research("training")
        if args.training_only:
            await checked_history((training, first))
            event("training_only_complete", assignment_id=training["assignment_id"],
                  agent_version_id=training["agent_version_id"], evaluation_id=first["evaluation_id"])
            return

        # More validation blocks when the revealed target was absent. Both changes alter the retest.
        (out / "method-initial.json").write_bytes(method_path.read_bytes())
        blocks = 2 if feedback["ground_truth"]["has_target"] else 3
        method_path.write_bytes(canonical({**base, "validation_blocks": blocks}))
        config_hash = sha(method_path.read_bytes())
        evolved = await call("record_evolution", {
            "parent_version_id": training["agent_version_id"], "runtime": version,
            "config_hash": config_hash, "request_id": str(uuid4()),
            "change_summary": f"After training reveal, require replication in {blocks} later blocks rather than one."})
        child = evolved["agent_version_id"]
        blind, second, _ = await research("blind", child)
        require(blind["world_id"] != training["world_id"] and first["evaluation_id"] != second["evaluation_id"]
                and blind["assignment_id"] != training["assignment_id"], "Retest is not independent.")
        history = await checked_history((training, first), (blind, second))
        require(child != training["agent_version_id"] and any(
            row["id"] == child and row["parent_id"] == training["agent_version_id"] and
            row["config_hash"] == config_hash for row in history["versions"]), "Evolution chain mismatch.")
        event("complete", parent_version=training["agent_version_id"], child_version=child, config_hash=config_hash)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", choices=["codex", "claude"])
    parser.add_argument("url")
    parser.add_argument("--training-only", action="store_true",
                        help="Finish after verifying one training assignment in research history")
    parser.add_argument("--output", type=Path, required=True, help="New private local evidence directory")
    parser.add_argument("--application-commit", required=True, help="Verified commit deployed at the endpoint")
    args = parser.parse_args()
    url = urlsplit(args.url)
    if not secure_url(args.url) or url.query or url.path != "/mcp":
        parser.error("Use an exact HTTPS /mcp URL or loopback HTTP URL.")
    if not re.fullmatch(r"[0-9a-f]{40}", args.application_commit):
        parser.error("Provide the full verified application Git SHA.")
    token = os.environ.get(TOKEN_VAR) or getpass.getpass("Test Agent credential: ")
    try:
        asyncio.run(asyncio.wait_for(run(args, token), 360))
    except Exception as exc:
        # Transport/library exceptions can embed signed URLs. Only our fixed error text is printable.
        detail = str(exc) if isinstance(exc, AcceptanceError) else type(exc).__name__
        parser.exit(1, f"Acceptance stopped: {detail}\n")
    result = "training and history verification" if args.training_only else "training, evolution and blind retest"
    print(f"{args.client} completed {result}. Evidence in {args.output}")


if __name__ == "__main__":
    main()
