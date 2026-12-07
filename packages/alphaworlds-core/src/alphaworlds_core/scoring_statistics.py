"""Whole-unit uncertainty and independent reference calibration."""

import math
from collections.abc import Mapping

import numpy as np
from scipy.stats import binomtest, rankdata

from .scoring_contracts import ScoringDataError, finite_number

CALIBRATION_VERSION = "discovery-evidence-v1-uncalibrated"
BOOTSTRAP_DRAWS = 999
BOOTSTRAP_SEED = 92051
MIN_INTERVAL_UNITS = 30
_CORRELATIONS = {
    "recovery_pearson",
    "recovery_spearman",
    "return_ic",
    "oracle_return_ic",
    "momentum_return_ic",
    "momentum_recovery_pearson",
    "paired_background_ic",
}
_BOUNDS = {
    **dict.fromkeys(_CORRELATIONS, (-1.0, 1.0)),
    "paired_ic_difference": (-2.0, 2.0),
    "brier_score": (0.0, 1.0),
    "max_drawdown": (0.0, 1.0),
}


def metric(value: float | None = None, reason: str | None = None) -> dict:
    return {"value": value, "reason": reason}


def correlation(
    x: np.ndarray,
    y: np.ndarray,
    *,
    ranked: bool = False,
    constant_x: str = "constant_score",
    constant_y: str = "constant_oracle",
) -> dict:
    if len(x) < 2:
        return metric(reason="too_few_rows")
    if (x == x[0]).all():
        return metric(reason=constant_x)
    if (y == y[0]).all():
        return metric(reason=constant_y)
    if ranked:
        x, y = rankdata(x), rankdata(y)

    def centered_unit(values: np.ndarray) -> np.ndarray:
        # Exact power-of-two rescaling avoids overflow. Center relative to an
        # observed value to preserve small fluctuations about a large offset.
        exponent = int(np.frexp(np.max(np.abs(values)))[1])
        scaled = np.ldexp(values, -exponent)
        centered = scaled - scaled[0]
        centered -= centered.mean()
        return centered / np.linalg.norm(centered)

    rho = np.dot(centered_unit(x), centered_unit(y))
    return metric(float(np.clip(rho, -1.0, 1.0)))


def amplitude_rmse(x: np.ndarray, y: np.ndarray) -> dict:
    scale = float(max(np.max(np.abs(x)), np.max(np.abs(y))))
    if scale == 0:
        return metric(0.0)
    rms = float(np.sqrt(np.mean(np.square(x / scale - y / scale)))) * scale
    return metric(rms) if math.isfinite(rms) else metric(reason="metric_out_of_range")


def macro(values: list[dict], *, unit: str, require_complete: bool, metric_name: str = "") -> dict:
    """Whole-unit mean, bounded confidence interval and descriptive resampling range."""
    valid = np.array(sorted(item["value"] for item in values if item["value"] is not None))
    result = {
        **metric(),
        f"n_{unit}": len(values),
        f"n_valid_{unit}": len(valid),
        "ci95": None,
        "ci_reason": None,
        "bootstrap_percentiles": None,
    }
    if not len(valid) or (require_complete and len(valid) != len(values)):
        reasons = {item["reason"] for item in values if item["value"] is None}
        if len(reasons) == 1 and not len(valid):
            result["reason"] = reasons.pop()
        else:
            result["reason"] = "incomplete_coverage" if values else "no_eligible_worlds"
        result["ci_reason"] = result["reason"]
        return result
    scale = float(np.max(np.abs(valid))) or 1.0
    normalized = valid / scale
    result["value"] = float(np.mean(normalized) * scale)
    if len(valid) < MIN_INTERVAL_UNITS:
        result["ci_reason"] = "fewer_than_30_independent_units"
    elif metric_name in _BOUNDS:
        low, high = _BOUNDS[metric_name]
        half_width = (high - low) * math.sqrt(math.log(40.0) / (2 * len(valid)))
        result["ci95"] = [max(low, result["value"] - half_width), min(high, result["value"] + half_width)]
    elif valid[0] == valid[-1]:
        result["ci_reason"] = "no_observed_between_unit_variation"
    else:
        rng = np.random.default_rng(BOOTSTRAP_SEED)
        # Bounded temporary memory for larger frozen cohorts.
        means = np.empty(BOOTSTRAP_DRAWS)
        for start in range(0, BOOTSTRAP_DRAWS, 32):
            chunk = means[start : start + 32]
            chunk[:] = rng.choice(normalized, (len(chunk), len(valid))).mean(axis=1)
        result["bootstrap_percentiles"] = (np.quantile(means, [0.025, 0.975]) * scale).tolist()
        result["ci_reason"] = "population_bounds_unavailable"
    return result


def binomial_rate(successes: int, total: int) -> dict:
    if not total:
        return {**metric(reason="no_eligible_worlds"), "n_worlds": 0, "ci95": None}
    ci = binomtest(successes, total).proportion_ci(method="wilson")
    return {**metric(successes / total), "n_worlds": total, "ci95": [float(ci.low), float(ci.high)]}


def audit_reference_calibration(
    calibration_null: Mapping[str, float],
    audit_null: Mapping[str, float],
    audit_positive: Mapping[str, float],
    *,
    alpha: float = 0.05,
) -> dict:
    """Audit a predeclared predictor's world-macro return IC on independent splits.

    World IDs must be split-disjoint. Independence of source data, generator
    domains and predictor selection is the caller's provenance obligation.
    """
    alpha = finite_number(alpha, "alpha", ScoringDataError)
    if not 0 < alpha < 1:
        raise ScoringDataError("alpha must be between zero and one")
    seen = set()
    splits = []
    for split in (calibration_null, audit_null, audit_positive):
        if not split or any(type(key) is not str or not key for key in split):
            raise ScoringDataError("each calibration split requires named worlds")
        if seen.intersection(split):
            raise ScoringDataError("calibration and audit worlds overlap")
        seen.update(split)
        values = [finite_number(v, "world IC", ScoringDataError) for v in split.values()]
        if any(abs(v) > 1 for v in values):
            raise ScoringDataError("world IC must lie in [-1, 1]")
        splits.append(np.array(values))
    reference, null, positive = splits
    k = math.ceil((len(reference) + 1) * (1 - alpha))
    if k > len(reference):
        raise ScoringDataError("too few calibration null worlds for the requested tail")
    cutoff = float(np.partition(reference, k - 1)[k - 1])
    return {
        "calibration_version": CALIBRATION_VERSION,
        "purpose": "reference_predictor_audit",
        "statistic": "macro_return_ic",
        "alpha": alpha,
        "n_calibration_null": len(reference),
        "order_statistic": k,
        "threshold": cutoff,
        "audit_null_exceedance": binomial_rate(int((null > cutoff).sum()), len(null)),
        "audit_positive_exceedance": binomial_rate(int((positive > cutoff).sum()), len(positive)),
    }
