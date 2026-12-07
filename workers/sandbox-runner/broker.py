#!/usr/bin/python3 -I
"""Trusted SSH forced command on the dedicated host. Only the child interprets submissions."""

import fcntl
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

BASE = Path("/opt/aw-evaluator")
RUN = Path("/run/aw-evaluator")
UNIT = "aw-python-job.service"
PROPERTIES = [
    "CPUQuota=100%", "MemoryMax=1G", "MemorySwapMax=0", "TasksMax=128",
    "TimeoutStopSec=2s", "KillMode=control-group", "KillSignal=SIGKILL", "OOMPolicy=kill",
    "PrivateNetwork=yes", "IPAddressDeny=any", "LimitCORE=0", "UMask=0077",
]
MARKET = {"open", "high", "low", "close", "volume", "funding_rate", "open_interest"}


class Reject(Exception):
    def __init__(self, status):
        self.status = status


class EndOfOutput(Exception):
    pass


def read(stream, maximum, *, sandbox=False):
    # The trusted caller and sandbox use different pipes with independent readers.
    raw = stream.readline(maximum + 1)
    if not raw:
        if sandbox:
            raise EndOfOutput
        raise Reject(75)
    if len(raw) > maximum:
        raise Reject(72 if sandbox else 75)
    if not raw.endswith(b"\n"):
        raise Reject(65 if sandbox else 75)
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise Reject(65 if sandbox else 75) from None


def write(stream, value):
    stream.write(json.dumps(value, separators=(",", ":"), allow_nan=False).encode() + b"\n")
    stream.flush()


def finite(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def handshake(child):
    caller = sys.stdin.buffer
    reply = sys.stdout.buffer
    if read(child.stdout, 1024, sandbox=True) != {"ready": True}:
        raise Reject(75)
    write(reply, {"ready": True})
    init = read(caller, 2 * 1024 * 1024)
    if not isinstance(init, dict) or set(init) != {"source", "sha256", "columns", "time_unit"}:
        raise Reject(75)
    source = init["source"].encode("utf-8")
    if not 0 < len(source) <= 256 * 1024 or hashlib.sha256(source).hexdigest() != init["sha256"]:
        raise Reject(75)
    cols = init["columns"]
    required = {"row_id", "asset_id", "timestamp"}
    if (not isinstance(cols, list) or len(cols) != len(set(cols)) or not required.issubset(cols)
            or init["time_unit"] not in ("ms", "us", "ns")
            or any(c not in required | MARKET and not re.fullmatch(r"feature_[0-9]{2}", c) for c in cols)):
        raise Reject(75)
    write(child.stdin, init)
    loaded = {"loaded": init["sha256"]}
    if read(child.stdout, 16 * 1024, sandbox=True) != loaded:
        raise Reject(65)
    write(reply, loaded)
    return cols


def commit(message, ids):
    if not isinstance(message, list) or len(message) != len(ids):
        raise Reject(65)
    accepted = {}
    for pair in message:
        if not isinstance(pair, list) or len(pair) != 2:
            raise Reject(65)
        key, value = pair
        if type(key) is not str or key not in ids or key in accepted or not finite(value):
            raise Reject(65)
        accepted[key] = float(value)
    return tuple((key, accepted[key]) for key in ids)


def stream_groups(child, cols):
    caller, reply = sys.stdin.buffer, sys.stdout.buffer
    rid, asset, ts = (cols.index(c) for c in ("row_id", "asset_id", "timestamp"))
    numeric = [i for i in range(len(cols)) if i not in (rid, asset, ts)]
    seq, previous_time, seen = 0, None, set()
    while True:
        envelope = read(caller, 512 * 1024)
        if seq and envelope == {"done": seq}:
            return seq
        if not isinstance(envelope, dict) or set(envelope) != {"seq", "groups"} or envelope["seq"] != seq:
            raise Reject(75)
        groups = envelope["groups"]
        if not isinstance(groups, list) or not 1 <= len(groups) <= 32:
            raise Reject(75)
        batch = []
        for current in groups:
            if not isinstance(current, list) or not 1 <= len(current) <= 4:
                raise Reject(75)
            ids, assets = [], set()
            for row in current:
                if not isinstance(row, list) or len(row) != len(cols):
                    raise Reject(75)
                key, name, timestamp = row[rid], row[asset], row[ts]
                if (type(key) is not str or not 0 < len(key.encode()) <= 128 or key in seen
                        or type(name) is not str or not 0 < len(name.encode()) <= 128 or name in assets
                        or type(timestamp) is not int or timestamp != current[0][ts]
                        or (previous_time is not None and timestamp <= previous_time)
                        or any(row[i] is not None and not finite(row[i]) for i in numeric)):
                    raise Reject(75)
                ids.append(key)
                assets.add(name)
                seen.add(key)
            if len(seen) > 65536:
                raise Reject(75)
            # The remainder of the batch is in this trusted VM process only.
            write(child.stdin, current)
            batch.append(commit(read(child.stdout, 16 * 1024, sandbox=True), ids))
            previous_time = current[0][ts]
        write(reply, {"seq": seq, "scores": batch})
        seq += len(groups)


def unit_status(proc):
    code = proc.wait(timeout=10)
    if code == 0:
        return 0
    reason = subprocess.run(["/usr/bin/systemctl", "show", "-p", "Result", "--value", UNIT],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.strip()
    if reason in (b"oom-kill", b"timeout") or code in (72, 137, 153):
        return 72
    # The pinned runsc CLI returns 128 for its own command failure and passes
    # program exit statuses through. Host/unit failures retain retryable status.
    if reason == b"exit-code" and code != 128:
        return 65
    return 75


def execute(deadline):
    job = "aw-" + uuid.uuid4().hex
    runsc = [str(BASE / "bin/runsc"), "--root=" + str(RUN / "state"),
             "--platform=systrap", "--network=none", "--ignore-cgroups=true"]
    service = ["/usr/bin/systemd-run", "--pipe", "--quiet", "--wait", "--unit=" + UNIT]
    for prop in PROPERTIES:
        service.extend(["--property", prop])
    service.extend(["--property", "ExecStopPost=-" + " ".join(runsc + ["delete", "--force", job])])
    reset = ["/usr/bin/systemctl", "reset-failed", UNIT]
    subprocess.run(reset, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wall_ms = int((deadline - time.monotonic()) * 1000)
    if wall_ms <= 0:
        raise Reject(72)
    service.extend(["--property", f"RuntimeMaxSec={wall_ms}ms"])
    with subprocess.Popen(service + runsc + ["run", "--bundle=" + str(BASE / "bundle"), job],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        try:
            cols = handshake(child)
            count = stream_groups(child, cols)
            child.stdin.close()
            if child.stdout.read(1):
                raise Reject(65)
            status = unit_status(child)
            if status == 0:
                write(sys.stdout.buffer, {"done": count})
            return status
        except EndOfOutput:
            child.stdin.close()
            return unit_status(child) or 65
        finally:
            # Also stop a child that is blocked in a write after a malformed/oversized frame.
            child.stdout.close()
            if child.poll() is None:
                subprocess.run(["/usr/bin/systemctl", "stop", UNIT], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=10)
            # A cgroup OOM can also kill ExecStopPost. Verify teardown from the broker.
            subprocess.run(runsc + ["delete", "--force", job], check=True, timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(reset, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run():
    digest = (BASE / "runtime").read_text().strip()
    if os.geteuid() != 0 or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        return 75
    if sys.argv[1:] != ["--qualify"] and (BASE / "qualified").read_text().strip() != digest:
        return 75
    # This instant is earlier than the caller's remaining-budget measurement.
    # Anchor here so network transit can only shorten the VM's allowance.
    anchor = time.monotonic()
    write(sys.stdout.buffer, {"protocol": 3, "runtime": digest})
    signal.alarm(10)
    request = read(sys.stdin.buffer, 512)
    signal.alarm(0)
    if not isinstance(request, dict) or set(request) != {"runtime", "wall_ms"} or request["runtime"] != digest:
        return 75
    ms = request["wall_ms"]
    if type(ms) is not int or not 0 <= ms <= 120_000:
        return 75
    deadline = anchor + ms / 1000
    RUN.mkdir(mode=0o700, exist_ok=True)
    with (RUN / "job.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 73
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return 72
        def expired(_signal, _frame):
            raise Reject(72)
        signal.signal(signal.SIGALRM, expired)
        signal.setitimer(signal.ITIMER_REAL, remaining)
        try:
            return execute(deadline)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Reject as exc:
        sys.exit(exc.status)
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        sys.exit(75)
