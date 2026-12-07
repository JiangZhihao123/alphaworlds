import math
from datetime import datetime, timezone

import polars as pl
import pytest

from aw_api import sandbox


def panel():
    return pl.DataFrame({
        "row_id": ["c", "a", "b"],
        "asset_id": ["x", "x", "y"],
        "timestamp": [datetime(2026, 1, day, tzinfo=timezone.utc) for day in (2, 1, 1)],
        "feature_00": [0.4, 0.1, None],
    })


def test_disabled_without_runtime(monkeypatch):
    monkeypatch.delenv("AW_SANDBOX_RUNTIME", raising=False)
    with pytest.raises(sandbox.SandboxError) as exc:
        sandbox.run_python("def predict(history): pass", panel())
    assert exc.value.code == "INTERNAL_RETRYABLE" and exc.value.retryable


@pytest.mark.parametrize("private", ["target_return", "oracle", "private_background", "feature_oracle"])
def test_private_columns_rejected(private):
    with pytest.raises(sandbox.SandboxError) as exc:
        sandbox._wire_frame(panel().with_columns(pl.lit(1.0).alias(private)))
    assert exc.value.retryable


def test_order_and_ids():
    frame, unit = sandbox._wire_frame(panel())
    assert frame["row_id"].to_list() == ["a", "b", "c"]
    assert unit == "us" and frame["timestamp"].dtype == pl.Int64
    for invalid in [panel().with_columns(pl.lit("same").alias("row_id")),
                    panel().with_columns(pl.lit("same").alias("asset_id"))]:
        with pytest.raises(sandbox.SandboxError):
            sandbox._wire_frame(invalid)


@pytest.mark.parametrize("bad", [
    [["a", 1], ["a", 2]], [["a", 1]], [["a", True], ["b", 0]], {"a": 1, "b": 0},
    [["a", math.nan], ["b", 0]], [["a", 10**1000], ["b", 0]], [["c", 1], ["b", 0]],
])
def test_untrusted_scores(bad):
    with pytest.raises(sandbox.SandboxError) as exc:
        sandbox._scores(bad, ["a", "b"])
    assert exc.value.code == "INVALID_SUBMISSION" and not exc.value.retryable


def test_oversize_source_rejected_before_transport():
    with pytest.raises(sandbox.SandboxError) as exc:
        sandbox.run_python("a" * (sandbox.MAX_SOURCE + 1), panel())
    assert exc.value.code == "INVALID_SUBMISSION"


def test_uds_transport_uses_only_a_literal_socket(monkeypatch):
    import socket
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory(dir="/tmp") as directory, socket.socket(socket.AF_UNIX) as listener:
        key = Path(directory, "key")
        pins = Path(directory, "pins")
        key.write_text("unit key fixture")
        pins.write_text("unit host fixture")
        config = {"HOST": "aw-runner-vm", "PORT": "22", "RUNTIME": "sha256:" + "1" * 64,
                  "KEY": str(key), "KNOWN_HOSTS": str(pins)}
        for name, value in config.items():
            monkeypatch.setenv("AW_SANDBOX_" + name, value)
        path = directory + "/broker.sock"
        listener.bind(path)
        monkeypatch.setenv("AW_SANDBOX_SOCKET", path)
        assert "-oProxyCommand=/usr/bin/nc -U " + path in sandbox._settings()[1]
        assert sandbox.configured_runtime() == config["RUNTIME"]
        monkeypatch.setenv("AW_SANDBOX_SOCKET", "/bad name.sock")
        with pytest.raises(sandbox.SandboxError) as exc:
            sandbox._settings()
        assert exc.value.retryable


def test_broker_rejects_wrong_id_before_releasing_next_group(monkeypatch):
    import importlib.util
    import io
    import json
    from pathlib import Path
    from types import SimpleNamespace

    path = Path(__file__).resolve().parents[2] / "workers/sandbox-runner/broker.py"
    spec = importlib.util.spec_from_file_location("aw_test_broker", path)
    broker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(broker)
    groups = [[["current", "x", 1]], [["future", "x", 2]]]
    inbound = io.BytesIO((json.dumps({"seq": 0, "groups": groups}) + "\n").encode())
    monkeypatch.setattr(broker, "sys", SimpleNamespace(
        stdin=SimpleNamespace(buffer=inbound), stdout=SimpleNamespace(buffer=io.BytesIO())))
    child = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(b'[["wrong",1]]\n'))
    with pytest.raises(broker.Reject) as exc:
        broker.stream_groups(child, ["row_id", "asset_id", "timestamp"])
    assert exc.value.status == 65
    assert json.loads(child.stdin.getvalue()) == groups[0]


def test_shared_deadline_includes_setup_and_prevents_starting_another_path(monkeypatch):
    import time

    calls = []
    def stalled_transport():
        calls.append(True)
        return "sha256:" + "0" * 64, ["/bin/sleep", "3"]

    monkeypatch.setattr(sandbox, "_settings", stalled_transport)
    deadline = time.monotonic() + 0.25
    for _ in range(2):
        with pytest.raises(sandbox.SandboxError) as exc:
            sandbox.run_python("pass", panel(), deadline=deadline)
        assert exc.value.code == "RESOURCE_LIMIT"
    assert len(calls) == 1
    assert time.monotonic() - deadline < 1


def test_runtime_pin_is_validated_before_freezing(monkeypatch):
    monkeypatch.setenv("AW_SANDBOX_RUNTIME", "unverified")
    with pytest.raises(sandbox.SandboxError) as exc:
        sandbox.configured_runtime()
    assert exc.value.code == "INTERNAL_RETRYABLE"
