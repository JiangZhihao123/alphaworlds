"""Controlled financial worlds. Only WorldBundle.observations is a public dataset."""

import platform
from dataclasses import asdict, dataclass
from numbers import Real
from uuid import UUID

import numpy as np
import polars as pl
import scipy
from scipy.signal import lfilter

from .baselines import BASELINE_VERSION, fit_feature_baseline, pearson
from .calibration import CALIBRATION_BARS, CALIBRATION_PATHS, CALIBRATION_VERSION, SignalScale, fit_scale
from .dsl import DSL_VERSION, FEATURE_COLUMNS, MECHANISMS, evaluate_expression, make_expression

GENERATOR_VERSION = "controlled/1"
SCHEMA_VERSION = "1.0"
_UTC = pl.Datetime("us", "UTC")
_HOUR_US = 3_600_000_000
_START_US = 1_577_836_800_000_000  # 2020-01-01 UTC, an arbitrary synthetic clock
_OBSERVABLE = ("row_id", "timestamp", "asset_id", "open", "high", "low", "close", "volume", *FEATURE_COLUMNS)
_PRICE_FLOOR, _PRICE_CEILING = 1e-12, 1e12


@dataclass
class WorldBundle:
    observations: pl.DataFrame
    paths: list[pl.DataFrame]
    truth: dict
    manifest: dict
    provenance: dict


class WorldRejected(ValueError):
    """A worker must record this reason and withhold the world from the pool."""


def generate_features(
    rng: np.random.Generator,
    n_bars: int,
    n_assets: int = 1,
    *,
    order: np.ndarray | None = None,
) -> dict[str, np.ndarray]:
    """Dimensionless exogenous panel with persistence, shared shocks and noisy proxies."""
    burn = 64
    shocks = rng.standard_normal((n_bars + burn, n_assets + 1, len(FEATURE_COLUMNS)))
    # All drivers are standardized in population; no future-dependent sample normalization.
    innovations = 0.45 * shocks[:, :1] + np.sqrt(1 - 0.45**2) * shocks[:, 1:]
    for columns, persistence in ((slice(0, 16), 0.78), (slice(16, 32), 0.35)):
        innovations[:, :, columns] = lfilter(
            [np.sqrt(1 - persistence**2)],
            [1, -persistence],
            innovations[:, :, columns],
            axis=0,
        )
    panel = innovations[burn:]
    panel[:, :, 24:] = 0.78 * panel[:, :, :8] + np.sqrt(1 - 0.78**2) * panel[:, :, 24:]
    indices = range(len(FEATURE_COLUMNS)) if order is None else order
    return {name: panel[:, :, i] for name, i in zip(FEATURE_COLUMNS, indices, strict=True)}


_COLUMN_INFO = {
    "row_id": ("identifier", "Opaque row identifier, unique across paths."),
    "timestamp": ("UTC", "Close time of the current synthetic hourly bar."),
    "asset_id": ("identifier", "Opaque synthetic asset identifier."),
    "open": ("price", "Opening price of the current bar."),
    "high": ("price", "High price of the current bar."),
    "low": ("price", "Low price of the current bar."),
    "close": ("price", "Closing price of the current bar."),
    "volume": ("base asset", "Nonnegative volume over the current bar."),
    "funding_rate": ("fraction", "Funding rate observable by the close of this bar."),
    "open_interest": ("contracts", "Open interest observable by the close of this bar."),
    "target_return": ("log return", "Historical label, log(close[t+1]/close[t]) for the same asset."),
}


def build_manifest(*, world_id: UUID, mode: str, world_type: str, observations: pl.DataFrame) -> dict:
    """Build only the public projection. Storage adds byte_size and sha256 after writing."""
    if mode not in ("training", "blind") or world_type not in ("controlled", "realistic"):
        raise ValueError("unknown public world type or mode")
    required = set(_OBSERVABLE)
    if mode == "training":
        required.add("target_return")
    fields = set(observations.columns)
    if not required <= fields <= required | {"funding_rate", "open_interest"}:
        raise WorldRejected("observations do not match the public column allowlist")
    columns = []
    for name, dtype in observations.schema.items():
        unit, description = _COLUMN_INFO.get(name, ("dimensionless", "Observable candidate factor."))
        columns.append(
            {
                "name": name,
                "dtype": str(dtype),
                "unit": unit,
                "description": description,
                "nullable": False,
                "available_at": "next_bar_close" if name == "target_return" else "bar_close",
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "world_id": str(world_id),
        "mode": mode,
        "world_type": world_type,
        "frequency": "1h",
        "target_horizon": 1,
        "row_count": observations.height,
        "asset_count": observations["asset_id"].n_unique(),
        "columns": columns,
        "temporal_rules": {
            "timezone": "UTC",
            "ordering": ["timestamp", "asset_id"],
            "as_of": "Predict the next log return using observables through this bar close.",
            "missing": "All listed columns are complete.",
        },
        "predictor_contract": {
            "version": "1.0",
            "input": "observable_history_through_t",
            "output_columns": ["row_id", "score"],
        },
        "evaluation_rules": {"aggregation": "path_macro_average", "cost_bps_per_side": 10.0},
    }


@dataclass(frozen=True)
class _Streams:
    world_id: UUID
    seed: int
    mode: str

    def rng(self, domain: int, path: int, component: int) -> np.random.Generator:
        key = (1, int(self.mode == "blind"), domain, path, component)
        seq = np.random.SeedSequence([self.seed, self.world_id.int], spawn_key=key)
        return np.random.Generator(np.random.PCG64(seq))


# Stable stream addresses; requesting a longer observation or another hidden path
# does not advance a shared RNG or change the calibration or existing paths.
_CONFIG, _CALIBRATION, _OBSERVATION, _TEST = range(4)
_EXPRESSION, _LAYOUT, _IDS, _FEATURES, _REGIMES, _VOL, _NOISE, _PRICE, _CANDLES = range(9)


def _opaque_ids(rng: np.random.Generator, n: int) -> list[str]:
    raw = rng.bytes(16 * n).hex()
    return [raw[i : i + 32] for i in range(0, len(raw), 32)]


def _regime(rng: np.random.Generator, bars: int, mode: str) -> np.ndarray:
    regime = np.empty(bars)
    pos, level = 0, int(rng.integers(2))
    while pos < bars:
        if mode == "training":
            duration = int(rng.geometric(1 / (27 if level else 75)))
        else:
            low, high = (11, 43) if level else (42, 109)
            duration = int(rng.integers(low, high + 1))
        regime[pos : pos + duration] = level
        pos += duration
        level = 1 - level
    return regime


@dataclass
class _Market:
    features: dict[str, np.ndarray]
    sigma: np.ndarray
    noise: np.ndarray
    regime: np.ndarray


def _market(streams: _Streams, domain: int, path: int, bars: int, assets: int, order: np.ndarray) -> _Market:
    features = generate_features(streams.rng(domain, path, _FEATURES), bars, assets, order=order)
    regime = _regime(streams.rng(domain, path, _REGIMES), bars, streams.mode)
    log_vol = lfilter(
        [0.21], [1, -0.975], streams.rng(domain, path, _VOL).standard_normal((bars, assets)), axis=0
    )
    sigma = (0.0035 + 0.0045 * regime[:, None]) * np.exp(0.32 * np.tanh(log_vol))
    # Each t(6) innovation has unit variance after scaling. All innovations are
    # independent of the sigma and features available when the prediction is made.
    eps = streams.rng(domain, path, _NOISE).standard_t(6, size=(bars, assets + 1)) * np.sqrt(4 / 6)
    noise = sigma * (0.5 * eps[:, :1] + np.sqrt(0.75) * eps[:, 1:])
    return _Market(features, sigma, noise, regime)


def _calibrate(
    streams: _Streams, expression: dict, target_ic: float, assets: int, order: np.ndarray
) -> SignalScale:
    scores, backgrounds = [], []
    for i in range(CALIBRATION_PATHS):
        market = _market(streams, _CALIBRATION, i, CALIBRATION_BARS, assets, order)
        scores.append(evaluate_expression(expression, market.features).ravel())
        backgrounds.append(market.noise.ravel())
    try:
        return fit_scale(np.concatenate(scores), np.concatenate(backgrounds), target_ic=target_ic)
    except ValueError as exc:
        raise WorldRejected(f"invalid independent calibration: {exc}") from exc


def _frame(
    streams: _Streams,
    domain: int,
    path: int,
    bars: int,
    asset_ids: list[str],
    order: np.ndarray,
    expression: dict,
    scale: SignalScale,
) -> pl.DataFrame:
    n_assets = len(asset_ids)
    market = _market(streams, domain, path, bars, n_assets, order)
    oracle = scale.apply(evaluate_expression(expression, market.features))
    target = oracle + market.noise
    log_close = np.empty_like(target)
    log_close[0] = np.log(streams.rng(domain, path, _PRICE).uniform(60, 180, n_assets))
    log_close[1:] = log_close[0] + np.cumsum(target[:-1], axis=0)
    if (
        not np.isfinite(log_close).all()
        or log_close.min() < np.log(_PRICE_FLOOR)
        or log_close.max() > np.log(_PRICE_CEILING)
    ):
        raise WorldRejected("synthetic price outside the supported numeric range")
    close = np.exp(log_close)
    opening = np.vstack([close[:1], close[:-1]])
    candles = streams.rng(domain, path, _CANDLES).standard_normal((bars, n_assets, 3))
    high = np.maximum(opening, close) * np.exp(0.35 * market.sigma * np.abs(candles[:, :, 0]))
    low = np.minimum(opening, close) * np.exp(-0.35 * market.sigma * np.abs(candles[:, :, 1]))
    realized_move = np.abs(np.log(close / opening))
    volume = np.exp(
        8
        + 0.4 * market.regime[:, None]
        + 0.22 * np.minimum(realized_move / market.sigma, 6)
        + 0.35 * candles[:, :, 2]
    )
    data = {
        "row_id": _opaque_ids(streams.rng(domain, path, _IDS), bars * n_assets),
        "timestamp": pl.Series(np.repeat(_START_US + np.arange(bars) * _HOUR_US, n_assets), dtype=_UTC),
        "asset_id": np.tile(asset_ids, bars),
        "open": opening.ravel(),
        "high": high.ravel(),
        "low": low.ravel(),
        "close": close.ravel(),
        "volume": volume.ravel(),
        **{name: values.ravel() for name, values in market.features.items()},
    }
    if domain == _TEST or streams.mode == "training":
        data["target_return"] = target.ravel()
    if domain == _TEST:
        data["oracle"] = oracle.ravel()
    return pl.DataFrame(data)


def validate_controlled(bundle: WorldBundle) -> None:
    """Check the in-memory artifact before storage can publish a READY world."""
    config = bundle.provenance["config"]
    public = bundle.observations
    expected_manifest = build_manifest(
        world_id=UUID(config["world_id"]), mode=config["mode"], world_type="controlled", observations=public
    )
    if bundle.manifest != expected_manifest or len(bundle.paths) != config["n_paths"]:
        raise WorldRejected("public manifest or hidden path count differs from the configuration")
    family = config["family"]
    metadata = {
        "world_type": "controlled",
        "family": family,
        "has_signal": family != "null",
        "target_ic": config["target_ic"],
        "mechanism_id": MECHANISMS[config["mode"], family],
        "generator_version": GENERATOR_VERSION,
        "dsl_version": DSL_VERSION,
    }
    if any(bundle.truth.get(key) != value for key, value in metadata.items()):
        raise WorldRejected("truth metadata disagrees with the frozen generation configuration")
    assets = config["n_assets"]
    first_assets = public["asset_id"].head(assets)
    asset_ids = first_assets.to_list()
    if (
        first_assets.dtype != pl.String
        or not first_assets.str.contains(r"^[0-9a-f]{32}$").fill_null(False).all()
        or len(set(asset_ids)) != assets
        or sorted(asset_ids) != asset_ids
    ):
        raise WorldRejected("invalid ordered asset identifiers")
    seen_rows = set()
    for i, frame in enumerate((public, *bundle.paths)):
        hidden = i > 0
        bars = config["test_bars"] if hidden else config["n_bars"]
        names = list(_OBSERVABLE)
        if hidden or config["mode"] == "training":
            names.append("target_return")
        if hidden:
            names.append("oracle")
        schema = {k: pl.Float64 for k in names}
        schema.update(row_id=pl.String, asset_id=pl.String, timestamp=_UTC)
        if frame.columns != names or dict(frame.schema) != schema or frame.height != bars * assets:
            raise WorldRejected("path schema or dimensions differ from contract")
        if any(frame.null_count().row(0)):
            raise WorldRejected("unexpected missing values")
        numeric = [name for name in names if schema[name] == pl.Float64]
        if not all(frame.select(pl.col(numeric).is_finite().all()).row(0)):
            raise WorldRejected("non-finite numeric value")
        if not frame["row_id"].str.contains(r"^[0-9a-f]{32}$").all():
            raise WorldRejected("row identifiers do not have the opaque ID format")
        row_ids = set(frame["row_id"].to_list())
        if len(row_ids) != frame.height or not seen_rows.isdisjoint(row_ids):
            raise WorldRejected("duplicate or overlapping row identifiers")
        seen_rows.update(row_ids)
        timestamps = frame["timestamp"].cast(pl.Int64).to_numpy().reshape(bars, assets)
        if np.any(timestamps != timestamps[:, :1]) or np.any(np.diff(timestamps[:, 0]) != _HOUR_US):
            raise WorldRejected("invalid hourly UTC panel")
        if np.any(frame["asset_id"].to_numpy().reshape(bars, assets) != asset_ids):
            raise WorldRejected("asset panel order changed within or across paths")
        opening, high, low, close, volume = (
            frame[name].to_numpy() for name in ("open", "high", "low", "close", "volume")
        )
        if (
            np.any(low < _PRICE_FLOOR)
            or np.any(high > _PRICE_CEILING)
            or np.any(volume < 0)
            or np.any(high < np.maximum(opening, close))
            or np.any(low > np.minimum(opening, close))
        ):
            raise WorldRejected("inconsistent OHLCV or price outside numeric bounds")
        close = close.reshape(bars, assets)
        if not np.array_equal(opening.reshape(bars, assets)[1:], close[:-1]):
            raise WorldRejected("open does not match the previous close")
        if "target_return" in names:
            targets = frame["target_return"].to_numpy().reshape(bars, assets)
            if not np.allclose(np.diff(np.log(close), axis=0), targets[:-1], atol=2e-13, rtol=0):
                raise WorldRejected("next-bar label does not match the price path")
        if hidden:
            oracle = frame["oracle"].to_numpy()
            features = {name: frame[name].to_numpy().reshape(bars, assets) for name in FEATURE_COLUMNS}
            score = evaluate_expression(bundle.truth["expression"], features).ravel()
            rebuilt = bundle.truth["coefficient"] * (score - bundle.truth["center"])
            if not np.array_equal(rebuilt, oracle):
                raise WorldRejected("oracle differs from its observable expression")
            if config["family"] == "null" and np.any(oracle != 0):
                raise WorldRejected("nonzero conditional mean in null")
            if config["family"] != "null" and np.ptp(oracle) == 0:
                raise WorldRejected("degenerate oracle in a positive path")


def _macro(values: list[float | None]) -> float | None:
    if any(value is None for value in values):
        return None
    return float(np.mean(values))


def generate_controlled(
    *,
    world_id: UUID,
    seed: int,
    mode: str,
    family: str,
    target_ic: float,
    n_bars: int = 8000,
    n_assets: int = 1,
    test_bars: int = 512,
    n_paths: int = 3,
) -> WorldBundle:
    """Generate and validate a controlled world; the caller supplies the opaque UUID."""
    if not isinstance(world_id, UUID) or type(seed) is not int or seed < 0:
        raise WorldRejected("a UUID and a nonnegative integer seed are required")
    if (mode, family) not in MECHANISMS:
        raise WorldRejected("unknown controlled mode or family")
    if (
        isinstance(target_ic, bool)
        or not isinstance(target_ic, Real)
        or not 0 <= target_ic < 1
        or (family == "null") != (target_ic == 0)
    ):
        raise WorldRejected("null requires IC zero; positive families require 0 < IC < 1")
    if any(type(n) is not int for n in (n_bars, n_assets, test_bars, n_paths)):
        raise WorldRejected("panel dimensions must be integers")
    if n_bars < 3 or not 1 <= n_assets <= 4 or test_bars < 2 or n_paths < 3:
        raise WorldRejected("need 3+ observed bars, 1–4 assets, 2+ test bars and 3+ independent test paths")

    streams = _Streams(world_id, seed, mode)
    expression = make_expression(family=family, mode=mode, rng=streams.rng(_CONFIG, 0, _EXPRESSION))
    order = streams.rng(_CONFIG, 0, _LAYOUT).permutation(len(FEATURE_COLUMNS))
    asset_ids = sorted(_opaque_ids(streams.rng(_CONFIG, 0, _IDS), n_assets))
    scale = _calibrate(streams, expression, float(target_ic), n_assets, order)
    observations = _frame(streams, _OBSERVATION, 0, n_bars, asset_ids, order, expression, scale)
    paths = [
        _frame(streams, _TEST, i, test_bars, asset_ids, order, expression, scale) for i in range(n_paths)
    ]
    manifest = build_manifest(
        world_id=world_id, mode=mode, world_type="controlled", observations=observations
    )
    truth = {
        "schema_version": SCHEMA_VERSION,
        "generator_version": GENERATOR_VERSION,
        "dsl_version": DSL_VERSION,
        "world_type": "controlled",
        "family": family,
        "has_signal": family != "null",
        "mechanism_id": MECHANISMS[mode, family],
        "expression": expression,
        "target_ic": float(target_ic),
        "center": scale.center,
        "coefficient": scale.coefficient,
        "oracle_definition": "coefficient * (expression - center), next-bar conditional mean log return",
        "calibration": {
            "version": CALIBRATION_VERSION,
            "independent_paths": CALIBRATION_PATHS,
            "bars_per_path": CALIBRATION_BARS,
            "rows": scale.sample_rows,
            "score_std": scale.score_std,
            "background_std": scale.background_std,
        },
    }
    provenance = {
        "generator_version": GENERATOR_VERSION,
        "dsl_version": DSL_VERSION,
        "calibration_version": CALIBRATION_VERSION,
        "mechanism_id": MECHANISMS[mode, family],
        "rng": "PCG64/SeedSequence-v1",
        "background_family": "geometric-regimes/1" if mode == "training" else "bounded-durations/1",
        "config": {
            "world_id": str(world_id),
            "seed": seed,
            "mode": mode,
            "family": family,
            "target_ic": float(target_ic),
            "n_bars": n_bars,
            "n_assets": n_assets,
            "test_bars": test_bars,
            "n_paths": n_paths,
        },
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "scipy": scipy.__version__,
            "polars": pl.__version__,
        },
    }
    bundle = WorldBundle(observations, paths, truth, manifest, provenance)
    validate_controlled(bundle)
    try:
        baseline = fit_feature_baseline(observations)
    except ValueError as exc:
        raise WorldRejected(f"invalid baseline fit: {exc}") from exc
    predictions = [baseline.predict(path) for path in paths]
    labels = [path["target_return"].to_numpy() for path in paths]
    oracles = [path["oracle"].to_numpy() for path in paths]
    truth["oracle_ic"] = _macro([pearson(x, y) for x, y in zip(oracles, labels, strict=True)])
    baseline_ic = _macro([pearson(x, y) for x, y in zip(predictions, labels, strict=True)])
    recovery = _macro([pearson(x, y) for x, y in zip(predictions, oracles, strict=True)])
    truth["oracle_ic_reason"] = "constant path input" if truth["oracle_ic"] is None else None
    truth["baseline"] = {
        "version": BASELINE_VERSION,
        "candidate": asdict(baseline),
        "n_paths": n_paths,
        "score_target_ic": baseline_ic,
        "score_oracle_pearson": recovery,
        "undefined_reasons": {
            key: "constant path input"
            for key, value in (("score_target_ic", baseline_ic), ("score_oracle_pearson", recovery))
            if value is None
        },
    }
    return bundle
