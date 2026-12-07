"""Small PostgreSQL query and public projection helpers shared by the research surfaces."""

from uuid import UUID

from psycopg.types.json import Jsonb
from sqlalchemy import Connection, text

from .errors import ServiceError
from .research_models import canonical_json
from .storage import observable


def query(conn: Connection, statement: str, **params):
    return conn.execute(text(statement), params)


def lock_artifact_digest(conn: Connection, checksum: str) -> None:
    # Upload and deletion serialize on the content address, including across different accounts.
    # The first 64 bits preserve the order of sorted digests when locking multiple predictors.
    query(conn, "SELECT pg_advisory_xact_lock(:key)", key=int(checksum[:16], 16) - 2**63)


# Preserve the erasure and submission contract. Calibration uses the same digest lock space.
lock_predictor = lock_artifact_digest


def lock_offline_world(conn: Connection, world_id) -> None:
    # Separate two-integer advisory namespace from predictor/calibration digests and the queue.
    query(conn, "SELECT pg_advisory_xact_lock(173953984, hashtext(:id))", id=str(world_id))


def jsonb(value):
    return Jsonb(value, dumps=canonical_json)


def public_manifest(source: dict) -> dict:
    """Project known metadata at publication, including nested structures and attribution."""
    fields = ("schema_version", "world_id", "mode", "world_type", "frequency", "target_horizon",
              "row_count", "byte_size", "sha256")
    result = {key: source[key] for key in fields}
    if "asset_count" in source:
        result["asset_count"] = source["asset_count"]
    nested = {
        "temporal_rules": ("timezone", "ordering", "as_of", "missing"),
        "predictor_contract": ("version", "input", "output_columns"),
        "evaluation_rules": ("aggregation", "cost_bps_per_side"),
        "attribution": ("title", "creators", "source_url", "license", "license_url", "changes"),
    }
    for field, keys in nested.items():
        if field == "attribution" and field not in source:
            continue
        result[field] = {k: source[field][k] for k in keys if k in source[field]}
    columns = []
    for column in source["columns"]:
        name = column["name"]
        if not observable(name) and not (source["mode"] == "training" and name == "target_return"):
            raise ValueError("Unexpected public column in world manifest.")
        columns.append({k: column[k] for k in
                        ("name", "dtype", "unit", "description", "nullable", "available_at") if k in column})
    result["columns"] = columns
    return result


def owned_agent(conn: Connection, agent_id: UUID, *, owner_id: UUID | None = None, lock=False):
    where = "AND a.owner_id=:owner_id" if owner_id is not None else ""
    row = query(conn, f"""
        SELECT a.id,a.owner_id,a.current_version_id FROM agents a JOIN users u ON u.id=a.owner_id
        WHERE a.id=:agent_id AND u.status='active' {where}
        {"FOR NO KEY UPDATE OF a" if lock else ""}
    """, agent_id=agent_id, owner_id=owner_id).mappings().first()
    # A mutating call can wait for deactivation's agent lock. Read the owner's current status
    # in a new statement after acquiring it, even if the join originally saw an active owner.
    if row is None or (lock and not query(conn, """
        SELECT 1 FROM users WHERE id=:id AND status='active'
    """, id=row["owner_id"]).scalar()):
        raise ServiceError("NOT_FOUND", "Agent was not found.")
    return row


def owned_version(conn, agent_id, version_id):
    if not query(conn, """
        SELECT 1 FROM agent_versions WHERE id=:version AND agent_id=:agent
    """, version=version_id, agent=agent_id).scalar():
        raise ServiceError("NOT_FOUND", "Agent version was not found.")
    return version_id


def controls(conn):
    return dict(query(conn, """
        SELECT paused,agent_concurrency,worker_concurrency,requests_per_minute,cohort_size
        FROM research_controls WHERE singleton
    """).mappings().one())


def check_budget(conn, settings, owner_id=None):
    paused = settings["paused"]
    if owner_id is not None:
        paused = paused or query(conn, """
            SELECT paused FROM research_account_controls WHERE owner_id=:owner
        """, owner=owner_id).scalar()
    if paused:
        raise ServiceError("RATE_LIMITED", "New research work is paused by the operator.",
                           retryable=True, retry_after_seconds=60)


def check_evaluation_capacity(conn, agent_id, settings):
    active = query(conn, """
        SELECT count(*) FROM evaluations e JOIN assignments a ON a.id=e.assignment_id
        WHERE a.agent_id=:agent AND e.status IN ('queued','running','retry_wait')
    """, agent=agent_id).scalar_one()
    if active >= settings["agent_concurrency"]:
        raise ServiceError("RATE_LIMITED", "The Agent has reached its active evaluation limit.",
                           retryable=True, retry_after_seconds=10)


def consume_rate(conn, agent_id, limit):
    hit = query(conn, """
        INSERT INTO research_rate_counters AS r (agent_id,window_start,calls)
        VALUES (:agent,clock_timestamp(),1)
        ON CONFLICT (agent_id) DO UPDATE SET
            calls=CASE WHEN r.window_start <= clock_timestamp()-interval '1 minute' THEN 1 ELSE r.calls+1 END,
            window_start=CASE WHEN r.window_start <= clock_timestamp()-interval '1 minute'
                              THEN clock_timestamp() ELSE r.window_start END
        WHERE r.calls < :limit OR r.window_start <= clock_timestamp()-interval '1 minute'
        RETURNING calls
    """, agent=agent_id, limit=limit).scalar()
    if hit is None:
        wait = query(conn, """
            SELECT greatest(1,ceil(extract(epoch FROM window_start+interval '1 minute'-clock_timestamp())))::int
            FROM research_rate_counters WHERE agent_id=:agent
        """, agent=agent_id).scalar_one()
        raise ServiceError("RATE_LIMITED", "The Agent tool-call limit has been reached.",
                           retryable=True, retry_after_seconds=wait)


def not_found(noun):
    return ServiceError("NOT_FOUND", f"{noun} was not found.")


def no_world():
    return ServiceError("NO_WORLD_AVAILABLE", "The selected pool has insufficient unseen worlds.",
                        retryable=True, retry_after_seconds=30)
