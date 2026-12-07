"""Owner-scoped read models. Only finalized training projections and cohort aggregates are readable."""

from .errors import ServiceError
from .research_sql import not_found, owned_version, query


def assignment(conn, agent_id, assignment_id):
    row = query(conn, """
        SELECT a.id AS assignment_id,a.world_id,a.agent_version_id,a.world_type,a.mode,
               a.status,a.batch_id,a.revealed_at,a.created_at,a.evaluator_version,w.manifest
        FROM assignments a JOIN worlds w ON w.id=a.world_id
        WHERE a.agent_id=:agent AND a.id=:assignment
    """, agent=agent_id, assignment=assignment_id).mappings().first()
    if row is None:
        raise not_found("Assignment")
    return dict(row)


def feedback(conn, agent_id, assignment_id):
    a = assignment(conn, agent_id, assignment_id)
    if a["mode"] == "blind":
        raise ServiceError("TRUTH_UNAVAILABLE", "Ground truth is never disclosed for blind assignments.")
    if a["revealed_at"] is None:
        raise ServiceError("NOT_READY", "Training feedback requires a successful evaluation.",
                           retryable=True, retry_after_seconds=10)
    result = query(conn, """
        SELECT feedback FROM training_reports WHERE assignment_id=:assignment
    """, assignment=assignment_id).scalar_one()
    return {**result, "assignment_id": assignment_id}


def _batches(conn, agent_id, batch_ids):
    if not batch_ids:
        return []
    rows = query(conn, """
        SELECT b.id AS batch_id,b.agent_version_id,b.world_type,b.evaluator_version,b.target_count,
               b.status,b.metrics,b.created_at,b.completed_at,b.comparison_key,
               (SELECT count(*) FROM assignments a WHERE a.batch_id=b.id AND a.status='completed') AS completed_count
        FROM evaluation_batches b WHERE b.id=ANY(CAST(:ids AS uuid[])) AND b.agent_id=:agent
        ORDER BY b.created_at DESC,b.id DESC
    """, agent=agent_id, ids=batch_ids).mappings()
    results = []
    for row in rows:
        item = dict(row)
        if item["metrics"] == {"unavailable_reason": "historical_disclosure_policy"}:
            item["metrics"] = None
            item["metrics_unavailable_reason"] = "historical_disclosure_policy"
            item["comparison_key"] = None
        item["progress"] = row["completed_count"] / row["target_count"]
        if row["status"] == "open":
            item["retry_after_seconds"] = 10
        results.append(item)
    return results


def batch(conn, agent_id, batch_id):
    rows = _batches(conn, agent_id, [batch_id])
    if not rows:
        raise not_found("Evaluation batch")
    return rows[0]


def cohorts(conn, agent_id, version_id, cursor, limit):
    filters, params = ["r.agent_id=:agent"], {"agent": agent_id}
    if version_id is not None:
        params["version"] = owned_version(conn, agent_id, version_id)
        filters.append("r.agent_version_id=:version")
    rows, more = page(conn, "evaluation_batches", filters, params, cursor=cursor, limit=limit, columns="r.id")
    items = _batches(conn, agent_id, [r["id"] for r in rows])
    # Curve points span every assignment and cohort page. Read only certified, already released cells.
    points = [] if version_id is not None else query(conn, """
        SELECT b.agent_version_id,b.world_type,b.evaluator_version,
               b.comparison_key,b.metrics->>'calibration_version' AS calibration_version,b.target_count,
               b.metrics->'by_world_type'->(b.world_type)->'metrics'->(
                   CASE b.world_type WHEN 'controlled' THEN 'recovery_pearson' ELSE 'injected_recovery_pearson' END
               ) AS recovery
        FROM evaluation_batches b JOIN agent_versions v ON v.id=b.agent_version_id
        WHERE b.agent_id=:agent AND b.release_certified AND b.status='completed' AND b.comparison_key IS NOT NULL
            AND NOT (b.metrics ? 'unavailable_reason')
        ORDER BY v.created_at,v.id
    """, agent=agent_id).mappings().all()
    return {"items": items, "next_cursor": rows[-1]["id"] if more else None, "points": [dict(p) for p in points]}


def evaluation(conn, agent_id, evaluation_id):
    row = query(conn, """
        SELECT e.id AS evaluation_id,e.status,e.error_code,e.evaluator_version,a.batch_id,a.mode,
               tr.feedback->'evaluation' AS metrics
        FROM evaluations e JOIN assignments a ON a.id=e.assignment_id
        LEFT JOIN training_reports tr ON tr.evaluation_id=e.id AND e.status='completed' AND a.mode='training'
        WHERE e.id=:evaluation AND a.agent_id=:agent
    """, evaluation=evaluation_id, agent=agent_id).mappings().first()
    if row is None:
        raise not_found("Evaluation")
    result = dict(row)
    error = result.pop("error_code")
    result["progress"] = 1 if row["status"] == "completed" else 0
    if error:
        result["error"] = {"code": error, "retryable": error == "INTERNAL_RETRYABLE",
                           "message": {"INVALID_SUBMISSION": "The submitted predictor was invalid.",
                                       "RESOURCE_LIMIT": "The submitted predictor reached an execution limit.",
                                       "INTERNAL_RETRYABLE": "An infrastructure failure interrupted this evaluation."}[error]}
    if row["status"] in ("queued", "running", "retry_wait"):
        result["retry_after_seconds"] = 10
    return result


def page(conn, table, filters, params, *, cursor, limit, columns, joins="", alias="r"):
    # SQL fragments here come exclusively from the three trusted read models.
    conditions = " AND ".join(filters) or "TRUE"
    if cursor is not None:
        anchor = query(conn, f"""
            SELECT {alias}.created_at FROM {table} {alias}
            WHERE {conditions} AND {alias}.id=:cursor
        """, **params, cursor=cursor).scalar()
        if anchor is None:
            raise ServiceError("VALIDATION_ERROR", "The cursor does not belong to this result set.")
        conditions += f" AND ({alias}.created_at,{alias}.id)<(:anchor,:cursor)"
        params = {**params, "anchor": anchor, "cursor": cursor}
    rows = query(conn, f"""
        SELECT {columns} FROM {table} {alias} {joins} WHERE {conditions}
        ORDER BY {alias}.created_at DESC,{alias}.id DESC LIMIT :page_size
    """, **params, page_size=limit + 1).mappings().all()
    return [dict(row) for row in rows[:limit]], len(rows) > limit


def history(conn, agent_id, args):
    params = {"agent": agent_id}
    filters = ["a.agent_id=:agent"]
    if args.mode is not None:
        params["mode"] = args.mode
        filters.append("a.mode=:mode")
    if args.agent_version_id is not None:
        params["version"] = owned_version(conn, agent_id, args.agent_version_id)
        filters.append("a.agent_version_id=:version")
    rows, more = page(
        conn, "assignments", filters, params, alias="a", cursor=args.cursor, limit=args.limit,
        columns="""a.id AS assignment_id,a.world_id,a.mode,a.world_type,a.agent_version_id,
                   a.batch_id,a.status,a.created_at,a.revealed_at,a.evaluator_version,
                   latest.id AS evaluation_id,tr.feedback->'evaluation' AS metrics""",
        joins="""LEFT JOIN LATERAL (
                     SELECT e.id FROM submissions s JOIN evaluations e ON e.submission_id=s.id
                     WHERE s.assignment_id=a.id ORDER BY s.revision DESC LIMIT 1
                 ) latest ON true LEFT JOIN training_reports tr ON tr.evaluation_id=latest.id AND a.mode='training'""",
    )
    batches = _batches(conn, agent_id, list({r["batch_id"] for r in rows if r["batch_id"]}))
    # Include versions referenced on this page and recent versions that have no assignments yet.
    version_ids = list({r["agent_version_id"] for r in rows})
    versions = query(conn, """
        SELECT v.id,v.parent_id,v.base_model,v.runtime,v.config_hash,v.change_summary,v.created_at
        FROM agent_versions v WHERE v.agent_id=:agent AND (
            v.id=ANY(CAST(:ids AS uuid[])) OR v.id IN (
                SELECT id FROM agent_versions WHERE agent_id=:agent
                ORDER BY created_at DESC,id DESC LIMIT :limit))
        ORDER BY v.created_at DESC,v.id DESC
    """, agent=agent_id, ids=version_ids, limit=args.limit).mappings().all()
    return {
        "assignments": rows, "batches": batches, "versions": [dict(r) for r in versions],
        "metrics": [{"batch_id": b["batch_id"], "metrics": b["metrics"]} for b in batches if b["metrics"] is not None],
        "next_cursor": rows[-1]["assignment_id"] if more else None,
    }


def report(conn, agent_id, assignment_id):
    item = assignment(conn, agent_id, assignment_id)
    del item["manifest"]
    revisions = query(conn, """
        SELECT s.id AS submission_id,s.revision,s.decision,s.confidence_alpha,s.evidence,
               s.predictor_hash,s.created_at,e.id AS evaluation_id,e.status,e.error_code
        FROM submissions s JOIN evaluations e ON e.submission_id=s.id
        WHERE s.assignment_id=:assignment ORDER BY s.revision DESC
    """, assignment=assignment_id).mappings().all()
    item["submissions"] = [dict(r) for r in revisions]
    item["evaluation_id"] = revisions[0]["evaluation_id"] if revisions else None
    item["feedback"] = feedback(conn, agent_id, assignment_id) if item["revealed_at"] is not None else None
    item["metrics"] = item["feedback"]["evaluation"] if item["feedback"] else None
    return item


def worlds(conn, *, world_type, mode, cursor, limit):
    where = ["r.status='ready'"]
    params = {}
    for key, value in (("world_type", world_type), ("mode", mode)):
        if value is not None:
            where.append(f"r.{key}=:{key}")
            params[key] = value
    rows, more = page(conn, "worlds", where, params, cursor=cursor, limit=limit,
                      columns="r.id,r.world_type,r.mode,r.status,r.manifest,r.created_at")
    return {"items": rows, "next_cursor": rows[-1]["id"] if more else None}
