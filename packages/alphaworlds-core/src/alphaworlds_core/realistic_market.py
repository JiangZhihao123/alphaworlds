"""Pinned archive of hourly Uniswap v3 pool observations and UTC partition policy."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import numpy as np
import polars as pl

RECORD = "17302324"
FILENAME = "pool_hourly_data.parquet"
DOI = f"https://doi.org/10.5281/zenodo.{RECORD}"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
FILE_URL = f"https://zenodo.org/records/{RECORD}/files/{FILENAME}?download=1"
FILE_BYTES = 14_313_055
FILE_MD5 = "650ae23ed014b819b843a537c7d79048"
FILE_SHA256 = "ed88166e388b3acf000783c354ba5888434f4c22a50c8e120cd8a6bb3dbdc58f"
CREDIT = {
    "title": 'Dataset for "Graph Neural Networks for Bridge Swap Link Prediction in Uniswap v3"',
    "creators": ["Qingran Zhou", "Eric Liu", "Alessio Brini"],
    "source_url": DOI,
    "license": "CC BY 4.0",
    "license_url": LICENSE,
    "changes": "Selected and oriented pool prices, sampled 24-hour reference blocks, and "
    "used price statistics and transaction counts to simulate new candles and aggregate "
    "volume in normalized synthetic units.",
}
# Quote/base notation follows the authors' token0-per-token1 price.
POOLS = ("USDC_WETH_500", "WBTC_WETH_500", "LINK_WETH_3000", "MATIC_WETH_3000")
DATES = {
    "training": ("2021-06-01", "2021-09-01", "2022-06-01", "2023-01-01"),
    "blind": ("2023-02-01", "2023-05-01", "2024-01-01", "2024-07-01"),
}
HOUR = np.timedelta64(1, "h")
BLOCK_HOURS = 24


def verify_archive(data: bytes) -> None:
    if len(data) != FILE_BYTES or sha256(data).hexdigest() != FILE_SHA256:
        raise ValueError(f"Unexpected bytes for the licensed archive {FILENAME}")


def boundaries(mode: str, n_paths: int) -> list[np.datetime64]:
    calibration, visible, test, end = (np.datetime64(t, "h") for t in DATES[mode])
    hours = int((end - test) / HOUR)
    return [
        calibration,
        visible,
        *(test + (hours * p // n_paths) * HOUR for p in range(n_paths + 1)),
    ]


@dataclass(frozen=True)
class MarketPanel:
    # UTC hours. NaN marks an absent or author-flagged hour solely inside this private array.
    origin: np.datetime64
    bars: np.ndarray  # hour, asset, [open, high, low, close, pool transaction count]


def read_panel(source: str | Path, n_assets: int) -> MarketPanel:
    data = Path(source).read_bytes()
    verify_archive(data)
    frame = pl.read_parquet(
        BytesIO(data),
        columns=[
            "pool_name",
            "missing",
            "periodStartUnix",
            "open",
            "high",
            "low",
            "close",
            "txCount",
        ],
    )
    first = np.datetime64(DATES["training"][0], "h")
    end = np.datetime64(DATES["blind"][-1], "h")
    bars = np.full((int((end - first) / HOUR), n_assets, 5), np.nan)
    for asset, pool in enumerate(POOLS[:n_assets]):
        pool_rows = frame.filter(pl.col("pool_name") == pool, pl.col("missing") == 0)
        times = pool_rows["periodStartUnix"].to_numpy()
        hours = times.astype("datetime64[h]")
        if (times != hours).any() or len(np.unique(hours)) != len(hours):
            raise ValueError(f"Duplicate or unaligned source hours in {pool}")
        inside = (hours >= first) & (hours < end)
        prices = pool_rows.select("open", "high", "low", "close").to_numpy()[inside]
        activity = pool_rows["txCount"].to_numpy()[inside]
        o, h, l, c = prices.T
        if (
            not np.isfinite(prices).all()
            or not np.isfinite(activity).all()
            or (prices <= 0).any()
            or (activity < 0).any()
            or (activity != np.floor(activity)).any()
            or (h < np.maximum(o, c)).any()
            or (l > np.minimum(o, c)).any()
        ):
            raise ValueError(f"Invalid observed OHLC or transaction count in {pool}")
        if asset:
            prices = 1.0 / prices[:, [0, 2, 1, 3]]
        indices = (hours[inside] - first).astype(int)
        bars[indices, asset] = np.column_stack((prices, activity))
    return MarketPanel(first, bars)


@dataclass(frozen=True)
class Background:
    log_return: np.ndarray
    gap: np.ndarray
    upper_wick: np.ndarray
    lower_wick: np.ndarray
    volume: np.ndarray
    source_blocks: list[str]


def sample_background(
    panel: MarketPanel,
    start: np.datetime64,
    end: np.datetime64,
    count: int,
    rng: np.random.Generator,
) -> Background:
    """Simulate fresh candles from joint statistics of completed 24-hour reference blocks."""
    raw = panel.bars[
        int((start - panel.origin).astype(int)) : int((end - panel.origin).astype(int))
    ]
    span = BLOCK_HOURS + 1
    if len(raw) <= BLOCK_HOURS:
        raise ValueError("Source partition too short for a complete market block")
    valid = np.isfinite(raw).all(axis=(1, 2)) & (raw[:, :, 4] > 0).all(axis=1)
    complete = np.lib.stride_tricks.sliding_window_view(valid, span).all(axis=1)
    # Every asset needs an observed intrabar move to estimate its body variance.
    moved = raw[1:, :, 0] != raw[1:, :, 3]
    moving = np.lib.stride_tricks.sliding_window_view(moved, BLOCK_HOURS, axis=0)
    starts = np.flatnonzero(complete & moving.any(axis=2).all(axis=1))
    if not starts.size:
        raise ValueError(
            "No complete active market blocks with intrabar movement in this partition"
        )
    activity_rng, price_rng, wick_rng, size_rng = rng.spawn(4)
    n_blocks = (count + BLOCK_HOURS - 1) // BLOCK_HOURS
    chosen = rng.choice(starts, size=n_blocks)
    index = chosen[:, None] + np.arange(1, span)
    o, h, l, c, activity = np.moveaxis(raw[index], -1, 0)

    # Draw hourly activity states out of order, jointly across the assets. Each
    # simulated event contributes an independent exponential size of unit mean.
    state = (
        np.arange(n_blocks)[:, None],
        activity_rng.integers(BLOCK_HOURS, size=index.shape),
    )
    event_count = activity[state]
    volume = size_rng.gamma(event_count, 1.0)
    clock = np.sqrt(event_count / activity.mean(axis=1, keepdims=True))

    # Fresh common Gaussian weights give each synthetic hour the reference
    # second moments of log gap/body (jointly across assets), with zero drift.
    weights = price_rng.standard_normal((n_blocks, BLOCK_HOURS, BLOCK_HOURS)) / np.sqrt(
        BLOCK_HOURS
    )
    gap = (weights @ np.log(o / raw[index - 1, :, 3])) * clock
    body = (weights @ np.log(c / o)) * clock

    # Preserve the joint frequency of prices touching a body endpoint. A
    # positive log excursion is drawn afresh with the block's conditional mean.
    excursions = np.stack(
        (np.log(h / np.maximum(o, c)), np.log(np.minimum(o, c) / l)), axis=-1
    )
    present = excursions > 0
    mean_positive = excursions.sum(axis=1) / np.maximum(1, present.sum(axis=1))
    wicks = present[state] * wick_rng.exponential(
        mean_positive[:, None], size=excursions.shape
    )

    def path(values: np.ndarray) -> np.ndarray:
        return values.reshape(-1, raw.shape[1])[:count]

    return Background(
        log_return=path(gap + body),
        gap=path(gap),
        upper_wick=path(np.exp(wicks[..., 0])),
        lower_wick=path(np.exp(-wicks[..., 1])),
        volume=path(volume),
        source_blocks=[str(start + (i + 1) * HOUR) for i in chosen],
    )
