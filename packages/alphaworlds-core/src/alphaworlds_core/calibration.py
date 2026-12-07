"""Population IC scaling from a separate calibration sample."""

from dataclasses import dataclass
from numbers import Real

import numpy as np

CALIBRATION_VERSION = "orthogonal-background/1"
CALIBRATION_PATHS = 3
CALIBRATION_BARS = 4096


@dataclass(frozen=True)
class SignalScale:
    center: float
    coefficient: float
    score_std: float
    background_std: float
    sample_rows: int

    def apply(self, scores: np.ndarray) -> np.ndarray:
        return self.coefficient * (np.asarray(scores, dtype=np.float64) - self.center)


def fit_scale(scores: np.ndarray, background: np.ndarray, *, target_ic: float) -> SignalScale:
    """Estimate the scale assuming the background is orthogonal to the score.

    This uses marginal variances, never a compensating coefficient for accidental
    sample covariance. For a real market background the achieved total IC must
    be measured separately from recovery of the known injection.
    """
    if isinstance(target_ic, bool) or not isinstance(target_ic, Real) or not 0 <= target_ic < 1:
        raise ValueError("target_ic must be finite and in [0, 1)")
    scores = np.asarray(scores, dtype=np.float64)
    background = np.asarray(background, dtype=np.float64)
    if scores.shape != background.shape or scores.size < 2:
        raise ValueError("calibration panels need matching shapes and at least two rows")
    if not np.isfinite(scores).all() or not np.isfinite(background).all():
        raise ValueError("calibration data must be finite")
    center = float(scores.mean())
    # A constant non-binary float can have a nonzero np.std from mean roundoff.
    signal_std = 0.0 if scores.max() == scores.min() else float(scores.std())
    noise_std = 0.0 if background.max() == background.min() else float(background.std())
    if not np.isfinite([center, signal_std, noise_std]).all() or noise_std == 0:
        raise ValueError("degenerate calibration background or moments")
    if target_ic == 0:
        coefficient = 0.0
    elif signal_std == 0:
        raise ValueError("positive target requires a nonconstant calibration signal")
    else:
        coefficient = noise_std / signal_std * target_ic / np.sqrt(1.0 - target_ic**2)
    if not np.isfinite(coefficient):
        raise ValueError("non-finite calibration coefficient")
    return SignalScale(center, float(coefficient), signal_std, noise_std, scores.size)
