"""Same-origin browser reads and audited research operations for site administrators."""

from contextlib import contextmanager
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, StrictBool

from . import research_reads as reads
from .db import get_engine
from .errors import ServiceError
from .identity import require_admin, require_admin_csrf, require_user
from .identity_auth import User, lock_actor
from .identity_common import BrowserInput, BrowserRoute, audit
from .research_models import HistoryQuery, Mode, WorldType
from .research_queue import enqueue_world, retry_job
from .research_sql import check_budget, controls, not_found, owned_agent, query

router = APIRouter(prefix="/internal", route_class=BrowserRoute, include_in_schema=False)
Owner = Annotated[User, Depends(require_user)]
Admin = Annotated[User, Depends(require_admin)]
AdminWrite = Annotated[User, Depends(require_admin_csrf)]
Limit = Annotated[int, Query(ge=1, le=100)]
JobStatus = Literal["queued", "running", "retry_wait", "succeeded", "failed", "cancelled"]


@contextmanager
def _transaction():
    try:
        with get_engine().begin() as conn:
            yield conn
    except ServiceError as exc:
        status = {"NOT_FOUND": 404, "VALIDATION_ERROR": 422, "CONFLICT": 409, "RATE_LIMITED": 429}[exc.code]
        headers = {"Retry-After": str(exc.retry_after_seconds)} if exc.retry_after_seconds else None
        raise HTTPException(status, exc.message, headers=headers) from None


@router.get("/worlds")
def world_list(world_type: WorldType | None = None, mode: Mode | None = None,
               cursor: UUID | None = None, limit: Limit = 20):
    with _transaction() as conn:
        return reads.worlds(conn, world_type=world_type, mode=mode, cursor=cursor, limit=limit)


@router.get("/worlds/{world_id}")
def world_detail(world_id: UUID):
    with _transaction() as conn:
        row = query(conn, """
            SELECT id,world_type,mode,status,manifest,created_at FROM worlds WHERE id=:world AND status='ready'
        """, world=world_id).mappings().first()
        if row is None:
            raise not_found("World")
        return dict(row)


@router.get("/agents/{agent_id}/history")
def owner_history(agent_id: UUID, user: Owner, cursor: UUID | None = None, limit: Limit = 20,
                  mode: Mode | None = None, agent_version_id: UUID | None = None):
    with _transaction() as conn:
        owned_agent(conn, agent_id, owner_id=user.id)
        data = reads.history(conn, agent_id, HistoryQuery(cursor=cursor, limit=limit, mode=mode,
                                                          agent_version_id=agent_version_id))
        data["items"] = data.pop("assignments")
        return data


@router.get("/agents/{agent_id}/history/{assignment_id}")
def owner_report(agent_id: UUID, assignment_id: UUID, user: Owner):
    with _transaction() as conn:
        owned_agent(conn, agent_id, owner_id=user.id)
        return reads.report(conn, agent_id, assignment_id)


@router.get("/agents/{agent_id}/cohorts")
def owner_cohorts(agent_id: UUID, user: Owner, cursor: UUID | None = None, limit: Limit = 20,
                  agent_version_id: UUID | None = None):
    with _transaction() as conn:
        owned_agent(conn, agent_id, owner_id=user.id)
        return reads.cohorts(conn, agent_id, agent_version_id, cursor, limit)


@router.get("/admin/status")
def admin_status(user: Admin):
    with _transaction() as conn:
        rows = query(conn, "SELECT status,count(*) AS n FROM jobs GROUP BY status").all()
        counts = dict.fromkeys(("queued", "running", "retry_wait", "succeeded", "failed", "cancelled"), 0)
        counts.update(dict(rows))
        return {"budget": controls(conn), "queue": counts}


@router.get("/admin/jobs")
def admin_jobs(user: Admin, status: JobStatus | None = None, cursor: UUID | None = None, limit: Limit = 20):
    with _transaction() as conn:
        rows, more = reads.page(conn, "jobs", ["r.status=:status"] if status else [], {"status": status},
                                cursor=cursor, limit=limit,
                                columns="""r.id,r.type,r.target_id,r.status,r.attempts,r.max_attempts,
                                           r.manual_retries,r.last_error,r.created_at,r.updated_at,r.next_run_at""")
        return {"items": rows, "next_cursor": rows[-1]["id"] if more else None}


class Generate(BrowserInput):
    world_type: WorldType
    mode: Mode
    count: Annotated[int, Field(strict=True, ge=1, le=100)] = 1


@router.post("/admin/generate", status_code=202)
def admin_generate(body: Generate, user: AdminWrite):
    with _transaction() as conn:
        lock_actor(conn, user, admin=True)
        check_budget(conn, controls(conn))
        jobs = []
        for _ in range(body.count):
            world_id, job_id = enqueue_world(conn, body.world_type, body.mode)
            audit(conn, user.id, "research.generate", "world", world_id)
            jobs.append(job_id)
        return {"job_ids": jobs}


@router.post("/admin/jobs/{job_id}/retry")
def admin_retry(job_id: UUID, user: AdminWrite):
    with _transaction() as conn:
        lock_actor(conn, user, admin=True)
        result = retry_job(conn, job_id)
        audit(conn, user.id, "research.retry", "job", job_id)
        return result


class BudgetPatch(BrowserInput):
    paused: StrictBool | None = None
    agent_concurrency: Annotated[int, Field(strict=True, ge=1, le=100)] | None = None
    worker_concurrency: Annotated[int, Field(strict=True, ge=1, le=100)] | None = None
    requests_per_minute: Annotated[int, Field(strict=True, ge=1, le=10000)] | None = None
    cohort_size: Annotated[int, Field(strict=True, ge=5, le=100)] | None = None


@router.patch("/admin/budget")
def admin_budget(body: BudgetPatch, user: AdminWrite):
    updates = body.model_dump(exclude_unset=True)
    if not updates or any(v is None for v in updates.values()):
        raise HTTPException(422, "Specify at least one valid budget setting.")
    with _transaction() as conn:
        lock_actor(conn, user, admin=True)
        columns = ",".join(f"{field}=:{field}" for field in updates)
        query(conn, f"UPDATE research_controls SET {columns} WHERE singleton", **updates)
        audit(conn, user.id, "research.budget", "global", user.id, reason=body.model_dump_json(exclude_unset=True))
        return controls(conn)


class AccountBudget(BrowserInput):
    paused: StrictBool


@router.patch("/admin/accounts/{owner_id}/budget")
def account_budget(owner_id: UUID, body: AccountBudget, user: AdminWrite):
    with _transaction() as conn:
        lock_actor(conn, user, admin=True)
        if not query(conn, "SELECT 1 FROM users WHERE id=:owner", owner=owner_id).scalar():
            raise not_found("Account")
        query(conn, """
            INSERT INTO research_account_controls(owner_id,paused) VALUES (:owner,:paused)
            ON CONFLICT (owner_id) DO UPDATE SET paused=excluded.paused
        """, owner=owner_id, paused=body.paused)
        audit(conn, user.id, "research.account_budget", "user", owner_id, reason=body.model_dump_json())
        return {"owner_id": owner_id, "paused": body.paused}
