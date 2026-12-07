"""A frozen observable-only feature scan for generator diagnostics."""

from dataclasses import dataclass

import numpy as np
import polars as pl

from .dsl import FEATURE_COLUMNS

BASELINE_VERSION = "lag-product-scan/1"


def _panel(frame: pl.DataFrame) -> np.ndarray:
    # The generator contract is a balanced panel ordered by time then asset.
    assets = frame["asset_id"].n_unique()
    return frame.select(FEATURE_COLUMNS).to_numpy().reshape(-1, assets, len(FEATURE_COLUMNS))


def _lag(panel: np.ndarray, bars: int) -> np.ndarray:
    if bars == 0:
        return panel
    shifted = np.zeros_like(panel)
    shifted[bars:] = panel[:-bars]
    return shifted


@dataclass(frozen=True)
class FeatureBaseline:
    lag: int
    left: int
    kind: str
    right: int
    direction: int

    def predict(self, frame: pl.DataFrame) -> np.ndarray:
        panel = _panel(frame)
        score = _lag(panel[:, :, self.left], self.lag)
        if self.kind == "square":
            score = np.square(score)
        elif self.kind == "product":
            score = score * panel[:, :, self.right]
        return self.direction * score.ravel()


def fit_feature_baseline(observations: pl.DataFrame) -> FeatureBaseline:
    """Nominate one signed candidate using only returns realized within the history.

    The last visible bar is excluded even when the training label is available.
    The same fitting procedure applies to blind observations without labels.
    """
    panel = _panel(observations)
    bars, assets, count = panel.shape
    close = observations["close"].to_numpy().reshape(bars, assets)
    if bars < 3 or np.any(close <= 0):
        raise ValueError("baseline needs at least three bars and positive close prices")
    if not np.isfinite(panel).all():
        raise ValueError("baseline needs finite candidate factors")
    y = np.diff(np.log(close), axis=0).ravel()
    y -= y.mean()
    y_norm = np.linalg.norm(y)
    if y_norm == 0 or not np.isfinite(y_norm):
        raise ValueError("baseline needs variable finite realized returns")
    x = panel[:-1].reshape(-1, count)
    x2 = np.square(x)

    def correlations(sums, sums_sq, with_y):
        norms = np.sqrt(np.maximum(sums_sq - sums**2 / len(y), 0)) * y_norm
        return np.divide(with_y, norms, out=np.zeros_like(with_y), where=norms > 0)

    best = None
    best_ic = -1.0
    for lag in range(min(4, bars - 2) + 1):
        delayed = _lag(panel[:-1], lag).reshape(-1, count)
        delayed2 = np.square(delayed)
        level = correlations(delayed.sum(0), delayed2.sum(0), delayed.T @ y)
        square = correlations(delayed2.sum(0), np.square(delayed2).sum(0), delayed2.T @ y)
        # Matrix products give all pairwise candidate moments without an n x p² array.
        pairs = correlations(delayed.T @ x, delayed2.T @ x2, delayed.T @ (x * y[:, None]))
        for kind, values in (("level", level), ("square", square), ("product", pairs)):
            index = np.unravel_index(np.abs(values).argmax(), values.shape)
            ic = float(values[index])
            if abs(ic) > best_ic:
                best_ic = abs(ic)
                best = FeatureBaseline(lag, int(index[0]), kind, int(index[-1]), 1 if ic >= 0 else -1)
    if best is None:
        raise ValueError("no finite baseline candidate")
    return best


def pearson(score: np.ndarray, target: np.ndarray) -> float | None:
    score = np.asarray(score, dtype=np.float64).ravel()
    target = np.asarray(target, dtype=np.float64).ravel()
    if score.max() == score.min() or target.max() == target.min():
        return None
    score = score - score.mean()
    target = target - target.mean()
    denominator = np.linalg.norm(score) * np.linalg.norm(target)
    if denominator == 0:
        return None
    return float(np.clip(score @ target / denominator, -1, 1))
