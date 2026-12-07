"""Trusted generation and scoring, using fenced PostgreSQL jobs and private artifacts."""

from __future__ import annotations

import argparse
import json
import logging
import signal
import time
from contextlib import contextmanager
from threading import Event, Thread

import polars as pl
from alphaworlds_core.feedback import training_feedback
from alphaworlds_core.predictor import predict_expression
from alphaworlds_core.scoring import EVALUATOR_VERSION, fit_training_scale, score_submission
from alphaworlds_core.scoring_contracts import InvalidSubmission
from alphaworlds_core.worlds import WorldRejected
from sqlalchemy.exc import SQLAlchemyError

from . import research_queue as queue
from . import scientific_rule, storage
from .generate import build_world
from .sandbox import MAX_WALL_SECONDS, SandboxBusy, SandboxError, configured_runtime, run_python


log = logging.getLogger("alphaworlds.worker")


def event(name: str, job: dict, **details) -> None:
    log.info(json.dumps({"event": name, "job_id": str(job["id"]),
                         "job_type": job["type"], **details}))


@contextmanager
def keep_lease(job: dict):
    stop = Event()
    lost = Event()

    def renew():
        while not stop.wait(20):
            try:
                if queue.heartbeat(job["id"], job["lease_token"]):
                    continue
            except SQLAlchemyError:
                pass
            lost.set()
            return

    thread = Thread(target=renew, name="research-job-heartbeat", daemon=True)
    thread.start()
    try:
        yield lost
    finally:
        stop.set()
        thread.join()


def _evaluate(job: dict, item: dict, lost: Event) -> bool:
    if item["evaluator_version"] != EVALUATOR_VERSION:
        raise RuntimeError("Frozen evaluator version is unavailable on this worker")
    world = storage.read_world(item["world_id"], item["bundle_ref"])
    rule_options = scientific_rule.score_options(item["world_id"], world.provenance, world.truth)
    checksum = item["predictor_hash"]
    scale, scores = None, None
    runtime = "no-predictor/1"
    predictor = None
    if checksum:
        predictor = storage.load_predictor(checksum)
        if predictor["kind"] == "python":
            runtime = configured_runtime()
            deadline = time.monotonic() + MAX_WALL_SECONDS

            def predict(frame):
                return run_python(predictor["source"], storage.predictor_inputs(frame), deadline=deadline)
        elif predictor["kind"] == "expression":
            def predict(frame):
                return predict_expression(predictor["expression"], storage.predictor_inputs(frame))
            runtime = "causal-expression/1"
        else:
            raise InvalidSubmission("Unsupported predictor kind")
    if not queue.bind_runtime(job["id"], job["lease_token"], runtime=runtime):
        return False
    if predictor is not None:
        # This fixed observation prefix is available before submission in both modes.
        # No test scores or labels determine exposure scaling.
        times = world.observations["timestamp"].unique().sort().head(256)
        prefix = world.observations.filter(pl.col("timestamp") <= times[-1])
        scale = fit_training_scale(predict(prefix))
        scores = []
        for path in world.paths:
            if lost.is_set():
                return False
            scores.append(predict(path))
    result = score_submission(paths=world.paths, scores=scores, world_type=item["world_type"],
                              has_target=world.truth["has_signal"], decision=item["decision"],
                              confidence_alpha=item["confidence_alpha"], training_scale=scale, **rule_options)
    result["execution"] = {"predictor_sha256": checksum, "runtime": runtime,
                           "split_sha256": item["bundle_ref"], "scale_visible_bars": 256}
    feedback = None
    if item["mode"] == "training":
        feedback = training_feedback(mode="training", truth=world.truth, result=result)
    if lost.is_set():
        return False
    report_ref = storage.store_report(item["evaluation_id"], result)
    return queue.finish_evaluation(job["id"], job["lease_token"], private_result=result,
                                   training_feedback=feedback, report_ref=report_ref)


def run_one(*, job_type: str | None = None) -> bool:
    job = queue.claim_job(job_type=job_type)
    if job is None:
        return False
    token = job["lease_token"]
    with keep_lease(job) as lost:
        try:
            item = queue.get_job_input(job["id"], token)
            if item is None:
                return True
            if job["type"] == "evaluate":
                finished = _evaluate(job, item, lost)
            elif job["type"] == "generate":
                bundle = build_world(item)
                bundle.provenance["scoring_rule"] = scientific_rule.freeze_rule(bundle)
                manifest, ref = storage.store_world(item["world_id"], bundle)
                finished = not lost.is_set() and queue.finish_generation(
                    job["id"], token, family_code=bundle.truth["mechanism_id"],
                    generator_version=bundle.truth["generator_version"], manifest=manifest,
                    bundle_ref=ref, rule_version=EVALUATOR_VERSION,
                )
            else:
                raise ValueError("Unknown job type")
            event("finished" if finished else "lease_lost", job)
        except SandboxBusy:
            event("runner_busy", job)
            queue.defer_busy_runner(job["id"], token)
        except Exception as exc:
            if isinstance(exc, SandboxError):
                code, retryable = exc.code, exc.retryable
            elif isinstance(exc, InvalidSubmission):
                code, retryable = "INVALID_SUBMISSION", False
            elif isinstance(exc, WorldRejected):
                code, retryable = "GENERATION_REJECTED", False
            else:
                code, retryable = "INTERNAL_RETRYABLE", True
            # Exception messages can contain submitted code, private paths or credentials.
            event("job_failed", job, code=code, exception_type=type(exc).__name__)
            queue.fail_job(job["id"], token, code=code, retryable=retryable)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Attempt one eligible job, then exit.")
    parser.add_argument("--type", choices=("generate", "evaluate"), dest="job_type")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    stop = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        try:
            claimed = run_one(job_type=args.job_type)
        except SQLAlchemyError:
            if args.once:
                raise
            log.error('{"event":"queue_connection_failed"}')
            stop.wait(5)
            continue
        if args.once:
            break
        if not claimed:
            stop.wait(2)


if __name__ == "__main__":
    main()
