"""Offline correctness checks and AC-04 against the separately retrieved, pinned archive."""

import itertools
import json
import os
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import numpy as np
import polars as pl
import pytest
from alphaworlds_core.dsl import FAMILIES, FEATURE_COLUMNS, evaluate_expression
from alphaworlds_core.realistic import (
    GENERATOR_VERSION,
    _frame,
    build_realistic_manifest,
    generate_realistic,
)
from alphaworlds_core.realistic_market import (
    BLOCK_HOURS,
    CREDIT,
    FILE_SHA256,
    FILENAME,
    HOUR,
    POOLS,
    Background,
    MarketPanel,
    boundaries,
    read_panel,
    sample_background,
)
from alphaworlds_core.worlds import WorldRejected
from scipy.spatial import cKDTree

QA_WORLD = UUID("c1b4d3e8-9016-4ec9-8f82-a26b9afbee43")
PRICE_COLUMNS = ["open", "high", "low", "close"]
AUDIT_WORLD = UUID("f24a1325-5df8-4bf9-8452-71ecd0be8bba")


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
    for field in ("log_return", "gap", "upper_wick", "lower_wick", "volume"):
        np.testing.assert_array_equal(
            getattr(short, field), getattr(first, field)[:200]
        )
    assert len(set(first.source_blocks)) > 5
    for block in first.source_blocks:
        offset = int((np.datetime64(block) - origin).astype(int))
        assert 5 <= offset - 1 < offset + BLOCK_HOURS - 1 < 77
        assert 42 not in range(offset - 1, offset + BLOCK_HOURS)
    with pytest.raises(ValueError, match="No complete"):
        sample_background(
            panel, origin + 28 * HOUR, origin + 56 * HOUR, 20, np.random.default_rng(1)
        )
    bars[:, 1, 3] = bars[:, 1, 0]
    with pytest.raises(ValueError, match="intrabar movement"):
        sample_background(panel, start, end, 1400, np.random.default_rng(5))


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
def test_archive_records_activity_when_token_amounts_are_unavailable(archive, mode):
    start, end = boundaries(mode, 3)[1:3]
    data = pl.read_parquet(archive).filter(pl.col("missing") == 0)
    panel = read_panel(archive, len(POOLS))
    for asset, pool in enumerate(POOLS):
        raw = data.filter(pl.col("pool_name") == pool)
        hours = raw["periodStartUnix"].to_numpy().astype("datetime64[h]")
        visible = (hours >= start) & (hours < end)
        amounts = raw.select("volumeToken0", "volumeToken1").to_numpy()[visible]
        counts = raw["txCount"].to_numpy()[visible]
        assert len(counts) > 5000 and (amounts == 0).all() and (counts > 0).all()
        indices = (hours[visible] - panel.origin).astype(int)
        np.testing.assert_array_equal(panel.bars[indices, asset, 4], counts)


@pytest.mark.parametrize("mode", ["training", "blind"])
def test_positive_target_must_be_representable(archive, mode):
    with pytest.raises(WorldRejected, match="representable"):
        generate_realistic(
            world_id=QA_WORLD,
            seed=4830,
            mode=mode,
            family="linear",
            target_ic=5e-324,
            source=archive,
        )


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
    assert world.manifest == build_realistic_manifest(
        world_id=QA_WORLD, mode=mode, observations=obs
    )
    volume_field = next(c for c in world.manifest["columns"] if c["name"] == "volume")
    assert volume_field["unit"] == "normalized synthetic volume"
    assert volume_field["available_at"] == "bar_close"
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
    assert (
        world.provenance["generator_version"]
        == world.truth["generator_version"]
        == GENERATOR_VERSION
    )
    assert world.provenance["volume_model"]["source_field"] == "txCount"
    json.dumps(world.truth, allow_nan=False)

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

    # Conditional on each reference day, E[aggregate size] = E[txCount] and
    # Var[aggregate size] = Var[txCount] + E[txCount] (unit exponential marks).
    panel = read_panel(archive, 4)
    for frame, window in zip([obs, *world.paths], windows[1:], strict=True):
        volume = frame["volume"].to_numpy().reshape(-1, 4)
        assert np.isfinite(volume).all() and (volume > 0).all()
        starts = np.array(window["sampled_block_starts_utc"], dtype="datetime64[h]")
        indices = (starts - panel.origin).astype(int)[:, None] + np.arange(BLOCK_HOURS)
        activity = panel.bars[indices, :, 4]
        means = np.repeat(activity.mean(axis=1), BLOCK_HOURS, axis=0)[: len(volume)]
        within = np.repeat(activity.var(axis=1), BLOCK_HOURS, axis=0)[: len(volume)]
        assert (
            abs((volume - means).sum(axis=0))
            < 6 * np.sqrt((within + means).sum(axis=0))
        ).all()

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
        assert path["volume"].equals(paired["volume"])
        for col in PRICE_COLUMNS:
            assert path[f"background_{col}"].equals(paired[col], check_names=False)
        for columns in [PRICE_COLUMNS, [f"background_{c}" for c in PRICE_COLUMNS]]:
            o, h, l, c = path.select(columns).to_numpy().T
            assert np.isfinite([o, h, l, c]).all() and (l > 0).all()
            assert (h >= np.maximum(o, c)).all() and (l <= np.minimum(o, c)).all()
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


@pytest.mark.parametrize("mode", ["training", "blind"])
@pytest.mark.parametrize("seed", [7359455, 36519, 98312])
def test_public_flat_candles_do_not_identify_injection(archive, mode, seed):
    for family in FAMILIES:
        # The first seed replays the reported six-family matched comparison.
        # The other two also vary world identity across families.
        world_id = (
            AUDIT_WORLD
            if seed == 7359455
            else uuid5(NAMESPACE_URL, f"flat:{mode}:{seed}:{family}")
        )
        world = generate_realistic(
            world_id=world_id,
            source=archive,
            seed=seed,
            mode=mode,
            family=family,
            target_ic=0 if family == "null" else 0.01,
            n_assets=4,
        )
        for frame in [world.observations, *world.paths]:
            high, low, close = frame.select("high", "low", "close").to_numpy().T
            relative_range = ((high - low) / close).reshape(-1, 4)[1:]
            assert not (relative_range < 1e-12).any(), (mode, seed, family)


def _closed_bar_keys(prices, activity):
    o, h, l, c = prices.T
    return np.column_stack(
        (
            o[1:-1] / c[:-2],
            (h / np.maximum(o, c))[1:-1],
            (l / np.minimum(o, c))[1:-1],
            np.log1p(activity[1:-1]),
        )
    )


@pytest.mark.parametrize("mode", ["training", "blind"])
def test_archive_background_retains_reference_market_statistics(archive, mode):
    world = generate_realistic(
        world_id=AUDIT_WORLD,
        source=archive,
        seed=7359455,
        mode=mode,
        family="null",
        target_ic=0,
        n_assets=4,
    )
    panel = read_panel(archive, 4)
    window = world.provenance["temporal_windows"][1]
    starts = np.array(window["sampled_block_starts_utc"], dtype="datetime64[h]")
    indices = (starts - panel.origin).astype(int)[:, None] + np.arange(BLOCK_HOURS)
    _, high, low, close, _ = np.moveaxis(panel.bars[indices], -1, 0)
    source_returns = np.log(close / panel.bars[indices - 1, :, 3]).reshape(-1, 4)
    source_ranges = np.log(high / low).reshape(-1, 4)

    obs = world.observations
    closes = obs["close"].to_numpy().reshape(-1, 4)
    returns = np.diff(np.log(np.vstack((np.full(4, 100.0), closes))), axis=0)
    ranges = np.log(obs["high"].to_numpy() / obs["low"].to_numpy()).reshape(-1, 4)
    volume = obs["volume"].to_numpy().reshape(-1, 4)
    np.testing.assert_allclose(returns.std(0), source_returns.std(0), rtol=0.12)
    np.testing.assert_allclose(
        np.corrcoef(returns.T), np.corrcoef(source_returns.T), atol=0.1
    )
    np.testing.assert_allclose(
        np.quantile(ranges, 0.95, axis=0),
        np.quantile(source_ranges, 0.95, axis=0),
        rtol=0.2,
    )
    for activity, candle_range in zip(np.log1p(volume).T, ranges.T, strict=True):
        assert np.corrcoef(activity, candle_range)[0, 1] > 0.1


@pytest.mark.parametrize("mode", ["training", "blind"])
@pytest.mark.parametrize("seed", [7359455, 36519, 98312])
def test_public_market_fields_do_not_replay_source_chronology(archive, mode, seed):
    world = generate_realistic(
        world_id=AUDIT_WORLD,
        source=archive,
        seed=seed,
        mode=mode,
        family="linear",
        target_ic=0.01,
    )
    # Give the lookup the correct instrument, quotation and exact source interval.
    # At t its query uses only the current OHLCV and the preceding public close.
    raw = pl.read_parquet(archive).filter(
        pl.col("pool_name") == POOLS[0], pl.col("missing") == 0
    )
    raw = raw.sort("periodStartUnix")
    all_hours = raw["periodStartUnix"].to_numpy().astype("datetime64[h]")
    all_prices = raw.select(PRICE_COLUMNS).to_numpy()
    all_counts = raw["txCount"].to_numpy()
    for frame, window in zip(
        [world.observations, *world.paths],
        world.provenance["temporal_windows"][1:],
        strict=True,
    ):
        start, end = (
            np.datetime64(window["start_utc"]),
            np.datetime64(window["end_utc_exclusive"]),
        )
        inside = (start <= all_hours) & (all_hours < end)
        hours = all_hours[inside]
        consecutive = np.diff(hours) == HOUR
        valid = consecutive[:-1] & consecutive[1:]
        prices = all_prices[inside]
        source = _closed_bar_keys(prices, all_counts[inside])[valid]
        source_returns = np.diff(np.log(prices[:, 3]))[1:][valid]
        source_hours = hours[1:-1][valid]

        public = frame.select(PRICE_COLUMNS).to_numpy()
        query = _closed_bar_keys(public, frame["volume"].to_numpy())
        realized = np.diff(np.log(public[:, 3]))[1:]
        # Privileged dates are used only to grade the old source-hour alignment.
        starts = np.array(window["sampled_block_starts_utc"], dtype="datetime64[h]")
        ordered = (starts[:, None] + np.arange(BLOCK_HOURS) * HOUR).ravel()[
            1 : len(public) - 1
        ]
        block_start = np.repeat(starts, BLOCK_HOURS)[1 : len(public) - 1]
        for fields in ([0], [1], [2], [3], [0, 1, 2], [0, 1, 2, 3]):
            scale = source[:, fields].std(axis=0)
            tree = cKDTree(source[:, fields] / scale)
            _, nearest = tree.query(query[:, fields] / scale)
            assert np.mean(source_hours[nearest] == ordered) < 0.02
            if fields == [0, 1, 2]:
                same_ratios = np.rint(query[:, fields] * 1e9) == np.rint(
                    source[nearest][:, fields] * 1e9
                )
                in_block = (block_start <= source_hours[nearest]) & (
                    source_hours[nearest] < block_start + BLOCK_HOURS * HOUR
                )
                assert not (same_ratios.all(axis=1) & in_block).any()
            # Wide regression margin around v1's 0.85–0.97 held-out total-return IC.
            prediction = source_returns[nearest]
            if np.ptp(prediction) > 0:
                assert abs(np.corrcoef(prediction, realized)[0, 1]) < 0.25
