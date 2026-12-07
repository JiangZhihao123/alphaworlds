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
    "changes": "Selected and resampled hourly pool observations, rebased prices and volumes, "
    "perturbed returns, and rebuilt bars for semi-synthetic worlds.",
}
# Quote/base notation follows the authors' token0-per-token1 price. Inverse pairs
# trade the first token against WETH and use that token's reported volume.
POOLS = ("USDC_WETH_500", "WBTC_WETH_500", "LINK_WETH_3000", "MATIC_WETH_3000")
DATES = {
    "training": ("2021-06-01", "2021-09-01", "2022-06-01", "2023-01-01"),
    "blind": ("2023-02-01", "2023-05-01", "2024-01-01", "2024-07-01"),
}
HOUR = np.timedelta64(1, "h")
BLOCK_HOURS = 24
# One unit of independent, local noise has SD 10% of the sampled high-low log range.
BACKGROUND_JITTER = 0.10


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
    bars: np.ndarray  # hour, asset, [open, high, low, close, base volume]


def read_panel(source: str | Path, n_assets: int) -> MarketPanel:
    data = Path(source).read_bytes()
    verify_archive(data)
    frame = pl.read_parquet(BytesIO(data))
    first = np.datetime64(DATES["training"][0], "h")
    end = np.datetime64(DATES["blind"][-1], "h")
    bars = np.full((int((end - first) / HOUR), n_assets, 5), np.nan)
    for asset, pool in enumerate(POOLS[:n_assets]):
        source = frame.filter(pl.col("pool_name") == pool, pl.col("missing") == 0)
        times = source["periodStartUnix"].to_numpy()
        hours = times.astype("datetime64[h]")
        if (times != hours).any() or len(np.unique(hours)) != len(hours):
            raise ValueError(f"Duplicate or unaligned source hours in {pool}")
        inside = (hours >= first) & (hours < end)
        prices = source.select("open", "high", "low", "close").to_numpy()[inside]
        volume = source["volumeToken1" if asset == 0 else "volumeToken0"].to_numpy()[
            inside
        ]
        o, h, l, c = prices.T
        if (
            not np.isfinite(prices).all()
            or not np.isfinite(volume).all()
            or (prices <= 0).any()
            or (volume < 0).any()
            or (h < np.maximum(o, c)).any()
            or (l > np.minimum(o, c)).any()
        ):
            raise ValueError(f"Invalid observed OHLCV in {pool}")
        if asset:
            prices = 1.0 / prices[:, [0, 2, 1, 3]]
        indices = (hours[inside] - first).astype(int)
        bars[indices, asset] = np.column_stack((prices, volume))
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
    """Draw aligned 24-hour blocks. Their previous close must also be in this split."""
    raw = panel.bars[
        int((start - panel.origin).astype(int)) : int((end - panel.origin).astype(int))
    ]
    valid = np.isfinite(raw).all(axis=(1, 2))
    span = BLOCK_HOURS + 1
    if len(raw) <= BLOCK_HOURS:
        raise ValueError("Source partition too short for a complete market block")
    starts = np.flatnonzero(
        np.lib.stride_tricks.sliding_window_view(valid, span).all(axis=1)
    )
    if not starts.size:
        raise ValueError("No complete aligned market blocks in the source partition")
    perturb_rng, volume_rng = rng.spawn(2)
    chosen = rng.choice(starts, size=(count + BLOCK_HOURS - 1) // BLOCK_HOURS)
    index = (chosen[:, None] + np.arange(1, span)).ravel()[:count]
    o, h, l, c, volume = np.moveaxis(raw[index], 2, 0)
    prev = raw[index - 1, :, 3]
    jitter = BACKGROUND_JITTER * np.log(h / l) * perturb_rng.standard_normal(c.shape)
    return Background(
        log_return=np.log(c / prev) + jitter,
        gap=np.log(o / prev),
        upper_wick=h / np.maximum(o, c),
        lower_wick=l / np.minimum(o, c),
        volume=volume * volume_rng.uniform(0.75, 1.25, size=volume.shape[1]),
        source_blocks=[str(start + (i + 1) * HOUR) for i in chosen],
    )
