"""Opt in only for the dedicated qualification host, using its forced-command key."""

import os
from datetime import datetime, timedelta, timezone

import polars as pl
import pytest

from aw_api.sandbox import SandboxError, run_python

pytestmark = pytest.mark.skipif(os.getenv("AW_SANDBOX_CONFORMANCE") != "1",
                                reason="requires an isolated, provisioned runsc host")


def observations(days=(2, 1, 1)):
    names = ["a", "b", "c"][:len(days)]
    return pl.DataFrame({
        "row_id": names, "asset_id": ["x", "x", "y"][:len(days)],
        "timestamp": [datetime(2026, 1, day, tzinfo=timezone.utc) for day in days],
        "feature_00": [8.0, None, 9.0][:len(days)],
    })


def test_history_and_cross_section():
    source = """
import polars as pl
def predict(history):
    assert set(history.columns) == {"row_id", "asset_id", "timestamp", "feature_00"}
    assert history.schema["timestamp"].time_zone == "UTC"
    if history.height == 2:
        assert history["row_id"].to_list() == ["b", "c"]
    return history.select("row_id", pl.lit(float(history.height)).alias("score"))
"""
    result = run_python(source, observations())
    assert result.rows() == [("b", 2.0), ("c", 2.0), ("a", 3.0)]


def test_isolation_and_new_task(monkeypatch):
    monkeypatch.setenv("AW_TRUSTED_SENTINEL", "test-only")
    source = """
import errno, os, resource, socket
from pathlib import Path
import polars as pl
def predict(history):
    assert os.geteuid() == 65534 and os.getegid() == 65534
    assert "AW_TRUSTED_SENTINEL" not in os.environ
    assert not any(k.startswith(("AW_SANDBOX", "AWS_", "SSH_")) for k in os.environ)
    for path in ("/opt/aw-evaluator/runtime", "/etc/aw-evaluator-dedicated",
                 "/run/docker.sock", "/root/aw-build", "/mnt/lima-cidata"):
        try:
            assert not Path(path).exists()
        except PermissionError:
            pass
    try:
        Path("/opt/readonly-test").touch()
    except OSError as exc:
        assert exc.errno in (errno.EROFS, errno.EACCES)
    else:
        raise AssertionError
    assert os.statvfs("/").f_flag & os.ST_RDONLY
    space = os.statvfs("/tmp")
    assert space.f_blocks * space.f_frsize == 64 * 1024 * 1024
    assert not Path("/etc/resolv.conf").read_text().strip()
    with socket.socket() as sock:
        sock.settimeout(1)
        assert sock.connect_ex(("192.0.2.1", 9)) == errno.ENETUNREACH
    assert resource.getrlimit(resource.RLIMIT_NOFILE) == (128,128)
    assert resource.getrlimit(resource.RLIMIT_NPROC) == (64,64)
    assert "CapEff:\\t0000000000000000" in Path("/proc/self/status").read_text()
    marker = Path("/tmp/previous-test")
    assert not marker.exists()
    marker.write_text("ephemeral")
    return history.select("row_id", pl.lit(1.0).alias("score"))
"""
    for _ in range(2):
        assert run_python(source, observations((1,))).rows() == [("a", 1.0)]


@pytest.mark.parametrize(("source", "code"), [
    ("def invalid(", "INVALID_SUBMISSION"),
    ("import os\ndef predict(h): os._exit(7)", "INVALID_SUBMISSION"),
    ("import polars as pl\ndef predict(h): return h.select('row_id',pl.lit(float('nan')).alias('score'))",
     "INVALID_SUBMISSION"),
    ("import polars as pl\ndef predict(h): return h.select(pl.lit('unknown').alias('row_id'),"
     "pl.lit(1.).alias('score'))", "INVALID_SUBMISSION"),
    ("def predict(h): print('a' * 20000, flush=True)", "RESOURCE_LIMIT"),
])
def test_invalid_or_over_budget(source, code):
    with pytest.raises(SandboxError) as exc:
        run_python(source, observations((1,)))
    assert exc.value.code == code and not exc.value.retryable


def test_oversized_memory_request():
    # One finite allocation in a qualified 1 GiB cgroup on the 2 GiB disposable VM.
    with pytest.raises(SandboxError) as exc:
        run_python("def predict(h): return bytearray(b'x') * (1100 * 1024 * 1024)", observations((1,)))
    assert exc.value.code == "RESOURCE_LIMIT"


def test_wall_clock():
    with pytest.raises(SandboxError) as exc:
        run_python("import time\ndef predict(h): time.sleep(125)", observations((1,)))
    assert exc.value.code == "RESOURCE_LIMIT"


def test_future_bytes_stay_outside_the_sandbox_pipe():
    # Forty timestamps cross the transport batch boundary. A buffered or OS-level
    # lookahead is detectable even if the advertised history view is truncated.
    begin = datetime(2026, 1, 1, tzinfo=timezone.utc)
    frame = pl.DataFrame({"row_id": [str(i) for i in range(40)], "asset_id": ["x"] * 40,
                         "timestamp": [begin + timedelta(hours=i) for i in range(40)]})
    source = """
import os, sys, select, polars as pl
def predict(h):
    fd = sys.stdin.fileno()
    assert not select.select([fd], [], [], 0.005)[0]
    os.set_blocking(fd, False)
    try:
        assert not sys.stdin.buffer.peek(1)
    finally:
        os.set_blocking(fd, True)
    assert h["row_id"][-1] == str(h.height - 1)
    return h.tail(1).select("row_id", pl.lit(float(h.height)).alias("score"))
"""
    assert run_python(source, frame)["score"].to_list() == list(range(1, 41))


def test_shared_wall_budget_across_two_actual_paths():
    import time

    deadline = time.monotonic() + 4.5
    quick = 'import polars as pl\ndef predict(h): return h.select("row_id", pl.lit(1.).alias("score"))'
    assert run_python(quick, observations((1,)), deadline=deadline).rows() == [("a", 1.0)]
    with pytest.raises(SandboxError) as exc:
        run_python("import time\ndef predict(h): time.sleep(12)", observations((1,)), deadline=deadline)
    assert exc.value.code == "RESOURCE_LIMIT"
    assert time.monotonic() - deadline < 1


def test_competing_normal_job_reports_busy_then_recovers(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from aw_api import sandbox

    started = Event()
    parse_scores = sandbox._scores
    def first_receipt(message, ids):
        accepted = parse_scores(message, ids)
        started.set()
        return accepted
    monkeypatch.setattr(sandbox, "_scores", first_receipt)
    begin = datetime(2026, 1, 1, tzinfo=timezone.utc)
    frame = pl.DataFrame({"row_id": [str(i) for i in range(33)], "asset_id": ["x"] * 33,
                         "timestamp": [begin + timedelta(hours=i) for i in range(33)]})
    source = """
import time, polars as pl
def predict(h):
    if h.height == 33:
        time.sleep(2)
    return h.tail(1).select("row_id", pl.lit(1.).alias("score"))
"""
    with ThreadPoolExecutor(max_workers=1) as pool:
        first_job = pool.submit(run_python, source, frame)
        assert started.wait(8)
        with pytest.raises(sandbox.SandboxBusy) as busy:
            run_python(source, observations((1,)))
        assert busy.value.code == "RUNNER_BUSY" and busy.value.retryable
        assert first_job.result().height == 33
    assert run_python(source, observations((1,))).height == 1
