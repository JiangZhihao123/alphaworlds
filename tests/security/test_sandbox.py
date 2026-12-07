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


def test_uds_transport_uses_only_a_literal_socket(monkeypatch, tmp_path):
    key = tmp_path / "key"
    pins = tmp_path / "pins"
    key.touch()
    pins.touch()
    config = {"HOST": "aw-runner-vm", "PORT": "22", "RUNTIME": "sha256:" + "1"*64,
              "KEY": str(key), "KNOWN_HOSTS": str(pins), "SOCKET": "/run/aw-runner/socket/broker.sock"}
    for name, value in config.items():
        monkeypatch.setenv("AW_SANDBOX_" + name, value)
    assert "-oProxyCommand=/usr/bin/nc -U /run/aw-runner/socket/broker.sock" in sandbox._settings()[1]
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
