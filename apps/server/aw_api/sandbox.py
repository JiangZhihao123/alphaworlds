"""Trusted, lockstep SSH adapter. Call once per private path from the evaluation worker."""

import asyncio
import hashlib
import itertools
import json
import math
import os
import re
import stat
import time
from pathlib import Path

import polars as pl

MAX_SOURCE = 256 * 1024
MAX_FRAME = 256 * 1024
BATCH_GROUPS = 32
MAX_WALL_SECONDS = 120
PUBLIC_COLUMNS = {
    "row_id", "asset_id", "timestamp", "open", "high", "low", "close", "volume",
    "funding_rate", "open_interest",
}


class SandboxError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.retryable = code in {"INTERNAL_RETRYABLE", "RUNNER_BUSY"}


class SandboxBusy(SandboxError):
    def __init__(self):
        super().__init__("RUNNER_BUSY", "The isolated runner is at capacity.")


def _infra(message):
    return SandboxError("INTERNAL_RETRYABLE", message)


def _invalid():
    return SandboxError("INVALID_SUBMISSION", "Predictor returned invalid or incomplete output.")


def _resource():
    return SandboxError("RESOURCE_LIMIT", "Predictor exceeded its execution or output limit.")


def _readable_credential(path):
    if not os.path.isabs(path):
        return False
    try:
        info = os.stat(path)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_size > 0 and os.access(path, os.R_OK)


def _settings():
    host = os.environ.get("AW_SANDBOX_HOST", "")
    port = os.environ.get("AW_SANDBOX_PORT", "")
    runtime = os.environ.get("AW_SANDBOX_RUNTIME", "")
    key = os.environ.get("AW_SANDBOX_KEY", "")
    known_hosts = os.environ.get("AW_SANDBOX_KNOWN_HOSTS", "")
    if not (re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host)
            and re.fullmatch(r"[0-9]{1,5}", port) and 0 < int(port) < 65536
            and re.fullmatch(r"sha256:[0-9a-f]{64}", runtime)
            and all(_readable_credential(path) for path in (key, known_hosts))):
        raise _infra("Isolated execution is unavailable.")
    # ssh expands % tokens in option paths, and multiple known_hosts paths are allowed.
    if any(re.search(r'[\s%"\\]', p) for p in (key, known_hosts)):
        raise _infra("Invalid sandbox SSH path.")
    socket_path = os.environ.get("AW_SANDBOX_SOCKET")
    proxy = []
    if socket_path is not None:
        # OpenSSH interprets ProxyCommand with a shell; accept only literal absolute paths.
        if (not re.fullmatch(r"/[A-Za-z0-9/_-]+[.]sock", socket_path)
                or not Path(socket_path).is_socket()):
            raise _infra("Invalid sandbox socket path.")
        proxy = ["-oProxyCommand=/usr/bin/nc -U " + socket_path]
    return runtime, [
        "/usr/bin/ssh", "-F", "/dev/null", "-T", "-a", "-x", "-i", key, "-p", port,
        "-oBatchMode=yes", "-oIdentitiesOnly=yes", "-oIdentityAgent=none",
        "-oStrictHostKeyChecking=yes", "-oUpdateHostKeys=no",
        "-oGlobalKnownHostsFile=/dev/null", f"-oUserKnownHostsFile={known_hosts}",
        "-oClearAllForwardings=yes", "-oConnectTimeout=5", "-oServerAliveInterval=5",
        "-oServerAliveCountMax=2", *proxy, "aw-eval@" + host,
    ]


def configured_runtime() -> str:
    """Return the validated local configuration pin used by this worker."""
    runtime, _ = _settings()
    return runtime


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _resource()
    return remaining


def _wire_frame(observations):
    columns = observations.columns
    schema = observations.schema
    if not {"row_id", "asset_id", "timestamp"} <= set(columns) or any(
        col not in PUBLIC_COLUMNS and not re.fullmatch(r"feature_[0-9]{2}", col) for col in columns
    ):
        raise _infra("Unexpected observation schema.")
    ts = schema["timestamp"]
    if not (isinstance(ts, pl.Datetime) and ts.time_zone == "UTC"
            and schema["row_id"] == schema["asset_id"] == pl.String
            and all(schema[col] == pl.Float64 for col in columns
                    if col not in {"row_id", "asset_id", "timestamp"})):
        raise _infra("Unexpected observation types.")
    if not 0 < observations.height <= 65536:
        raise _infra("Invalid observation path size.")
    ids = observations.get_column("row_id")
    assets = observations.get_column("asset_id")
    if (ids.n_unique() != len(ids) or ids.null_count() or assets.null_count()
            or observations.get_column("timestamp").null_count()
            or ids.str.len_bytes().min() == 0 or assets.str.len_bytes().min() == 0
            or ids.str.len_bytes().max() > 128 or assets.str.len_bytes().max() > 128
            or observations.select("asset_id", "timestamp").is_duplicated().any()):
        raise _infra("Invalid observation identifiers or times.")
    frame = observations.sort("timestamp", "asset_id").with_columns(pl.col("timestamp").to_physical())
    return frame, ts.time_unit


def _scores(message, ids):
    if not isinstance(message, list) or len(message) != len(ids):
        raise _invalid()
    scores = {}
    for pair in message:
        if not isinstance(pair, list) or len(pair) != 2:
            raise _invalid()
        key, value = pair
        if (type(key) is not str or key not in ids or key in scores
                or type(value) not in (int, float)):
            raise _invalid()
        try:
            value = float(value)
        except OverflowError:
            raise _invalid() from None
        if not math.isfinite(value):
            raise _invalid()
        scores[key] = value
    return [(key, scores[key]) for key in ids]


async def _evaluate(command, runtime, source, digest, observations, time_unit, deadline):
    try:
        proc = await asyncio.create_subprocess_exec(
            *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=MAX_FRAME,
            env={"PATH": os.defpath, "SHELL": "/bin/sh", "LANG": "C"},
        )
    except OSError:
        raise _infra("Sandbox transport unavailable.") from None

    async def receive(*, started, admission=False):
        try:
            line = await proc.stdout.readuntil(b"\n")
        except asyncio.LimitOverrunError:
            raise _resource() if started else _infra("Invalid runner greeting.")
        except asyncio.IncompleteReadError:
            proc.stdin.close()
            status = await proc.wait()
            if status == 72:
                raise _resource()
            if admission and status == 73:
                raise SandboxBusy()
            if started and status in (0, 65):
                raise _invalid()
            raise _infra("Isolated runner disconnected.") from None
        try:
            return json.loads(line)
        except (ValueError, RecursionError):
            raise _invalid() if started else _infra("Invalid runner greeting.")

    async def send(message):
        try:
            data = json.dumps(message, allow_nan=False, separators=(",", ":")).encode()
        except ValueError:
            raise _infra("Non-finite observation.") from None
        proc.stdin.write(data + b"\n")
        await proc.stdin.drain()

    try:
        # The outer submission deadline also covers SSH startup and this handshake.
        try:
            async with asyncio.timeout(15):
                if await receive(started=False) != {"protocol": 3, "runtime": runtime}:
                    raise _infra("Isolated runtime does not match the evaluation pin.")
                await send({"runtime": runtime, "wall_ms": int(_remaining(deadline) * 1000)})
                if await receive(started=False, admission=True) != {"ready": True}:
                    raise _infra("Isolated interpreter unavailable.")
        except TimeoutError:
            raise _infra("Isolated runner did not start.") from None
        await send({"source": source, "sha256": digest, "columns": observations.columns,
                    "time_unit": time_unit})
        if await receive(started=True) != {"loaded": digest}:
            raise _invalid()
        index = observations.columns.index("timestamp")
        row_id = observations.columns.index("row_id")
        groups = (list(rows) for _, rows in itertools.groupby(
            observations.iter_rows(), key=lambda row: row[index]))
        result, seq = [], 0
        while current := list(itertools.islice(groups, BATCH_GROUPS)):
            if any(len(group) > 4 for group in current):
                raise _infra("Observation cross section exceeds the supported asset count.")
            await send({"seq": seq, "groups": current})
            reply = await receive(started=True)
            if (not isinstance(reply, dict) or set(reply) != {"seq", "scores"}
                    or reply["seq"] != seq or not isinstance(reply["scores"], list)
                    or len(reply["scores"]) != len(current)):
                raise _infra("Unexpected runner batch receipt.")
            for scores, group in zip(reply["scores"], current, strict=True):
                result.extend(_scores(scores, [row[row_id] for row in group]))
            seq += len(current)
        await send({"done": seq})
        proc.stdin.close()
        if await receive(started=True) != {"done": seq}:
            raise _infra("Missing final runner receipt.")
        if await proc.stdout.read(1):
            raise _invalid()
        status = await proc.wait()
        if status == 72:
            raise _resource()
        if status == 65:
            raise _invalid()
        if status:
            raise _infra("Isolated run did not complete.")
        return pl.DataFrame(result, schema={"row_id": pl.String, "score": pl.Float64}, orient="row")
    except (ConnectionError, OSError):
        raise _infra("Sandbox transport interrupted.") from None
    finally:
        proc.stdin.close()
        if proc.returncode is None:
            proc.kill()
        # Discard unread bounded-pipe output so process teardown cannot deadlock.
        while await proc.stdout.read(65536):
            pass
        await proc.wait()


async def _within_deadline(deadline, *args):
    try:
        async with asyncio.timeout(_remaining(deadline)):
            return await _evaluate(*args, deadline)
    except TimeoutError:
        raise _resource() from None


def run_python(source: str, observations: pl.DataFrame, *, deadline: float | None = None) -> pl.DataFrame:
    """Use one worker-monotonic deadline across the scaling prefix and every path."""
    ceiling = time.monotonic() + MAX_WALL_SECONDS
    if deadline is not None and (type(deadline) not in (int, float) or not math.isfinite(deadline)):
        raise _infra("Invalid submission deadline.")
    deadline = ceiling if deadline is None else min(deadline, ceiling)
    _remaining(deadline)
    if not isinstance(source, str):
        raise _invalid()
    try:
        program = source.encode("utf-8")
    except UnicodeEncodeError:
        raise _invalid() from None
    if not 0 < len(program) <= MAX_SOURCE or b"\x00" in program:
        raise _invalid()
    runtime, command = _settings()
    frame, unit = _wire_frame(observations)
    result = asyncio.run(_within_deadline(deadline, command, runtime, source,
                                          hashlib.sha256(program).hexdigest(), frame, unit))
    _remaining(deadline)
    return result
