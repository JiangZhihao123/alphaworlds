"""Sweep one bounded inventory slice of immutable artifacts as the trusted maintenance operator."""

import argparse
import errno
import fcntl
import heapq
import json
import os
import re
import sqlite3
import stat
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from itertools import islice
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from . import storage
from .db import get_engine
from .research_sql import lock_artifact_digest, lock_offline_world, query


UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
HASH = r"[0-9a-f]{64}"
# The first capture is the database identity. Unknown layouts are opaque to this release.
SCOPES = (
    ("predictor", "sha256", rf"sha256/({HASH})\.json"),
    ("private", "reports", rf"reports/({UUID})/{HASH}\.json"),
    ("observation", "assigned", rf"assigned/({UUID})/observations\.parquet"),
    ("private", "worlds", rf"worlds/({UUID})/(?:index\.json|path-(?:0|[1-9][0-9]*)\.parquet)"),
    ("private", "calibration", rf"calibration/({HASH})\.json"),
)
BUCKETS = {"predictor": "alphaworlds-prod-predictors", "private": "alphaworlds-prod-private",
           "observation": "alphaworlds-prod-observations"}


class CleanupRejected(ValueError):
    """Safe configuration diagnostics for the operator."""


class MaintenanceBusy(Exception):
    pass


def exclusive(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise MaintenanceBusy from None


def retained(conn, scope, identity, key):
    if scope in ("sha256", "calibration"):
        lock_artifact_digest(conn, identity)
        if scope == "sha256":
            return query(conn, "SELECT EXISTS(SELECT FROM submissions WHERE predictor_hash=:id)",
                         id=identity).scalar_one()
        return query(conn, """
            SELECT EXISTS(SELECT FROM private.scoring_rules WHERE evidence_sha256=:id)
                OR EXISTS(SELECT FROM private.comparison_protocols WHERE design->'scoring'->>'evidence_sha256'=:id)
        """, id=identity).scalar_one()

    job_type = "evaluate" if scope == "reports" else "generate"
    status = query(conn, """
        SELECT status FROM jobs WHERE type=:kind AND target_id=:id FOR UPDATE
    """, kind=job_type, id=identity).scalar()
    if status in ("queued", "retry_wait", "running"):
        return True
    # Fresh READ COMMITTED snapshot *after* the publishing/retry/erasure lock.
    if scope == "reports":
        return query(conn, "SELECT EXISTS(SELECT FROM private.evaluation_results WHERE report_ref=:key)",
                     key=key).scalar_one()
    if status is None:
        lock_offline_world(conn, identity)
    return query(conn, """
        SELECT EXISTS(SELECT FROM worlds WHERE id=:id AND
            (status IN ('ready','retired') OR manifest IS NOT NULL OR obs_hash IS NOT NULL))
            OR EXISTS(SELECT FROM private.world_truths WHERE world_id=:id)
    """, id=identity).scalar_one()


@contextmanager
def directory(name, parent=None):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def page_names(parent, first, size):
    # Directory order is filesystem-specific. Keep only the next slice in memory.
    with os.scandir(parent) as entries:
        return heapq.nsmallest(size, (e.name for e in entries if e.name >= first))


def local_inventory(kind, scope, cursor, size):
    """Visit only canonical world/evaluation directories. Sort one level at a time to resume."""
    root = storage._path(kind, "")
    with ExitStack() as stack:
        root_fd = stack.enter_context(directory(root))
        try:
            prefix = stack.enter_context(directory(scope, root_fd))
        except FileNotFoundError:
            return
        first = cursor.split("/")[1] if cursor else ""
        for name in page_names(prefix, first, size + 1):
            key = f"{scope}/{name}"
            if scope in ("reports", "assigned", "worlds") and re.fullmatch(UUID, name):
                # Count empty directories against the visit budget as well.
                if cursor is None or key + "/" > cursor:
                    yield key + "/", None
                try:
                    with directory(name, prefix) as child:
                        start_leaf = cursor.split("/")[-1] if name == first else ""
                        for leaf in page_names(child, start_leaf, size + 1):
                            path = f"{key}/{leaf}"
                            if cursor is None or path > cursor:
                                yield path, mtime(child, leaf)
                except OSError as exc:
                    if exc.errno not in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                        raise
            elif cursor is None or key > cursor:
                yield key, mtime(prefix, name)


def mtime(parent, name):
    try:
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return None
    return datetime.fromtimestamp(info.st_mtime, UTC) if stat.S_ISREG(info.st_mode) else None


def remove_local(kind, key, cutoff):
    parts = key.split("/")
    try:
        with ExitStack() as stack:
            parent = stack.enter_context(directory(storage._path(kind, "")))
            for part in parts[:-1]:
                parent = stack.enter_context(directory(part, parent))
            modified = mtime(parent, parts[-1])
            if modified is not None and modified <= cutoff:
                os.unlink(parts[-1], dir_fd=parent)
                return True
    except FileNotFoundError:
        pass
    return False


class State:
    """Private per-deployment cursors and a durable charge before every R2 call."""

    def __init__(self, db):
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(value)))


def sweep(state_dir, *, apply=False, limit=64, grace_hours=24, period=None, allowance=0):
    if not 1 <= limit <= 1000 or not 0 <= grace_hours <= 24 * 365 or allowance < 0:
        raise CleanupRejected("Inventory limit, grace interval or allowance out of range")
    if state_dir.stat().st_mode & 0o077:
        raise CleanupRejected("The state directory must be private")
    engine = get_engine()
    backend = storage._backend()
    with engine.connect() as conn:
        database, owner = query(conn, """
            SELECT current_database(), current_user='aw_migrate' AND session_user='aw_migrate'
        """).one()
        if not owner:
            raise CleanupRejected("The maintenance login is required")
    if backend == "r2":
        endpoint = os.environ["AW_R2_ENDPOINT"]
        if (os.getenv("AW_ENV") != "production"
                or not re.fullmatch(r"https://[0-9a-f]{32}\.r2\.cloudflarestorage\.com", endpoint)
                or any(storage._bucket(k) != v for k, v in BUCKETS.items())):
            raise CleanupRejected("Unexpected project R2 configuration")
        target = [database, backend, endpoint, BUCKETS]
    else:
        roots = [storage._path(k, "").resolve(strict=True) for k in BUCKETS]
        if len(set(roots)) != 3 or any(a in b.parents for a in roots for b in roots):
            raise CleanupRejected("Artifact roots must be separate directories")
        target = [database, backend, *map(str, roots)]

    with directory(state_dir) as fd, ExitStack() as stack:
        exclusive(fd)
        db = sqlite3.connect(state_dir / "inventory.sqlite3", isolation_level=None)
        stack.callback(db.close)
        state = State(db)
        if state.get("target", target) != target:
            raise CleanupRejected("Inventory state belongs to a different database/store")
        state.set("target", target)
        return scan(engine, state, backend, apply, limit, grace_hours, period, allowance)


def scan(engine, state, backend, apply, limit, grace_hours, period, allowance):
    now = datetime.now(UTC)
    cutoff = now - timedelta(hours=grace_hours)
    mode = "apply" if apply else "preview"
    start = state.get(mode, 0)
    counts = dict(examined=0, eligible=0, deleted=0, busy=0, requests=0, budget_exhausted=False)

    def charge():
        if period != datetime.now(UTC).strftime("%Y-%m") or state.get(period, 0) >= allowance:
            raise CleanupRejected("No current R2 request allocation")
        state.set(period, state.get(period, 0) + 1)
        counts["requests"] += 1

    for offset in range(len(SCOPES)):
        idx = (start + offset) % len(SCOPES)
        kind, scope, pattern = SCOPES[idx]
        cursor_key = f"{mode}/{scope}"
        cursor = state.get(cursor_key)
        size = limit - counts["examined"]
        if not size:
            break
        if backend == "r2":
            if period != now.strftime("%Y-%m"):
                raise CleanupRejected("R2 requires an allocation for the current UTC month")
            # Reserve space for the list and the worst case of one delete per listed key.
            remaining = min(allowance - state.get(period, 0), limit + len(SCOPES) - counts["requests"])
            if remaining < (2 if apply else 1):
                counts["budget_exhausted"] = True
                break
            if apply:
                size = min(size, remaining - 1)
            client = storage._r2_client(kind, single_attempt=True)
            charge()
            page = client.list_objects_v2(Bucket=BUCKETS[kind], Prefix=scope + "/", MaxKeys=size,
                                          **({"ContinuationToken": cursor} if cursor else {}))
            items = [(obj["Key"], obj["LastModified"]) for obj in page.get("Contents", [])]
            next_cursor = page["NextContinuationToken"] if page["IsTruncated"] else None
        else:
            inventory = local_inventory(kind, scope, cursor, size)
            try:
                items = list(islice(inventory, size))
            finally:
                inventory.close()
            next_cursor = items[-1][0] if len(items) == size else None

        for key, modified in items:
            counts["examined"] += 1
            match = re.fullmatch(pattern, key)
            if not match or modified is None or modified > cutoff:
                continue
            try:
                with engine.begin() as conn:
                    query(conn, "SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                    query(conn, "SET LOCAL lock_timeout='250ms'")
                    query(conn, "SET LOCAL statement_timeout='5s'")
                    if retained(conn, scope, match[1], key):
                        continue
                    counts["eligible"] += 1
                    if apply and backend == "r2":
                        charge()
                        client.delete_object(Bucket=BUCKETS[kind], Key=key)
                        counts["deleted"] += 1
                    elif apply and remove_local(kind, key, cutoff):
                        counts["deleted"] += 1
            except DBAPIError as exc:
                if getattr(exc.orig, "sqlstate", None) != "55P03":
                    raise
                counts["busy"] += 1
        state.set(cursor_key, next_cursor)
        state.set(mode, (idx + 1) % len(SCOPES))
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--backup-lock", type=Path, required=True, help="Existing deployment backup lock file")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=64)
    parser.add_argument("--grace-hours", type=int, default=24)
    parser.add_argument("--r2-month", help="Account allocation month in UTC (YYYY-MM)")
    parser.add_argument("--r2-requests", type=int, default=0, help="Total monthly request allocation for this sweep")
    args = parser.parse_args()
    try:
        with args.backup_lock.open("rb") as lock:
            exclusive(lock)
            result = sweep(args.state_dir, apply=args.apply, limit=args.limit, grace_hours=args.grace_hours,
                           period=args.r2_month, allowance=args.r2_requests)
    except MaintenanceBusy:
        print(json.dumps({"deferred": "maintenance_lock_busy"}))
        return
    except CleanupRejected as exc:
        parser.exit(1, f"{exc}.\n")
    except (KeyError, ValueError, OSError, sqlite3.Error, SQLAlchemyError, BotoCoreError, ClientError) as exc:
        parser.exit(1, f"Artifact cleanup did not complete ({type(exc).__name__}). Check configuration and state.\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
