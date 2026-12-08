"""Durable PostgreSQL generation and scoring jobs. Only the trusted worker accesses private data."""

import secrets
from uuid import UUID

from alphaworlds_core.scoring_contracts import EVALUATOR_VERSION
from sqlalchemy import Connection

from . import storage
from .db import get_engine
from .errors import ServiceError
from .identity import emit_activity
from .research_sql import check_budget, check_evaluation_capacity, controls, jsonb, not_found, public_manifest, query


def enqueue_world(conn, world_type, mode):
    if world_type not in ("controlled", "realistic") or mode not in ("training", "blind"):
        raise ValueError("Unknown generation pool.")
    world = query(conn, """
        INSERT INTO worlds(world_type,mode,status) VALUES (:kind,:mode,'generating') RETURNING id
    """, kind=world_type, mode=mode).scalar_one()
    job = query(conn, """
        INSERT INTO jobs(type,target_id) VALUES ('generate',:world) RETURNING id
    """, world=world).scalar_one()
    return world, job


def enqueue_generation(*, world_type: str, mode: str) -> UUID:
    with get_engine().begin() as conn:
        check_budget(conn, controls(conn))
        world, _ = enqueue_world(conn, world_type, mode)
        return world


def publish_world(conn: Connection, *, world_id: UUID, world_type: str, mode: str, family_code: str,
                  generator_version: str, manifest: dict, bundle_ref: str, rule_version: str):
    public = public_manifest(manifest)
    if (public["world_id"], public["world_type"], public["mode"]) != (str(world_id), world_type, mode):
        raise ValueError("World metadata does not match its requested pool.")
    family = query(conn, """
        INSERT INTO world_families AS f(code,generator_version,split_domain,world_type)
        VALUES (:code,:generator,:mode,:kind)
        ON CONFLICT (code,generator_version,split_domain,world_type) DO UPDATE SET code=excluded.code
        RETURNING id
    """, code=family_code, generator=generator_version, mode=mode, kind=world_type).scalar_one()
    published = query(conn, """
        INSERT INTO worlds AS w(id,world_type,mode,status,family_id,manifest,obs_hash,rule_version)
        VALUES (:world,:kind,:mode,'ready',:family,:manifest,:hash,:version)
        ON CONFLICT (id) DO UPDATE SET status='ready',family_id=excluded.family_id,manifest=excluded.manifest,
            obs_hash=excluded.obs_hash,rule_version=excluded.rule_version
        WHERE w.status IN ('generating','validating') AND w.mode=excluded.mode AND w.world_type=excluded.world_type
        RETURNING id
    """, world=world_id, kind=world_type, mode=mode, family=family, manifest=jsonb(public),
          hash=public["sha256"], version=rule_version).scalar()
    if published is None:
        raise ValueError("Cannot replace an already published world or its domain.")
    query(conn, "INSERT INTO private.world_truths(world_id,bundle_ref) VALUES (:world,:ref)",
          world=world_id, ref=bundle_ref)


def _evaluation_state(conn, evaluation_id, status, assignment_status, error=None):
    assignment = query(conn, """
        UPDATE evaluations SET status=:status,error_code=:error WHERE id=:id RETURNING assignment_id
    """, id=evaluation_id, status=status, error=error).scalar_one()
    query(conn, "UPDATE assignments SET status=:status WHERE id=:assignment",
          status=assignment_status, assignment=assignment)


def _fail_locked(conn, job, code, retryable, *, expired=False):
    retry = retryable and job["attempts"] < job["max_attempts"]
    delay = 0 if expired or not retry else min(300, 5 * 2 ** (job["attempts"] - 1))
    query(conn, """
        UPDATE jobs SET status=:status,lease_token=NULL,lease_until=NULL,last_error=:code,
            next_run_at=clock_timestamp()+:delay*interval '1 second',updated_at=clock_timestamp()
        WHERE id=:job
    """, job=job["id"], status="retry_wait" if retry else "failed", code=code, delay=delay)
    if job["type"] == "evaluate":
        invalid = code in ("INVALID_SUBMISSION", "RESOURCE_LIMIT")
        state = "invalid" if invalid else ("retry_wait" if retry else "failed")
        _evaluation_state(conn, job["target_id"], state, "invalid" if invalid else "failed_retryable", code)
    elif not retry:
        query(conn, "UPDATE worlds SET status='rejected' WHERE id=:world", world=job["target_id"])


def _lease_length(seconds):
    if type(seconds) is not int or not 1 <= seconds <= 3600:
        raise ValueError("Lease duration must be between one second and one hour.")


def claim_job(*, lease_seconds: int = 60, job_type: str | None = None) -> dict | None:
    _lease_length(lease_seconds)
    if job_type not in (None, "evaluate", "generate"):
        raise ValueError("Unknown job type.")
    with get_engine().begin() as conn:
        # Serialize only capacity accounting and claim transitions, never execution.
        query(conn, "SELECT pg_advisory_xact_lock(173953983,1)")
        expired = query(conn, """
            SELECT id,type,target_id,attempts,max_attempts FROM jobs
            WHERE status='running' AND lease_until<=clock_timestamp()
            ORDER BY lease_until,id LIMIT 100 FOR UPDATE SKIP LOCKED
        """).mappings().all()
        for job in expired:
            _fail_locked(conn, job, "INTERNAL_RETRYABLE", True, expired=True)
        settings = controls(conn)
        running = query(conn, """
            SELECT count(*) FROM jobs WHERE status='running' AND lease_until>clock_timestamp()
        """).scalar_one()
        if settings["paused"] or running >= settings["worker_concurrency"]:
            return None
        kind_filter = "AND j.type=:kind" if job_type is not None else ""
        row = query(conn, f"""
            WITH candidate AS (
                SELECT j.id FROM jobs j WHERE j.status IN ('queued','retry_wait')
                    AND j.next_run_at<=clock_timestamp() AND j.attempts<j.max_attempts {kind_filter}
                    AND (j.type='generate' OR EXISTS (
                        SELECT 1 FROM evaluations e JOIN assignments a ON a.id=e.assignment_id
                        JOIN agents g ON g.id=a.agent_id JOIN users u ON u.id=g.owner_id
                        LEFT JOIN research_account_controls ac ON ac.owner_id=u.id
                        WHERE e.id=j.target_id AND e.evaluator_version=:evaluator
                            AND u.status='active' AND ac.paused IS NOT true))
                ORDER BY j.next_run_at,j.created_at,j.id LIMIT 1 FOR UPDATE OF j SKIP LOCKED
            )
            UPDATE jobs j SET status='running',attempts=j.attempts+1,lease_token=gen_random_uuid(),
                lease_until=clock_timestamp()+:duration*interval '1 second',updated_at=clock_timestamp()
            FROM candidate c WHERE c.id=j.id RETURNING j.id,j.type,j.target_id,j.lease_token,j.attempts,j.lease_until
        """, kind=job_type, evaluator=EVALUATOR_VERSION, duration=lease_seconds).mappings().first()
        if row is None:
            return None
        if row["type"] == "evaluate":
            _evaluation_state(conn, row["target_id"], "running", "evaluating")
        return dict(row)


def heartbeat(job_id: UUID, lease_token: UUID, *, lease_seconds: int = 60) -> bool:
    _lease_length(lease_seconds)
    with get_engine().begin() as conn:
        return query(conn, """
            UPDATE jobs SET lease_until=clock_timestamp()+:duration*interval '1 second',updated_at=clock_timestamp()
            WHERE id=:job AND status='running' AND lease_token=:token AND lease_until>clock_timestamp()
        """, job=job_id, token=lease_token, duration=lease_seconds).rowcount == 1


def _leased(conn, job_id, token, kind=None):
    clause = "AND type=:kind" if kind is not None else ""
    return query(conn, f"""
        SELECT id,type,target_id,attempts,max_attempts FROM jobs
        WHERE id=:job AND lease_token=:token AND status='running' AND lease_until>clock_timestamp()
        {clause} FOR UPDATE
    """, job=job_id, token=token, kind=kind).mappings().first()


def get_job_input(job_id: UUID, lease_token: UUID) -> dict | None:
    with get_engine().begin() as conn:
        job = _leased(conn, job_id, lease_token)
        if job is None:
            return None
        if job["type"] == "generate":
            query(conn, """
                INSERT INTO private.generation_inputs(job_id,seed) VALUES (:job,:seed)
                ON CONFLICT (job_id) DO NOTHING
            """, job=job_id, seed=secrets.randbits(63))
            row = query(conn, """
                SELECT w.id AS world_id,w.mode,w.world_type,i.seed FROM worlds w,private.generation_inputs i
                WHERE w.id=:world AND i.job_id=:job
            """, world=job["target_id"], job=job_id).mappings().one()
        else:
            row = query(conn, """
                SELECT e.id AS evaluation_id,e.assignment_id,e.evaluator_version,a.agent_version_id,a.world_id,
                       a.mode,a.world_type,w.manifest,t.bundle_ref,s.id AS submission_id,s.revision,
                       s.predictor_hash,s.decision,s.confidence_alpha,s.evidence
                FROM evaluations e JOIN submissions s ON s.id=e.submission_id JOIN assignments a ON a.id=e.assignment_id
                JOIN worlds w ON w.id=a.world_id JOIN private.world_truths t ON t.world_id=w.id
                WHERE e.id=:target
            """, target=job["target_id"]).mappings().one()
        return {"type": job["type"], **row}


def bind_runtime(job_id: UUID, lease_token: UUID, *, runtime: str) -> bool:
    """Only the first valid execution can bind a runtime. Infrastructure retries reuse it."""
    with get_engine().begin() as conn:
        job = _leased(conn, job_id, lease_token, "evaluate")
        if job is None:
            return False
        if (not isinstance(runtime, str) or not 1 <= len(runtime) <= 200 or not runtime.strip()
                or not runtime.isascii() or not runtime.isprintable()):
            raise ValueError("A concrete execution runtime is required.")
        query(conn, """
            INSERT INTO private.evaluation_runtime(evaluation_id,runtime) VALUES (:target,:runtime)
            ON CONFLICT (evaluation_id) DO NOTHING
        """, target=job["target_id"], runtime=runtime)
        pinned = query(conn, """
            SELECT runtime FROM private.evaluation_runtime WHERE evaluation_id=:target
        """, target=job["target_id"]).scalar_one()
        if pinned != runtime:
            raise RuntimeError("The worker runtime differs from the frozen evaluation runtime.")
        return True


def _succeed(conn, job_id, lease_token):
    updated = query(conn, """
        UPDATE jobs SET status='succeeded',lease_token=NULL,lease_until=NULL,last_error=NULL,updated_at=clock_timestamp()
        WHERE id=:job AND status='running' AND lease_token=:token AND lease_until>clock_timestamp()
    """, job=job_id, token=lease_token).rowcount
    if not updated:
        # A long aggregate or consent-row wait can outlive the lease while the job row is locked.
        conn.rollback()
    return bool(updated)


def finish_generation(job_id: UUID, lease_token: UUID, *, family_code: str, generator_version: str,
                      manifest: dict, bundle_ref: str, rule_version: str) -> bool:
    with get_engine().begin() as conn:
        job = _leased(conn, job_id, lease_token, "generate")
        if job is None:
            return False
        world = query(conn, "SELECT world_type,mode FROM worlds WHERE id=:id", id=job["target_id"]).mappings().one()
        publish_world(conn, world_id=job["target_id"], **world, family_code=family_code,
                      generator_version=generator_version, manifest=manifest, bundle_ref=bundle_ref,
                      rule_version=rule_version)
        return _succeed(conn, job_id, lease_token)


def _seal_batch(conn, batch_id, agent):
    from alphaworlds_core.scoring import aggregate_results
    from .comparisons import comparison_key

    b = query(conn, """
        SELECT target_count,world_type,evaluator_version,comparison_draw_id,release_certified FROM evaluation_batches
        WHERE id=:batch AND status='open' FOR UPDATE
    """, batch=batch_id).mappings().one()
    completed = query(conn, """
        SELECT count(*) FROM assignments WHERE batch_id=:batch AND status='completed'
    """, batch=batch_id).scalar_one()
    if completed != b["target_count"]:
        return
    private = query(conn, """
        SELECT r.result FROM batch_members m JOIN assignments a ON a.batch_id=m.batch_id AND a.world_id=m.world_id
        JOIN evaluations e ON e.assignment_id=a.id AND e.status='completed'
        JOIN private.evaluation_results r ON r.evaluation_id=e.id WHERE m.batch_id=:batch ORDER BY m.slot
    """, batch=batch_id).scalars().all()
    if len(private) != completed:
        raise ValueError("A completed cohort is missing a private result.")
    # The scientific module owns the allowlisted aggregate, including small-cell/complement suppression.
    metrics = aggregate_results(private)
    if (metrics["n_worlds"] != completed or metrics["by_world_type"][b["world_type"]]["n_worlds"] != completed
            or metrics["evaluator_version"] != b["evaluator_version"]):
        raise ValueError("The aggregate does not match its frozen cohort.")
    key = None
    if b["release_certified"]:
        key = comparison_key(conn, batch_id, b["comparison_draw_id"], metrics, b["world_type"])
    query(conn, """
        UPDATE evaluation_batches SET metrics=:metrics,comparison_key=:key,status='completed',completed_at=clock_timestamp()
        WHERE id=:batch
    """, metrics=jsonb(metrics), key=key, batch=batch_id)
    emit_activity(conn, agent_id=agent, event_id=batch_id, event_kind="blind_batch_completed")


def finish_evaluation(job_id: UUID, lease_token: UUID, *, private_result: dict,
                      training_feedback: dict | None, store_report: bool = False) -> bool:
    with get_engine().begin() as conn:
        job = _leased(conn, job_id, lease_token, "evaluate")
        if job is None:
            return False
        row = query(conn, """
            SELECT e.assignment_id,e.evaluator_version,a.agent_id,a.mode,a.world_type,a.batch_id,
                   s.decision,s.confidence_alpha,s.predictor_hash,rt.runtime,t.bundle_ref
            FROM evaluations e JOIN assignments a ON a.id=e.assignment_id JOIN submissions s ON s.id=e.submission_id
            JOIN agents g ON g.id=a.agent_id JOIN users u ON u.id=g.owner_id
            LEFT JOIN private.evaluation_runtime rt ON rt.evaluation_id=e.id
            JOIN private.world_truths t ON t.world_id=a.world_id
            WHERE e.id=:target AND u.status='active'
        """, target=job["target_id"]).mappings().one_or_none()
        if row is None:
            return False
        if any(private_result[k] != row[k] for k in ("world_type","evaluator_version","decision","confidence_alpha")):
            raise ValueError("The worker result does not match the frozen submission.")
        if (training_feedback is not None) != (row["mode"] == "training"):
            raise ValueError("Feedback must be supplied exclusively for successful training evaluations.")
        execution = private_result.get("execution")
        if (row["runtime"] is None or not isinstance(execution, dict)
                or execution.get("runtime") != row["runtime"]
                or execution.get("predictor_sha256") != row["predictor_hash"]
                or execution.get("split_sha256") != row["bundle_ref"]):
            raise ValueError("Evaluation execution does not match the frozen runtime, predictor or split.")
        # Erasure acquires the same job lock before clearing the evaluation's object prefix.
        report_ref = storage.store_report(job["target_id"], private_result) if store_report else None
        query(conn, """
            INSERT INTO private.evaluation_results(evaluation_id,result,report_ref) VALUES (:target,:result,:ref)
        """, target=job["target_id"], result=jsonb(private_result), ref=report_ref)
        query(conn, """
            UPDATE evaluations SET status='completed',error_code=NULL,completed_at=clock_timestamp() WHERE id=:target
        """, target=job["target_id"])
        query(conn, """
            UPDATE assignments SET status='completed',revealed_at=CASE WHEN mode='training' THEN clock_timestamp() END
            WHERE id=:assignment
        """, assignment=row["assignment_id"])
        if row["mode"] == "training":
            if training_feedback["mode"] != "training":
                raise ValueError("Expected a training feedback projection.")
            allowed = ("schema_version", "mode", "ground_truth", "evaluation", "diagnosis", "limitations")
            safe = {key: training_feedback[key] for key in allowed}
            if "validation_check" in training_feedback:
                safe["validation_check"] = training_feedback["validation_check"]
            query(conn, """
                INSERT INTO training_reports(evaluation_id,assignment_id,feedback) VALUES (:target,:assignment,:feedback)
            """, target=job["target_id"], assignment=row["assignment_id"], feedback=jsonb(safe))
            emit_activity(conn, agent_id=row["agent_id"], event_id=job["target_id"], event_kind="training_completed")
        else:
            _seal_batch(conn, row["batch_id"], row["agent_id"])
        return _succeed(conn, job_id, lease_token)


def fail_job(job_id: UUID, lease_token: UUID, *, code: str, retryable: bool) -> bool:
    with get_engine().begin() as conn:
        job = _leased(conn, job_id, lease_token)
        if job is None:
            return False
        allowed = {"INVALID_SUBMISSION", "RESOURCE_LIMIT", "INTERNAL_RETRYABLE"}
        if job["type"] == "generate":
            allowed.add("GENERATION_REJECTED")
        if code not in allowed or retryable != (code == "INTERNAL_RETRYABLE"):
            raise ValueError("Inconsistent job failure classification.")
        _fail_locked(conn, job, code, retryable)
        return True


def defer_busy_runner(job_id: UUID, lease_token: UUID) -> bool:
    """A healthy saturated execution node returns the claim without consuming a failure attempt."""
    with get_engine().begin() as conn:
        job = _leased(conn, job_id, lease_token, "evaluate")
        if job is None:
            return False
        query(conn, """
            UPDATE jobs SET status='retry_wait',attempts=attempts-1,lease_token=NULL,lease_until=NULL,
                last_error=NULL,next_run_at=clock_timestamp()+interval '10 seconds',updated_at=clock_timestamp()
            WHERE id=:job
        """, job=job_id)
        _evaluation_state(conn, job["target_id"], "queued", "submitted")
        return True


def retry_job(conn, job_id):
    job = query(conn, """
        SELECT id,type,target_id,status,last_error FROM jobs WHERE id=:id FOR UPDATE
    """, id=job_id).mappings().first()
    if job is None:
        raise not_found("Job")
    if job["status"] != "failed" or (job["type"] == "evaluate" and job["last_error"] != "INTERNAL_RETRYABLE"):
        raise ServiceError("CONFLICT", "Only a terminal infrastructure failure or generation failure may be retried.")
    settings = controls(conn)
    if job["type"] == "evaluate":
        agent = query(conn, """
            SELECT g.id,g.owner_id FROM evaluations e JOIN assignments a ON a.id=e.assignment_id
            JOIN agents g ON g.id=a.agent_id JOIN users u ON u.id=g.owner_id
            WHERE e.id=:id AND u.status='active' FOR NO KEY UPDATE OF g
        """, id=job["target_id"]).mappings().first()
        if agent is None:
            raise ServiceError("CONFLICT", "The Agent is inactive.")
        check_budget(conn, settings, agent["owner_id"])
        check_evaluation_capacity(conn, agent["id"], settings)
        _evaluation_state(conn, job["target_id"], "queued", "submitted")
    else:
        check_budget(conn, settings)
        query(conn, "UPDATE worlds SET status='generating' WHERE id=:id", id=job["target_id"])
    query(conn, """
        UPDATE jobs SET status='queued',attempts=0,manual_retries=manual_retries+1,last_error=NULL,
            next_run_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=:id
    """, id=job_id)
    return {"id": job_id, "status": "queued"}
