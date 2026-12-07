"""Semi-synthetic worlds with a private counterfactual on the same real market blocks."""

from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from platform import python_version
from uuid import UUID

import numpy as np
import polars as pl
import scipy

from .baselines import BASELINE_VERSION, fit_feature_baseline, pearson
from .calibration import CALIBRATION_VERSION, fit_scale
from .dsl import DSL_VERSION, MECHANISMS, evaluate_expression, make_expression
from .realistic_market import (
    BLOCK_HOURS,
    CREDIT,
    DATES,
    FILE_MD5,
    FILE_SHA256,
    FILENAME,
    HOUR,
    POOLS,
    Background,
    boundaries,
    read_panel,
    sample_background,
)
from .worlds import GENERATOR_VERSION as FEATURE_GENERATOR_VERSION
from .worlds import WorldBundle, WorldRejected, build_manifest, generate_features

GENERATOR_VERSION = "realistic-uniswap-v2"
CALIBRATION_BARS = 8192
SCOPE = (
    "The oracle measures the imposed next-bar log-return component. "
    "The simulated market draws centered directional innovations within each historical "
    "activity and volatility state. Predictability of the source market remains unknown. "
    "An uninjected world has no target injection. Strict null FPR is undefined."
)


def build_realistic_manifest(
    *, world_id: UUID, mode: str, observations: pl.DataFrame
) -> dict:
    """Public schema and credits for a newly generated realistic world."""
    manifest = build_manifest(
        world_id=world_id, mode=mode, world_type="realistic", observations=observations
    )
    volume = next(
        column for column in manifest["columns"] if column["name"] == "volume"
    )
    volume.update(
        unit="normalized synthetic volume",
        description="Aggregate simulated event sizes over the current bar, in units of one "
        "mean simulated event. Event counts are sampled from historical pool activity.",
    )
    manifest["attribution"] = {**CREDIT, "creators": list(CREDIT["creators"])}
    return manifest


def _validate_positive_injection(injection: np.ndarray, background: np.ndarray) -> None:
    if (
        not np.isfinite(injection).all()
        or np.ptp(injection) == 0
        or np.array_equal(background + injection, background)
    ):
        raise WorldRejected(
            "Positive target has no representable variation in the injected returns"
        )


def _opaque_ids(rng: np.random.Generator, count: int) -> list[str]:
    raw = rng.bytes(count * 16).hex()
    return [raw[i : i + 32] for i in range(0, len(raw), 32)]


def _prices(bg: Background, returns: np.ndarray) -> dict[str, np.ndarray]:
    log_close = np.log(100.0) + np.cumsum(returns, axis=0)
    if not np.isfinite(log_close).all() or np.abs(log_close).max() > np.log(1e12):
        raise WorldRejected("Reconstructed close outside supported numeric range")
    close = np.exp(log_close)
    previous = np.vstack((np.full(close.shape[1], 100.0), close[:-1]))
    opened = previous * np.exp(bg.gap)
    result = {
        "open": opened,
        "high": np.maximum(opened, close) * bg.upper_wick,
        "low": np.minimum(opened, close) * bg.lower_wick,
        "close": close,
    }
    if result["low"].min() < 1e-12 or result["high"].max() > 1e12:
        raise WorldRejected("Reconstructed OHLC outside supported numeric range")
    return result


def _frame(
    *,
    bg: Background,
    features: Mapping[str, np.ndarray],
    oracle: np.ndarray,
    assets: list[str],
    id_rng: np.random.Generator,
    role: str,
) -> pl.DataFrame:
    n_bars, n_assets = oracle.shape
    # At t we have the market's t-th completed candle. The effect acts on t+1.
    realized = bg.log_return.copy()
    realized[1:] += oracle
    prices = _prices(bg, realized)
    times = np.datetime64("2000-01-01T00", "h") + np.arange(n_bars) * HOUR
    frame = pl.DataFrame(
        {
            "row_id": _opaque_ids(id_rng, n_bars * n_assets),
            "timestamp": pl.Series(
                np.repeat(times, n_assets).astype("datetime64[us]")
            ).dt.replace_time_zone("UTC"),
            "asset_id": np.tile(assets, n_bars),
            **{k: v[:-1].ravel() for k, v in prices.items()},
            "volume": bg.volume[:-1].ravel(),
            **{k: v.ravel() for k, v in features.items()},
        }
    )
    if role != "blind":
        frame = frame.with_columns(pl.Series("target_return", realized[1:].ravel()))
    if role == "private":
        paired = _prices(bg, bg.log_return)
        frame = frame.with_columns(
            pl.Series("oracle", oracle.ravel()),
            pl.Series("background_return", bg.log_return[1:].ravel()),
            *(pl.Series(f"background_{k}", v[:-1].ravel()) for k, v in paired.items()),
        )
    return frame


def generate_realistic(
    *,
    world_id: UUID,
    seed: int,
    mode: str,
    family: str,
    target_ic: float,
    source: str | Path,
    n_bars: int = 8000,
    n_assets: int = 1,
    test_bars: int = 512,
    n_paths: int = 3,
) -> WorldBundle:
    """Generate one paired world calibrated on the hash-pinned Zenodo Parquet file."""
    if not isinstance(world_id, UUID) or type(seed) is not int or seed < 0:
        raise WorldRejected("A UUID and a nonnegative integer seed are required")
    if any(type(n) is not int for n in (n_assets, n_bars, test_bars, n_paths)):
        raise WorldRejected("Panel dimensions must be integers")
    if mode not in DATES or not 1 <= n_assets <= len(POOLS):
        raise ValueError("Expected a training/blind world with 1–4 assets")
    if n_paths < 3 or n_bars < 3 or test_bars < 2:
        raise ValueError(
            "Require at least three visible bars, two test bars and three test paths"
        )
    if (type(target_ic) not in (float, int) or not 0 <= target_ic < 1) or (
        family == "null"
    ) != (target_ic == 0):
        raise ValueError(
            "Use zero target IC for null and positive target IC below one otherwise"
        )
    test_span = np.datetime64(DATES[mode][-1], "h") - np.datetime64(
        DATES[mode][-2], "h"
    )
    if n_paths > int(test_span / HOUR) // (BLOCK_HOURS + 1):
        raise ValueError("Too many paths for disjoint contiguous source windows")
    if (mode, family) not in MECHANISMS:
        raise WorldRejected("Unknown semi-synthetic mode or mechanism family")
    panel = read_panel(source, n_assets)
    dates = boundaries(mode, n_paths)
    domain = np.random.SeedSequence(
        [seed, world_id.int, int(mode == "blind"), 0x41575231]
    )
    mechanism, identities, calibration, *paths = domain.spawn(4 + n_paths)
    expression = make_expression(
        family=family, mode=mode, rng=np.random.default_rng(mechanism)
    )
    assets = sorted(_opaque_ids(np.random.default_rng(identities), n_assets))

    def draw(sequence, start, end, bars):
        market_seed, feature_seed, id_seed = sequence.spawn(3)
        market = sample_background(
            panel, start, end, bars + 1, np.random.default_rng(market_seed)
        )
        features = generate_features(
            np.random.default_rng(feature_seed), bars, n_assets
        )
        scores = evaluate_expression(expression, features)
        return market, features, scores, np.random.default_rng(id_seed)

    def record(role, start, end, market):
        return {
            "role": role,
            "start_utc": str(start),
            "end_utc_exclusive": str(end),
            "sampled_block_starts_utc": market.source_blocks,
        }

    bg, _, scores, _ = draw(calibration, dates[0], dates[1], CALIBRATION_BARS)
    residual = bg.log_return[1:]
    scale = fit_scale(scores, residual, target_ic=target_ic)
    fitted = scale.apply(scores)
    calibration_ic = None
    if target_ic:
        _validate_positive_injection(fitted, residual)
        calibration_ic = pearson(fitted, fitted + residual)
        if calibration_ic is None or not np.isfinite(calibration_ic):
            raise WorldRejected("Positive target has no representable calibration IC")
    windows = [record("calibration", dates[0], dates[1], bg)]

    frames = []
    for i, sequence in enumerate(paths):
        start, end = dates[i + 1 : i + 3]
        bars = n_bars if i == 0 else test_bars
        bg, features, scores, id_rng = draw(sequence, start, end, bars)
        injection = scale.apply(scores)
        if i > 0 and target_ic:
            _validate_positive_injection(injection, bg.log_return[1:])
        frames.append(
            _frame(
                bg=bg,
                features=features,
                oracle=injection,
                assets=assets,
                id_rng=id_rng,
                role=mode if i == 0 else "private",
            )
        )
        windows.append(
            record("observations" if i == 0 else f"test-{i}", start, end, bg)
        )

    observations, *held_out = frames
    manifest = build_realistic_manifest(
        world_id=world_id, mode=mode, observations=observations
    )
    baseline = fit_feature_baseline(observations)
    diagnostics = []
    for path in held_out:
        forecast = baseline.predict(path)
        diagnostics.append(
            {
                "baseline_vs_injection": pearson(forecast, path["oracle"]),
                "baseline_vs_total": pearson(forecast, path["target_return"]),
                "oracle_vs_total": pearson(path["oracle"], path["target_return"]),
            }
        )

    def macro(key):
        values = [item[key] for item in diagnostics]
        return None if any(v is None for v in values) else float(np.mean(values))

    truth = {
        "world_type": "realistic",
        "schema_version": manifest["schema_version"],
        "mechanism_id": MECHANISMS[mode, family],
        "dsl_version": DSL_VERSION,
        "oracle_definition": "The imposed component of the next-bar log return.",
        "oracle_ic": macro("oracle_vs_total"),
        "family": family,
        "has_signal": family != "null",
        "expression": expression,
        "target_ic": target_ic,
        "center": float(scale.center),
        "coefficient": float(scale.coefficient),
        "generator_version": GENERATOR_VERSION,
        "truth_scope": "injected_component_only",
        "background_limitation": SCOPE,
        "strict_fpr_eligible": False,
        "baseline": {
            "version": BASELINE_VERSION,
            "candidate": asdict(baseline),
            "n_paths": n_paths,
            "paths": diagnostics,
            "score_target_ic": macro("baseline_vs_total"),
            "score_oracle_pearson": macro("baseline_vs_injection"),
        },
        "calibration": {
            "rows": fitted.size,
            "total_return_ic": calibration_ic,
            "version": CALIBRATION_VERSION,
            "score_std": scale.score_std,
            "background_std": scale.background_std,
        },
    }
    provenance = {
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "family": family,
        "target_ic": target_ic,
        "rng": "PCG64/SeedSequence-v1",
        "dsl_version": DSL_VERSION,
        "calibration_version": CALIBRATION_VERSION,
        "feature_generator_version": FEATURE_GENERATOR_VERSION,
        "runtime": {
            "python": python_version(),
            "numpy": np.__version__,
            "scipy": scipy.__version__,
            "polars": pl.__version__,
        },
        "world_id": str(world_id),
        "mode": mode,
        "source": FILENAME,
        "source_sha256": FILE_SHA256,
        "publisher_md5": FILE_MD5,
        "attribution": manifest["attribution"],
        "pools": list(POOLS[:n_assets]),
        "asset_ids": assets,
        "temporal_windows": windows,
        "embargo_utc": ["2023-01-01", "2023-02-01"],
        "block_hours": BLOCK_HOURS,
        "background_model": "Fresh zero-mean joint Gaussian log gaps and bodies using reference "
        "block second moments and a transaction-count variance clock. Wick occurrence and "
        "transaction counts are drawn jointly with replacement within the block. "
        "Positive log wick lengths are exponential with their block conditional mean.",
        "volume_model": {
            "source_field": "txCount",
            "event_count": "empirical hourly pool transaction count resampled within the reference block",
            "event_size": "independent exponential, mean 1 normalized synthetic volume unit",
        },
        "n_bars": n_bars,
        "n_assets": n_assets,
        "test_bars": test_bars,
        "n_paths": n_paths,
    }
    return WorldBundle(
        observations=observations,
        paths=held_out,
        truth=truth,
        manifest=manifest,
        provenance=provenance,
    )
