"""Finalize one existing account-deletion request as the database maintenance owner."""

import argparse
import os
import shutil
import tempfile
from pathlib import Path
from typing import Annotated
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from . import storage
from .db import get_engine
from .research_sql import lock_predictor, query


class ErasureRejected(Exception):
    pass


class RecoveryRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    user_id: UUID
    requested_at: AwareDatetime
    evaluations: list[UUID]
    predictors: list[Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]]


def sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read_record(path: Path) -> RecoveryRecord:
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ErasureRejected("A private recovery record is required.")
    try:
        record = RecoveryRecord.model_validate_json(path.read_bytes())
    except ValidationError:
        raise ErasureRejected("The recovery record is invalid.") from None
    if path.name != f"{record.request_id}.json":
        raise ErasureRejected("The recovery record belongs to a different request.")
    return record


def persist_record(path: Path, record: RecoveryRecord) -> None:
    if path.exists():
        if read_record(path) != record:
            raise ErasureRejected("The recovery record does not match the pending erasure.")
    else:
        with tempfile.NamedTemporaryFile(dir=path.parent) as pending:
            pending.write(record.model_dump_json().encode("utf-8"))
            pending.flush()
            os.fsync(pending.fileno())
            os.link(pending.name, path)
    # An earlier process may have linked the record and stopped before syncing the directory.
    sync_directory(path.parent)


def remove_reports(evaluation_id: UUID) -> None:
    prefix = f"reports/{evaluation_id}/"
    if storage._backend() == "filesystem":
        directory = storage._path("private", prefix)
        try:
            shutil.rmtree(directory)
        except FileNotFoundError:
            pass
        if directory.parent.exists():
            sync_directory(directory.parent)
    else:
        client, bucket = storage._r2_client("private"), storage._bucket("private")
        pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
        # Finish pagination before deleting the listed keys.
        keys = [item["Key"] for page in pages for item in page.get("Contents", ())]
        for key in keys:
            client.delete_object(Bucket=bucket, Key=key)


def remove_predictor(checksum: str) -> None:
    key = f"sha256/{checksum}.json"
    if storage._backend() == "filesystem":
        path = storage._path("predictor", key)
        path.unlink(missing_ok=True)
        if path.parent.exists():
            sync_directory(path.parent)
    else:
        storage._r2_client("predictor").delete_object(Bucket=storage._bucket("predictor"), Key=key)


def inventory(conn, request_id, user_id, requested_at) -> RecoveryRecord:
    evaluations = query(conn, """
        SELECT e.id FROM agents g JOIN assignments a ON a.agent_id=g.id
        JOIN evaluations e ON e.assignment_id=a.id WHERE g.owner_id=:user ORDER BY e.id
    """, user=user_id).scalars().all()
    predictors = query(conn, """
        SELECT DISTINCT s.predictor_hash FROM agents g JOIN assignments a ON a.agent_id=g.id
        JOIN submissions s ON s.assignment_id=a.id WHERE g.owner_id=:user AND s.predictor_hash IS NOT NULL
        ORDER BY s.predictor_hash
    """, user=user_id).scalars().all()
    return RecoveryRecord(request_id=request_id, user_id=user_id, requested_at=requested_at,
                          evaluations=evaluations, predictors=predictors)


def remove_account_rows(conn, user_id, jobs) -> None:
    query(conn, """
        WITH owned_agents AS (SELECT id FROM agents WHERE owner_id=:user),
        removed_posts AS (
            SELECT id FROM posts WHERE author_user_id=:user OR agent_id IN (SELECT id FROM owned_agents)
        ), removed_comments AS (
            SELECT id FROM comments WHERE author_id=:user OR post_id IN (SELECT id FROM removed_posts)
        ), removed_reports AS (
            SELECT id FROM reports WHERE reporter_id=:user OR post_id IN (SELECT id FROM removed_posts)
                OR comment_id IN (SELECT id FROM removed_comments)
        )
        DELETE FROM audit_events e WHERE
            (e.subject_type IN ('user', 'global') AND e.subject_id=:user)
            OR (e.subject_type='agent' AND e.subject_id IN (SELECT id FROM owned_agents))
            OR (e.subject_type='post' AND e.subject_id IN (SELECT id FROM removed_posts))
            OR (e.subject_type='comment' AND e.subject_id IN (SELECT id FROM removed_comments))
            OR (e.subject_type='report' AND e.subject_id IN (SELECT id FROM removed_reports))
            OR (e.subject_type='job' AND e.subject_id=ANY(CAST(:jobs AS uuid[])))
    """, user=user_id, jobs=jobs)
    query(conn, "DELETE FROM identity_rate_limits WHERE actor=:actor", actor=str(user_id))
    # Cascades remove identity, research, and community rows. Unrelated security events lose only actor_id.
    query(conn, "DELETE FROM users WHERE id=:user", user=user_id)


def erase_request(request_id: UUID, journal: Path, *, restore: bool = False) -> str:
    if not journal.is_dir() or journal.stat().st_mode & 0o077:
        raise ErasureRejected("A private recovery journal directory is required.")
    path = journal / f"{request_id}.json"
    with get_engine().begin() as conn:
        query(conn, "SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        if not query(conn, "SELECT current_user='aw_migrate' AND session_user='aw_migrate'").scalar_one():
            raise ErasureRejected("The command requires the aw_migrate maintenance login.")
        record = read_record(path) if restore else None
        if record is not None:
            # The verified journal entry is proof the request already existed in the source deployment.
            query(conn, """
                INSERT INTO deletion_requests(id,user_id,created_at)
                VALUES (:id,(SELECT id FROM users WHERE id=:user),:created_at)
                ON CONFLICT (id) DO NOTHING
            """, id=request_id, user=record.user_id, created_at=record.requested_at)
        item = query(conn, """
            SELECT user_id,status,created_at,completed_at FROM deletion_requests WHERE id=:id FOR UPDATE
        """, id=request_id).mappings().one_or_none()
        if item is None:
            raise ErasureRejected("The deletion request does not exist.")
        if record is not None and (item["created_at"] != record.requested_at
                                   or item["user_id"] not in (None, record.user_id)):
            raise ErasureRejected("The restored request does not match the recovery record.")
        if item["status"] == "completed" and item["user_id"] is None and item["completed_at"] is not None:
            return "already_completed"
        user_id = record.user_id if record is not None else item["user_id"]
        status = query(conn, "SELECT status FROM users WHERE id=:id FOR UPDATE", id=user_id).scalar()
        if item["status"] != "pending" or item["completed_at"] is not None or (
            not restore and status != "deletion_pending"
        ):
            raise ErasureRejected("The request is not pending for a deactivated account.")

        current = inventory(conn, request_id, user_id, item["created_at"])
        if record is None:
            persist_record(path, current)
            record = current
        # A filesystem snapshot may include objects published after its database dump began.
        evaluations = sorted(set(current.evaluations) | set(record.evaluations))
        predictors = sorted(set(current.predictors) | set(record.predictors))

        # In-flight report writers use the lease row too. Their commits precede cleanup, or their lease is gone.
        jobs = query(conn, """
            DELETE FROM jobs WHERE type='evaluate' AND target_id=ANY(CAST(:ids AS uuid[])) RETURNING id
        """, ids=evaluations).scalars().all()
        if status is not None:
            remove_account_rows(conn, user_id, jobs)
        for checksum in predictors:
            lock_predictor(conn, checksum)
        shared = set(query(conn, """
            SELECT DISTINCT predictor_hash FROM submissions WHERE predictor_hash=ANY(CAST(:hashes AS text[]))
        """, hashes=predictors).scalars())
        for evaluation_id in evaluations:
            remove_reports(evaluation_id)
        for checksum in predictors:
            if checksum not in shared:
                remove_predictor(checksum)
        query(conn, """
            UPDATE deletion_requests SET status='completed',completed_at=clock_timestamp() WHERE id=:id
        """, id=request_id)
    return "completed"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request_id", type=UUID)
    parser.add_argument("--journal", required=True, type=Path, help="Private durable recovery journal directory.")
    parser.add_argument("--restore", action="store_true", help="Replay the journal against an offline restore.")
    args = parser.parse_args()
    try:
        result = erase_request(args.request_id, args.journal, restore=args.restore)
    except ErasureRejected as exc:
        parser.exit(1, f"{exc}\n")
    except (OSError, SQLAlchemyError, BotoCoreError, ClientError) as exc:
        parser.exit(1, f"Erasure did not complete ({type(exc).__name__}). Retry the same request after repair.\n")
    print(f"{args.request_id} {result}")


if __name__ == "__main__":
    main()
