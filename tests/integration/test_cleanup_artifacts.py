"""Private filesystem and PostgreSQL GC, plus an offline S3 request-contract check."""

import fcntl
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import UUID, uuid4

import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from alphaworlds_core.worlds import generate_controlled
from aw_api import cleanup_artifacts as gc, comparisons, research_queue as queue, scientific_rule, storage, worker
from aw_api.research_models import canonical_json
from aw_api.research_sql import jsonb, query
from test_research import ROOT, erasure_databases, make_agent, publish, scored_input, submit, world
from test_scientific_rule import evidence_file


@pytest.fixture
def maintenance(erasure_databases, tmp_path, monkeypatch):
    migration, _, _, url, _ = erasure_databases
    monkeypatch.setattr(gc, "get_engine", lambda: migration)
    state = tmp_path / "gc"
    state.mkdir(mode=0o700)
    for kind in gc.BUCKETS:
        storage._path(kind, "").mkdir(parents=True)
    return migration, state, url


def test_concurrent_predictor_and_report_publication(maintenance, monkeypatch):
    db, state, _ = maintenance
    agent, _, _ = make_agent(db)
    published = publish(db, "training")
    item = world(agent)
    predictor = {"kind": "expression", "expression": {"op": "feature", "name": "feature_00"}}
    checksum = storage.digest(canonical_json(predictor))
    ready, release = Event(), Event()

    def pause_after(write):
        def wrapped(*args):
            result = write(*args)
            ready.set()
            assert release.wait(15)
            return result
        return wrapped

    def sweep():
        return gc.sweep(state, apply=True, grace_hours=0)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with monkeypatch.context() as patch:
            patch.setattr(storage, "save_predictor", pause_after(storage.save_predictor))
            working = pool.submit(submit, agent, item, decision="found", predictor=predictor)
            try:
                assert ready.wait(5)
                assert sweep()["busy"] == 1
                assert storage.load_predictor(checksum) == predictor
            finally:
                release.set()
            evaluation = UUID(working.result(timeout=5)["evaluation_id"])

        job = queue.claim_job(job_type="evaluate")
        result = scored_input(job)
        old_key = storage.store_report(evaluation, {"abandoned": True})
        ready.clear()
        release.clear()
        with monkeypatch.context() as patch:
            patch.setattr(storage, "store_report", pause_after(storage.store_report))
            working = pool.submit(queue.finish_evaluation, job["id"], job["lease_token"], **result)
            try:
                assert ready.wait(5)
                assert sweep()["busy"] == 2
            finally:
                release.set()
            assert working.result(timeout=5)
    with db.begin() as c:
        key = query(c, "SELECT report_ref FROM private.evaluation_results").scalar_one()
        query(c, "UPDATE worlds SET status='retired' WHERE id=:id", id=published)
        ref = query(c, "SELECT bundle_ref FROM private.world_truths WHERE world_id=:id", id=published).scalar_one()
    assert sweep()["deleted"] == 1
    assert not storage._path("private", old_key).exists()
    assert storage._path("private", key).is_file()
    assert storage.load_predictor(checksum) == predictor
    assert storage.read_world(published, ref).paths


def test_first_calibration_pin_and_prepublication_world(maintenance, evidence_file, monkeypatch):
    db, state, _ = maintenance
    monkeypatch.setenv("AW_CONTROLLED_REFERENCE_FILE", str(evidence_file))
    wid = queue.enqueue_generation(world_type="controlled", mode="blind")
    pin_ready, world_ready = Event(), Event()
    pin_resume, world_resume = Event(), Event()
    save_pin, save_world = storage.save_calibration, storage.store_world

    def pause_pin(document):
        result = save_pin(document)
        pin_ready.set()
        assert pin_resume.wait(15)
        return result

    def pause_world(world_id, bundle):
        result = save_world(world_id, bundle)
        world_ready.set()
        assert world_resume.wait(15)
        return result

    monkeypatch.setattr(storage, "save_calibration", pause_pin)
    monkeypatch.setattr(storage, "store_world", pause_world)
    with ThreadPoolExecutor(max_workers=1) as pool:
        working = pool.submit(worker.run_one, job_type="generate")
        try:
            assert pin_ready.wait(30)
            assert gc.sweep(state, apply=True, grace_hours=0)["busy"] == 1
            pin_resume.set()
            assert world_ready.wait(15)
            assert gc.sweep(state, apply=True, grace_hours=0)["deleted"] == 0
        finally:
            pin_resume.set()
            world_resume.set()
        assert working.result(timeout=10)
    with db.connect() as conn:
        ref = query(conn, "SELECT bundle_ref FROM private.world_truths WHERE world_id=:id", id=wid).scalar_one()
    assert gc.sweep(state, apply=True, grace_hours=0)["eligible"] == 0
    stored = storage.read_world(wid, ref)
    assert scientific_rule.score_options(wid, stored.provenance, stored.truth)["calibration"].qualified


def test_comparison_draw_is_protected_through_commit_and_released_on_failure(maintenance, monkeypatch):
    db, state, _ = maintenance
    monkeypatch.setattr(comparisons, "get_engine", queue.get_engine)  # actual worker login
    monkeypatch.delenv("AW_CONTROLLED_REFERENCE_FILE", raising=False)
    with db.begin() as conn:
        query(conn, "UPDATE research_controls SET cohort_size=5")
    upload = storage.store_world
    uploaded, resume = Event(), Event()

    def pause_first(wid, bundle):
        result = upload(wid, bundle)
        if not uploaded.is_set():
            uploaded.set()
            assert resume.wait(15)
        return result

    def prepare():
        return comparisons.prepare_draw("controlled", n_bars=64, test_bars=32)

    monkeypatch.setattr(storage, "store_world", pause_first)
    with ThreadPoolExecutor(max_workers=1) as pool:
        working = pool.submit(prepare)
        try:
            assert uploaded.wait(10)
            with db.connect() as c:
                assert query(c, "SELECT count(*) FROM worlds").scalar_one() == 0
            counts = gc.sweep(state, apply=True, grace_hours=0)
            assert counts["busy"] == 5 and counts["deleted"] == 0
        finally:
            resume.set()
        draw = working.result(timeout=20)
    with db.connect() as c:
        kept = query(c, """SELECT id,bundle_ref FROM worlds JOIN private.world_truths ON world_id=id
                           WHERE comparison_draw_id=:draw""", draw=draw).all()
    assert len(kept) == 5

    def fail_after_upload(wid, bundle):
        upload(wid, bundle)
        raise OSError("interrupted before publishing the draw")

    monkeypatch.setattr(storage, "store_world", fail_after_upload)
    with pytest.raises(OSError, match="interrupted"):
        prepare()
    assert gc.sweep(state, apply=True, grace_hours=0)["deleted"] == 5
    assert all(len(storage.read_world(wid, ref).paths) == 3 for wid, ref in kept)


def test_failed_world_upload_and_resumed_filesystem_inventory(maintenance, tmp_path):
    db, state, url = maintenance
    wid = queue.enqueue_generation(world_type="controlled", mode="blind")
    job = queue.claim_job(job_type="generate")
    bundle = generate_controlled(world_id=wid, seed=33, mode="blind", family="null",
                                 target_ic=0., n_bars=48, n_assets=1, test_bars=24, n_paths=3)
    bundle.paths[1] = bundle.paths[1].drop("oracle")
    with pytest.raises(ValueError, match="missing scoring fields"):
        storage.store_world(wid, bundle)
    partial = [storage._path("observation", storage._observation_key(wid)),
               storage._path("private", f"worlds/{wid}/path-0.parquet")]
    assert all(path.is_file() for path in partial)
    assert gc.sweep(state, apply=True, grace_hours=0)["deleted"] == 0
    assert queue.fail_job(job["id"], job["lease_token"], code="INTERNAL_RETRYABLE", retryable=True)
    assert gc.sweep(state, apply=True, grace_hours=0)["deleted"] == 0
    with db.begin() as c:
        query(c, "UPDATE jobs SET next_run_at=now() WHERE id=:id", id=job["id"])
    job = queue.claim_job(job_type="generate")
    assert queue.fail_job(job["id"], job["lease_token"], code="GENERATION_REJECTED", retryable=False)

    pin = storage.save_calibration({"fixture": "retained"})
    protocol_pin = storage.save_calibration({"fixture": "protocol"})
    lost = storage.save_calibration({"fixture": "unpublished"})
    with db.begin() as c:
        query(c, """INSERT INTO private.scoring_rules(evaluator_version,mode,world_type,evidence_sha256)
                    VALUES ('gc-test','blind','controlled',:pin)""", pin=pin)
        query(c, "INSERT INTO private.comparison_protocols(design) VALUES (:design)",
              design=jsonb({"scoring": {"evidence_sha256": protocol_pin}}))
    unreferenced = [storage.save_predictor(str(i).encode()) for i in range(9)]
    market = tmp_path / "market"
    market.mkdir()
    operator = market / "index.json"
    operator.write_bytes(b"operator-owned")
    storage._path("private", f"worlds/{uuid4()}").symlink_to(market, target_is_directory=True)
    sym = storage._path("private", f"worlds/{wid}/index.json")
    sym.symlink_to(operator)
    other = storage._path("private", f"worlds/{wid}/operator.parquet")
    other.write_bytes(b"operator-owned")
    assert gc.sweep(state, apply=True)["deleted"] == 0  # default 24-hour grace

    lock = tmp_path / "snapshot.lock"
    lock.touch()
    cmd = [sys.executable, "-m", "aw_api.cleanup_artifacts", "--state-dir", str(state),
           "--backup-lock", str(lock), "--grace-hours", "0"]
    env = dict(os.environ, DATABASE_URL=url("migrate"), PYTHONPATH="apps/server:packages/alphaworlds-core/src")
    preview = subprocess.run(cmd, env=env, cwd=ROOT, text=True, capture_output=True, check=True)
    assert '"eligible": 12' in preview.stdout and '"deleted": 0' in preview.stdout
    with lock.open("rb") as backup:
        fcntl.flock(backup, fcntl.LOCK_EX)
        assert "maintenance_lock_busy" in subprocess.check_output(cmd + ["--apply"], env=env, cwd=ROOT, text=True)
    forbidden = subprocess.run(cmd, env=env | {"DATABASE_URL": url("worker")}, cwd=ROOT, capture_output=True)
    assert forbidden.returncode == 1
    total = 0
    for _ in range(70):
        result = gc.sweep(state, apply=True, limit=1, grace_hours=0)
        assert result["examined"] <= 1
        total += result["deleted"]
        if total == 12:
            break
    assert total == 12
    assert all(not path.exists() for path in partial)
    assert all(not storage._path("predictor", f"sha256/{h}.json").exists() for h in unreferenced)
    assert not storage._path("private", f"calibration/{lost}.json").exists()
    assert storage.load_calibration(pin) == {"fixture": "retained"}
    assert storage.load_calibration(protocol_pin) == {"fixture": "protocol"}
    assert operator.is_file() and other.is_file() and sym.is_symlink()


def test_r2_continuation_and_shared_monthly_allowance(maintenance, monkeypatch):
    _, state, _ = maintenance
    monkeypatch.setenv("AW_STORAGE", "r2")
    monkeypatch.setenv("AW_ENV", "production")
    monkeypatch.setenv("AW_R2_ENDPOINT", "https://" + "0" * 32 + ".r2.cloudflarestorage.com")
    for kind, bucket in gc.BUCKETS.items():
        prefix = f"AW_R2_{kind.upper()}"
        for suffix, value in (("BUCKET", bucket), ("ACCESS_KEY_ID", "test-only"), ("SECRET_ACCESS_KEY", "test-only")):
            monkeypatch.setenv(prefix + "_" + suffix, value)
    clients = {k: storage._r2_client(k, single_attempt=True) for k in gc.BUCKETS}
    stubs = {k: Stubber(v) for k, v in clients.items()}
    assert all(c.meta.config.retries["total_max_attempts"] == 1 for c in clients.values())
    for stub in stubs.values():
        stub.activate()
    month = datetime.now(UTC).strftime("%Y-%m")
    params = dict(apply=True, limit=1, period=month, allowance=8)
    bucket = gc.BUCKETS["predictor"]
    old = datetime.now(UTC) - timedelta(days=2)
    key = "sha256/" + "0" * 64 + ".json"
    try:
        stubs["predictor"].add_response("list_objects_v2", {"IsTruncated": True, "NextContinuationToken": "next",
                                       "Contents": [{"Key": key, "LastModified": old}]},
                                       {"Bucket": bucket, "Prefix": "sha256/", "MaxKeys": 1})
        stubs["predictor"].add_response("delete_object", {}, {"Bucket": bucket, "Key": key})
        assert gc.sweep(state, **params)["deleted"] == 1
        for kind, scope, _ in gc.SCOPES[1:]:
            stubs[kind].add_response("list_objects_v2", {"IsTruncated": False},
                                     {"Bucket": gc.BUCKETS[kind], "Prefix": scope + "/", "MaxKeys": 1})
        stubs["predictor"].add_response("list_objects_v2", {"IsTruncated": False},
                                       {"Bucket": bucket, "Prefix": "sha256/", "MaxKeys": 1,
                                        "ContinuationToken": "next"})
        assert gc.sweep(state, **params)["requests"] == 5
        assert gc.sweep(state, **params)["budget_exhausted"]
        # Preview shares the allowance. Charge even an unsuccessful list before issuing it.
        stubs["predictor"].add_client_error("list_objects_v2", "AccessDenied", http_status_code=403)
        with pytest.raises(ClientError):
            gc.sweep(state, **(params | {"apply": False}))
        assert gc.sweep(state, **(params | {"apply": False}))["requests"] == 0
        monkeypatch.setenv("AW_R2_PRIVATE_BUCKET", "other-bucket")
        with pytest.raises(ValueError, match="Unexpected project"):
            gc.sweep(state, **params)
        for stub in stubs.values():
            stub.assert_no_pending_responses()
    finally:
        for stub in stubs.values():
            stub.deactivate()
        storage._r2_client.cache_clear()
