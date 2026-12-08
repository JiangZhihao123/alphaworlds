"""Authenticated research business operations, shared by Remote MCP and owner read models."""

import os
from hashlib import sha256
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from alphaworlds_core.predictor import validate_expression
from alphaworlds_core.scoring_contracts import EVALUATOR_VERSION, InvalidSubmission

from . import research_reads as reads
from . import storage
from .db import get_engine
from .errors import ServiceError
from .identity import emit_activity
from .research_models import TOOL_MODELS, canonical_json
from .research_sql import (
    check_budget, check_evaluation_capacity, consume_rate, controls, jsonb, lock_predictor, no_world,
    owned_agent, owned_version, query,
)
from .research_web import router

__all__ = ["call_tool", "router"]


def _served_evaluators():
    draining = os.getenv("AW_DRAIN_EVALUATOR_VERSIONS", "").split(",")
    return [EVALUATOR_VERSION, *(version.strip() for version in draining if version.strip())]


def _blind_member(conn, agent_id, owner_id, version, world_type, count):
    keys = dict(agent=agent_id, owner=owner_id, version=version, world_type=world_type, evaluator=EVALUATOR_VERSION)
    batch = query(conn, """
        SELECT id,evaluator_version FROM evaluation_batches WHERE agent_id=:agent AND agent_version_id=:version
        AND world_type=:world_type AND evaluator_version=ANY(CAST(:served AS text[])) AND status='open'
        ORDER BY created_at,id LIMIT 1
    """, **keys, served=_served_evaluators()).one_or_none()
    if batch is None:
        # The first eligible draw per version is fixed before any submissions. Further cohorts use ordinary stock.
        # Different Agents of this owner can race for the last full cohort. Other
        # owners may enroll the same worlds concurrently, including the same draw.
        query(conn, "SELECT pg_advisory_xact_lock(173953985,hashtext(:owner))", owner=str(owner_id))
        draw = query(conn, """
            SELECT d.id FROM comparison_draws d WHERE NOT d.consumed AND d.world_type=:world_type
            AND d.evaluator_version=:evaluator AND d.target_count=:count AND NOT EXISTS (
                SELECT 1 FROM evaluation_batches b WHERE b.agent_id=:agent AND b.agent_version_id=:version
                AND b.world_type=:world_type AND b.evaluator_version=:evaluator AND b.comparison_draw_id IS NOT NULL
            ) AND EXISTS (
                SELECT 1 FROM worlds w JOIN world_families f ON f.id=w.family_id
                LEFT JOIN blind_world_reservations seen ON seen.world_id=w.id AND seen.owner_id=:owner
                WHERE w.comparison_draw_id=d.id
                HAVING count(*)=:count AND bool_and(seen.world_id IS NULL AND NOT w.blind_reserved
                    AND w.status='ready' AND f.enabled AND w.rule_version=:evaluator AND w.world_type=:world_type)
            ) ORDER BY d.id LIMIT 1
        """, **keys, count=count).scalar()
        stock = "w.comparison_draw_id IS NULL" if draw is None else "w.comparison_draw_id=:draw"
        candidates = query(conn, f"""
            SELECT w.id FROM worlds w JOIN world_families f ON f.id=w.family_id
            WHERE w.status='ready' AND w.mode='blind' AND w.world_type=:world_type
                AND w.rule_version=:evaluator AND f.enabled AND NOT w.blind_reserved AND {stock}
                AND NOT EXISTS (SELECT 1 FROM blind_world_reservations seen
                                WHERE seen.owner_id=:owner AND seen.world_id=w.id)
            ORDER BY random() LIMIT :count
        """, **keys, count=count, draw=draw).scalars().all()
        if len(candidates) != count:
            raise no_world()
        batch = query(conn, """
            INSERT INTO evaluation_batches(agent_id,agent_version_id,world_type,evaluator_version,target_count,comparison_draw_id)
            VALUES (:agent,:version,:world_type,:evaluator,:count,:draw) RETURNING id,evaluator_version
        """, **keys, count=count, draw=draw).one()
        query(conn, """
            INSERT INTO batch_members(batch_id,agent_id,world_id,slot)
            SELECT :batch,:agent,u.id,u.slot FROM unnest(CAST(:members AS uuid[]))
                WITH ORDINALITY AS u(id,slot)
        """, batch=batch.id, agent=agent_id, members=candidates)
    member = query(conn, """
        SELECT m.world_id,w.status,f.enabled FROM batch_members m
        JOIN worlds w ON w.id=m.world_id JOIN world_families f ON f.id=w.family_id
        WHERE m.batch_id=:batch
        AND NOT EXISTS (SELECT 1 FROM assignments a WHERE a.batch_id=m.batch_id AND a.world_id=m.world_id)
        ORDER BY m.slot LIMIT 1
    """, batch=batch.id).mappings().first()
    if member is None:
        raise ServiceError("NOT_READY", "Finish the current blind cohort before starting another.",
                           retryable=True, retry_after_seconds=10)
    if member["status"] != "ready" or not member["enabled"]:
        raise ServiceError("NO_WORLD_AVAILABLE", "A world reserved for this cohort was withdrawn.",
                           retryable=True, retry_after_seconds=30)
    return member["world_id"], batch.id, batch.evaluator_version


def _get_world(conn, agent, args, settings):
    if args.assignment_id is not None:
        item = reads.assignment(conn, agent["id"], args.assignment_id)
        if (args.mode != item["mode"] or
                (args.world_type is not None and args.world_type != item["world_type"]) or
                (args.agent_version_id is not None and args.agent_version_id != item["agent_version_id"])):
            raise ServiceError("CONFLICT", "Recovery parameters do not match the assigned world.")
        return {"assignment_id": args.assignment_id}
    check_budget(conn, settings, agent["owner_id"])
    version = owned_version(conn, agent["id"], args.agent_version_id or agent["current_version_id"])
    world_type = args.world_type or "controlled"
    batch_id = None
    evaluator = EVALUATOR_VERSION
    if args.mode == "blind":
        world_id, batch_id, evaluator = _blind_member(conn, agent["id"], agent["owner_id"], version, world_type, settings["cohort_size"])
    else:
        candidate = query(conn, """
            SELECT w.id,w.world_type FROM worlds w JOIN world_families f ON f.id=w.family_id
            WHERE w.status='ready' AND w.mode='training'
                AND w.rule_version=:evaluator AND f.enabled
                AND NOT EXISTS (SELECT 1 FROM assignments a WHERE a.agent_id=:agent AND a.world_id=w.id)
            ORDER BY (w.world_type=:world_type) DESC,w.id LIMIT 1
        """, world_type=world_type, evaluator=EVALUATOR_VERSION, agent=agent["id"]).one_or_none()
        if candidate is None:
            raise ServiceError("NO_WORLD_AVAILABLE", "No unseen training world is ready. "
                               "Check research history for unfinished training and resume by assignment_id.",
                               retryable=True, retry_after_seconds=30)
        if args.world_type is not None and candidate.world_type != args.world_type:
            raise ServiceError("NO_WORLD_AVAILABLE", f"No unseen {world_type} training world is ready. "
                               f"Request world_type={candidate.world_type} with a new request_id if the user "
                               "is open to either training domain.", retryable=True, retry_after_seconds=30)
        world_id, world_type = candidate
    assignment_id = query(conn, """
        INSERT INTO assignments(agent_id,agent_version_id,world_id,mode,world_type,evaluator_version,batch_id)
        VALUES (:agent,:version,:world,:mode,:world_type,:evaluator,:batch) RETURNING id
    """, agent=agent["id"], version=version, world=world_id, mode=args.mode, world_type=world_type,
          evaluator=evaluator, batch=batch_id).scalar_one()
    return {"assignment_id": assignment_id}


def _submit(conn, agent, args, settings):
    item = reads.assignment(conn, agent["id"], args.assignment_id)
    if args.agent_version_id != item["agent_version_id"]:
        raise ServiceError("CONFLICT", "The version must match the frozen assignment.")
    if item["status"] not in ("assigned", "invalid"):
        raise ServiceError("CONFLICT", "This assignment cannot accept a new revision.")
    if item["evaluator_version"] not in _served_evaluators():
        raise ServiceError("CONFLICT", "This evaluator has retired. Request a fresh world to submit new research.")
    check_budget(conn, settings, agent["owner_id"])
    check_evaluation_capacity(conn, agent["id"], settings)
    checksum = None
    if args.predictor is not None:
        if args.predictor.kind == "expression":
            try:
                validate_expression(args.predictor.expression)
            except InvalidSubmission as exc:
                raise ServiceError("INVALID_SUBMISSION", f"Fix the expression and submit again: {exc}.") from None
        body = canonical_json(args.predictor.model_dump(mode="json"))
        checksum = sha256(body).hexdigest()
        lock_predictor(conn, checksum)
        if storage.save_predictor(body) != checksum:
            raise ServiceError("INTERNAL_RETRYABLE", "The stored predictor failed verification.",
                               retryable=True, retry_after_seconds=10)
    submission = query(conn, """
        INSERT INTO submissions(assignment_id,revision,decision,confidence_alpha,predictor_hash,evidence,request_id)
        SELECT :assignment,coalesce(max(revision),0)+1,:decision,:confidence,:hash,:evidence,:key
        FROM submissions WHERE assignment_id=:assignment RETURNING id
    """, assignment=args.assignment_id, decision=args.decision, confidence=args.confidence_alpha,
          hash=checksum, evidence=jsonb(args.evidence), key=args.request_id).scalar_one()
    evaluation = query(conn, """
        INSERT INTO evaluations(submission_id,assignment_id,mode,evaluator_version)
        VALUES (:submission,:assignment,:mode,:evaluator) RETURNING id
    """, submission=submission, assignment=args.assignment_id, mode=item["mode"],
          evaluator=item["evaluator_version"]).scalar_one()
    query(conn, "INSERT INTO jobs(type,target_id) VALUES ('evaluate',:id)", id=evaluation)
    query(conn, "UPDATE assignments SET status='submitted' WHERE id=:id", id=args.assignment_id)
    return {"submission_id": submission, "evaluation_id": evaluation, "status": "queued"}


def _evolve(conn, agent, args, settings):
    parent = owned_version(conn, agent["id"], args.parent_version_id or agent["current_version_id"])
    row = query(conn, """
        INSERT INTO agent_versions(agent_id,parent_id,base_model,runtime,config_hash,change_summary)
        VALUES (:agent,:parent,:model,:runtime,:hash,:summary) RETURNING id AS agent_version_id,created_at
    """, agent=agent["id"], parent=parent, model=args.base_model, runtime=args.runtime,
          hash=args.config_hash, summary=args.change_summary).mappings().one()
    query(conn, "UPDATE agents SET current_version_id=:version,updated_at=now() WHERE id=:agent",
          version=row["agent_version_id"], agent=agent["id"])
    emit_activity(conn, agent_id=agent["id"], event_id=row["agent_version_id"], event_kind="version_recorded")
    return dict(row)


_MUTATIONS = {"get_world": _get_world, "submit_discovery": _submit, "record_evolution": _evolve}


def _mutate(conn, name, agent, args, settings):
    args_json = args.model_dump(mode="json", exclude={"request_id"})
    fingerprint = sha256(canonical_json(args_json)).digest()
    previous = query(conn, """
        SELECT payload_hash,result FROM idempotency_keys WHERE agent_id=:agent AND tool=:tool AND key=:key
    """, agent=agent["id"], tool=name, key=args.request_id).mappings().first()
    if previous is not None:
        if previous["payload_hash"] != fingerprint:
            raise ServiceError("CONFLICT", "This request ID was already used with different arguments.")
        return previous["result"]
    result = jsonable_encoder(_MUTATIONS[name](conn, agent, args, settings))
    query(conn, """
        INSERT INTO idempotency_keys(agent_id,tool,key,payload_hash,result)
        VALUES (:agent,:tool,:key,:hash,:result)
    """, agent=agent["id"], tool=name, key=args.request_id, hash=fingerprint, result=jsonb(result))
    return result


def call_tool(agent_id: UUID, name: str, args: dict) -> dict:
    try:
        return _call(agent_id, name, args)
    except (SQLAlchemyError, OSError, BotoCoreError, ClientError) as exc:
        raise ServiceError("INTERNAL_RETRYABLE", "A research dependency is unavailable.",
                           retryable=True, retry_after_seconds=10) from exc


def _call(agent_id, name, args):
    model = TOOL_MODELS.get(name)
    if model is None:
        raise ServiceError("VALIDATION_ERROR", "Unknown research tool.")
    try:
        params = model.model_validate(args)
    except (ValidationError, ValueError, RecursionError):
        raise ServiceError("VALIDATION_ERROR", "Invalid research tool arguments.") from None
    engine = get_engine()
    # Failed work and conflicting requests still consume the authenticated caller's minute budget.
    with engine.begin() as conn:
        owned_agent(conn, agent_id)
        consume_rate(conn, agent_id, controls(conn)["requests_per_minute"])
    with engine.begin() as conn:
        agent = owned_agent(conn, agent_id, lock=name in _MUTATIONS)
        if name in _MUTATIONS:
            result = _mutate(conn, name, agent, params, controls(conn))
            if name == "get_world":
                result = reads.assignment(conn, agent_id, result["assignment_id"])
        elif name == "get_world_schema":
            manifest = reads.assignment(conn, agent_id, params.assignment_id)["manifest"]
            result = {k: manifest[k] for k in
                      ("schema_version", "columns", "temporal_rules", "predictor_contract", "evaluation_rules")}
        elif name == "get_evaluation":
            result = (reads.batch(conn, agent_id, params.batch_id) if params.batch_id else
                      reads.evaluation(conn, agent_id, params.evaluation_id))
        elif name == "get_feedback":
            result = reads.feedback(conn, agent_id, params.assignment_id)
        else:
            result = reads.history(conn, agent_id, params)
    if name == "get_world":
        result["download_url"], result["expires_at"] = storage.sign_observation(result["world_id"])
    return jsonable_encoder(result)
