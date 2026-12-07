"""Offline correctness checks and AC-04 against the separately retrieved, pinned archive."""

import itertools
import json
import os
from pathlib import Path
from uuid import UUID

import numpy as np
import polars as pl
import pytest
from alphaworlds_core.dsl import FEATURE_COLUMNS, evaluate_expression
from alphaworlds_core.realistic import _frame, generate_realistic
from alphaworlds_core.realistic_market import (
    BLOCK_HOURS,
    CREDIT,
    FILE_SHA256,
    FILENAME,
    HOUR,
    Background,
    MarketPanel,
    boundaries,
    read_panel,
    sample_background,
)

QA_WORLD = UUID("c1b4d3e8-9016-4ec9-8f82-a26b9afbee43")
PRICE_COLUMNS = ["open", "high", "low", "close"]


def test_only_pinned_archive_is_accepted(tmp_path):
    source = tmp_path / FILENAME
    source.write_bytes(b"not a licensed snapshot")
    with pytest.raises(ValueError, match="Unexpected bytes"):
        read_panel(source, 1)


def test_sampling_respects_gaps_and_previous_close_in_domain():
    # A hand-built unit-test input with two valid runs and no real market data.
    origin = np.datetime64("2020-01-01", "h")
    bars = np.broadcast_to([100.0, 105.0, 95.0, 101.0, 4.0], (82, 2, 5)).copy()
    bars[42, 1] = np.nan
    panel = MarketPanel(origin, bars)
    start, end = origin + 5 * HOUR, origin + 77 * HOUR
    first = sample_background(panel, start, end, 1400, np.random.default_rng(5))
    second = sample_background(panel, start, end, 1400, np.random.default_rng(5))
    assert np.array_equal(first.log_return, second.log_return)
    short = sample_background(panel, start, end, 200, np.random.default_rng(5))
    np.testing.assert_array_equal(short.log_return, first.log_return[:200])
    np.testing.assert_array_equal(short.volume, first.volume[:200])
    assert len(set(first.source_blocks)) > 5
    for block in first.source_blocks:
        offset = int((np.datetime64(block) - origin).astype(int))
        assert 5 <= offset - 1 < offset + BLOCK_HOURS - 1 < 77
        assert 42 not in range(offset - 1, offset + BLOCK_HOURS)
    with pytest.raises(ValueError, match="No complete"):
        sample_background(
            panel, origin + 28 * HOUR, origin + 56 * HOUR, 20, np.random.default_rng(1)
        )


def test_rebuild_and_injection_affect_only_future_candles():
    shape = (7, 1)
    bg = Background(
        np.array([0.02, -0.01, 0.03, 0, -0.02, 0.01, 0.02])[:, None],
        np.zeros(shape),
        np.full(shape, 1.02),
        np.full(shape, 0.98),
        np.ones(shape),
        [],
    )
    oracle = np.zeros((6, 1))
    features = {"feature_00": np.ones((6, 1))}

    def write():
        return _frame(
            bg=bg,
            features=features,
            oracle=oracle,
            assets=["a"],
            id_rng=np.random.default_rng(1),
            role="private",
        )

    bg_frame = write()
    oracle[2] = 0.07
    positive = write()
    assert (
        positive.select(PRICE_COLUMNS)
        .head(3)
        .equals(bg_frame.select(PRICE_COLUMNS).head(3))
    )
    assert positive["close"][3] > bg_frame["close"][3]
    np.testing.assert_allclose(
        positive["target_return"] - positive["background_return"],
        oracle.ravel(),
        atol=1e-15,
    )
    np.testing.assert_allclose(
        np.diff(np.log(positive["close"])), positive["target_return"][:-1], atol=1e-14
    )
    for name in PRICE_COLUMNS:
        assert positive[f"background_{name}"].equals(bg_frame[name], check_names=False)


def test_global_calendar_is_fixed_across_seeds_assets_and_path_counts():
    train = boundaries("training", 3)
    blind = boundaries("blind", 5)
    assert np.diff(train).min() > np.timedelta64(BLOCK_HOURS, "h")
    assert np.diff(blind).min() > np.timedelta64(BLOCK_HOURS, "h")
    assert blind[0] - train[-1] == np.timedelta64(31, "D")
    assert train[:3] == boundaries("training", 7)[:3]
    assert blind[:3] == boundaries("blind", 3)[:3]


@pytest.fixture(scope="module")
def archive():
    requested = os.environ.get("ALPHAWORLDS_MARKET_SOURCE")
    path = (
        Path(requested)
        if requested
        else Path(__file__).resolve().parents[2] / "data" / FILENAME
    )
    if not requested and not path.is_file():
        pytest.skip(
            "AC-04 requires the separate licensed archive from scripts/import_market_data.py"
        )
    return path


@pytest.mark.parametrize("mode", ["training", "blind"])
def test_archive_paired_worlds_and_replay(archive, mode):
    kwargs = {
        "world_id": QA_WORLD,
        "seed": 4830,
        "mode": mode,
        "source": archive,
        "n_assets": 4,
        "n_bars": 8000,
        "test_bars": 512,
    }
    world = generate_realistic(family="interaction", target_ic=0.10, **kwargs)
    replay = generate_realistic(family="interaction", target_ic=0.10, **kwargs)
    null = generate_realistic(family="null", target_ic=0, **kwargs)
    obs = world.observations
    assert obs.equals(replay.observations)
    assert world.truth == replay.truth and world.provenance == replay.provenance
    assert all(a.equals(b) for a, b in zip(world.paths, replay.paths, strict=True))
    assert len(world.paths) == 3
    assert obs.height == 32_000 and obs["row_id"].n_unique() == obs.height
    assert obs.schema["timestamp"] == pl.Datetime("us", "UTC")
    assert obs.sort("timestamp", "asset_id").equals(obs)
    assert ("target_return" in obs.columns) == (mode == "training")
    assert not any(c == "oracle" or c.startswith("background_") for c in obs.columns)
    assert obs.select("row_id", "asset_id", *FEATURE_COLUMNS, "volume").equals(
        null.observations.select("row_id", "asset_id", *FEATURE_COLUMNS, "volume")
    )
    assert world.manifest["world_type"] == "realistic"
    assert world.manifest["attribution"] == CREDIT
    public_manifest = json.dumps(world.manifest)
    for key in (
        "sampled_block_starts",
        "expression",
        "coefficient",
        "target_ic",
        FILE_SHA256,
    ):
        assert key not in public_manifest
    assert world.truth["truth_scope"] == "injected_component_only"
    assert null.truth["strict_fpr_eligible"] is False
    assert all(
        p["baseline_vs_injection"] is None for p in null.truth["baseline"]["paths"]
    )
    assert world.provenance["source_sha256"] == FILE_SHA256

    windows = world.provenance["temporal_windows"]
    assert len(windows) == 5
    for a, b in itertools.pairwise(windows):
        assert np.datetime64(a["end_utc_exclusive"]) <= np.datetime64(b["start_utc"])
    for window in windows:
        for block in window["sampled_block_starts_utc"]:
            hour = np.datetime64(block, "h")
            assert np.datetime64(window["start_utc"]) <= hour - HOUR
            assert hour + BLOCK_HOURS * HOUR <= np.datetime64(
                window["end_utc_exclusive"]
            )

    all_ids = set(obs["row_id"])
    for path, paired in zip(world.paths, null.paths, strict=True):
        assert path.height == 2048 and path["row_id"].n_unique() == 2048
        assert all_ids.isdisjoint(path["row_id"])
        all_ids.update(path["row_id"])
        assert path["target_return"].is_finite().all() and path["oracle"].std() > 0
        assert path["background_return"].equals(
            paired["target_return"], check_names=False
        )
        assert (paired["oracle"] == 0).all()
        for col in PRICE_COLUMNS:
            assert path[f"background_{col}"].equals(paired[col], check_names=False)
        for columns in [PRICE_COLUMNS, [f"background_{c}" for c in PRICE_COLUMNS]]:
            o, h, l, c = path.select(columns).to_numpy().T
            assert np.isfinite([o, h, l, c]).all() and (l > 0).all()
            assert (h >= np.maximum(o, c)).all() and (l <= np.minimum(o, c)).all()
        assert (path["volume"] >= 0).all()
        np.testing.assert_allclose(
            path["target_return"] - path["background_return"],
            path["oracle"],
            atol=1e-15,
        )
        features = {
            col: path[col].to_numpy().reshape(512, 4) for col in FEATURE_COLUMNS
        }
        raw = evaluate_expression(world.truth["expression"], features)
        recovered = (raw - world.truth["center"]) * world.truth["coefficient"]
        np.testing.assert_array_equal(path["oracle"], recovered.ravel())
        for _, asset in path.group_by("asset_id", maintain_order=True):
            np.testing.assert_allclose(
                np.diff(np.log(asset["close"])), asset["target_return"][:-1], atol=1e-13
            )
            np.testing.assert_allclose(
                np.diff(np.log(asset["background_close"])),
                asset["background_return"][:-1],
                atol=1e-13,
            )
