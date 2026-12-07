"""Private, deterministic scoring of a frozen predictor on independent paths."""

import math

import numpy as np
import polars as pl

from .scoring_aggregate import aggregate_results
from .scoring_calibration import DiscoveryCalibration
from .scoring_contracts import (
    EVALUATOR_VERSION,
    RESULT_SCHEMA_VERSION,
    InvalidSubmission,
    ScoringDataError,
    check_panel,
    check_score_frame,
    finite_number,
    numeric_column,
)
from .scoring_statistics import (
    CALIBRATION_VERSION,
    amplitude_rmse,
    correlation,
    macro,
    metric,
)

_ECONOMIC = ("net_log_return", "turnover", "annualized_volatility", "max_drawdown")
_COST_BPS = 10
__all__ = [
    "EVALUATOR_VERSION",
    "InvalidSubmission",
    "ScoringDataError",
    "aggregate_results",
    "fit_training_scale",
    "score_submission",
]


def fit_training_scale(training_scores: pl.DataFrame) -> float | None:
    """RMS of the frozen predictor's scores on its visible training segment."""
    check_score_frame(training_scores)
    scores = training_scores["score"].cast(pl.Float64).to_numpy()
    largest = float(np.max(np.abs(scores)))
    if largest == 0:
        return None
    rms = largest * float(np.sqrt(np.mean(np.square(scores / largest))))
    return rms if rms > 0 else None


def _economics(
    frame: pl.DataFrame,
    scores: np.ndarray | None,
    returns: np.ndarray,
    scale: float | None,
    bars_per_year: int,
) -> dict:
    def unavailable(reason: str) -> dict:
        return {key: metric(reason=reason) for key in _ECONOMIC}

    if scores is None:
        return unavailable("no_predictor")
    if scale is None:
        return unavailable("training_scale_unavailable")
    if "close" not in frame:
        return unavailable("price_unavailable")
    assets = frame["asset_id"].n_unique()
    times = frame["timestamp"].n_unique()
    if times * assets != frame.height:
        return unavailable("unbalanced_asset_panel")
    # Time-major order and a fixed universe make each column one asset.
    # Clipping before division also handles arbitrarily small training scales.
    positions = np.clip(scores, -scale, scale).reshape(times, assets) / scale
    changes = np.diff(positions, axis=0, prepend=np.zeros((1, assets)))
    turnover = np.abs(changes).mean(axis=1)
    turnover[-1] += np.abs(positions[-1]).mean()  # final liquidation
    total_turnover = metric(float(turnover.sum()))
    try:
        with np.errstate(over="raise", invalid="raise"):
            underlying = np.expm1(returns.reshape(times, assets))
            net = (positions * underlying / assets).sum(axis=1) - turnover * (_COST_BPS / 10_000)
            if (net <= -1).any():
                return {**unavailable("nonpositive_portfolio_equity"), "turnover": total_turnover}
            log_pnl = np.log1p(net)
            equity = np.r_[0.0, np.cumsum(log_pnl)]
            worst = (equity - np.maximum.accumulate(equity)).min()
            volatility = (
                metric(float(log_pnl.std(ddof=1) * math.sqrt(bars_per_year)))
                if times >= 2
                else metric(reason="too_few_bars")
            )
    except FloatingPointError:
        return {**unavailable("economic_range_exceeded"), "turnover": total_turnover}
    return {
        "net_log_return": metric(float(equity[-1])),
        "turnover": total_turnover,
        "annualized_volatility": volatility,
        "max_drawdown": metric(float(-np.expm1(worst))),
    }


def _score_path(
    path: pl.DataFrame,
    submitted: pl.DataFrame | None,
    world_type: str,
    has_target: bool,
    training_scale: float | None,
    bars_per_year: int,
) -> dict:
    check_panel(path)
    if not {"target_return", "oracle"}.issubset(path.columns):
        raise ScoringDataError("trusted path requires target_return and oracle")
    columns = ["row_id", "asset_id", "timestamp", "target_return", "oracle"]
    columns += [col for col in ("close", "background_return") if col in path]
    frame = path.select(columns).sort("timestamp", "asset_id")
    score = None
    if submitted is not None:
        check_score_frame(submitted)
        if submitted.height != frame.height:
            raise InvalidSubmission("predictor output row count differs from the path")
        frame = frame.join(submitted, on="row_id", how="left", validate="1:1", maintain_order="left")
        score = numeric_column(frame, "score", InvalidSubmission)
    target = numeric_column(frame, "target_return", ScoringDataError)
    oracle = numeric_column(frame, "oracle", ScoringDataError)
    if not has_target and np.any(oracle != 0):
        raise ScoringDataError("a world without a target must have a zero target component")
    if has_target and np.all(oracle == oracle[0]):
        raise ScoringDataError("a positive world requires a nondegenerate oracle on every path")
    no_target = "controlled_null" if world_type == "controlled" else "no_injected_target"

    def recovery(values: np.ndarray | None, *, ranked: bool = False) -> dict:
        if not has_target:
            return metric(reason=no_target)
        if values is None:
            return metric(reason="no_predictor")
        return correlation(values, oracle, ranked=ranked)

    return_ic = (
        metric(reason="no_predictor")
        if score is None
        else correlation(score, target, constant_y="constant_return")
    )
    performance = {
        "recovery_pearson": recovery(score),
        "recovery_spearman": recovery(score, ranked=True),
        "amplitude_rmse": amplitude_rmse(score, oracle)
        if has_target and score is not None
        else metric(reason=no_target if not has_target else "no_predictor"),
        "return_ic": return_ic,
        "oracle_return_ic": correlation(
            oracle, target, constant_x="constant_oracle", constant_y="constant_return"
        ),
    }
    if "close" in frame:
        price = numeric_column(frame, "close", ScoringDataError)
        if (price <= 0).any():
            raise ScoringDataError("close must be positive")
        momentum = (
            frame.select(pl.col("close").cast(pl.Float64).log().diff().over("asset_id").fill_null(0.0))
            .to_series()
            .to_numpy()
        )
        performance["momentum_return_ic"] = correlation(momentum, target, constant_y="constant_return")
        performance["momentum_recovery_pearson"] = recovery(momentum)
    else:
        performance["momentum_return_ic"] = metric(reason="price_unavailable")
        performance["momentum_recovery_pearson"] = metric(reason="price_unavailable")
    if world_type == "realistic":
        background_ic = metric(reason="paired_background_unavailable")
        if "background_return" in frame:
            background = numeric_column(frame, "background_return", ScoringDataError)
            with np.errstate(over="ignore", invalid="ignore"):
                reconstructed = background + oracle
            if not np.allclose(target, reconstructed, rtol=1e-10, atol=1e-14):
                raise ScoringDataError("paired background and injection do not reproduce target_return")
            background_ic = (
                metric(reason="no_predictor")
                if score is None
                else correlation(score, background, constant_y="constant_background")
            )
        performance["paired_background_ic"] = background_ic
        if return_ic["value"] is not None and background_ic["value"] is not None:
            delta = metric(return_ic["value"] - background_ic["value"])
        else:
            delta = metric(reason=background_ic["reason"] or return_ic["reason"])
        performance["paired_ic_difference"] = delta
    performance.update(_economics(frame, score, target, training_scale, bars_per_year))
    return {
        "n_rows": frame.height,
        "n_assets": frame["asset_id"].n_unique(),
        "n_bars": frame["timestamp"].n_unique(),
        "variable_score": score is not None and bool(np.any(score != score[0])),
        "metrics": performance,
    }


def score_submission(
    *,
    paths: list[pl.DataFrame],
    scores: list[pl.DataFrame] | None,
    world_type: str,
    has_target: bool,
    decision: str,
    confidence_alpha: float,
    training_scale: float | None = None,
    bars_per_year: int = 365 * 24,
    calibration: DiscoveryCalibration | None = None,
    calibration_profile: str | None = None,
    signal_stratum: str | None = None,
    world_id: str | None = None,
    qualified_only: bool = False,
) -> dict:
    """Produce a private world report. Only aggregate_results projects blind metrics."""
    if world_type not in ("controlled", "realistic") or type(has_target) is not bool:
        raise ScoringDataError("invalid world type or target label")
    if type(qualified_only) is not bool or (qualified_only and calibration is None):
        raise ScoringDataError("a closed qualified population requires a frozen calibration")
    if not isinstance(paths, list) or not paths:
        raise ScoringDataError("at least one private path is required")
    if type(bars_per_year) is not int or finite_number(bars_per_year, "bars_per_year", ScoringDataError) <= 0:
        raise ScoringDataError("bars_per_year must be a positive integer")
    if training_scale is not None:
        training_scale = finite_number(training_scale, "training_scale", ScoringDataError)
        if training_scale <= 0:
            raise ScoringDataError("training_scale must be positive")
    if decision not in ("found", "not_found", "insufficient_evidence"):
        raise InvalidSubmission("unknown discovery decision")
    confidence = finite_number(confidence_alpha, "confidence_alpha", InvalidSubmission)
    if not 0 <= confidence <= 1:
        raise InvalidSubmission("confidence_alpha must lie in [0,1]")
    if scores is None:
        if decision == "found":
            raise InvalidSubmission("found requires one predictor output per path")
    elif not isinstance(scores, list) or len(scores) != len(paths) or any(s is None for s in scores):
        raise InvalidSubmission("supply an output frame for every path or omit the predictor")

    path_results = [
        _score_path(
            path, None if scores is None else scores[i], world_type, has_target, training_scale, bars_per_year
        )
        for i, path in enumerate(paths)
    ]
    if len(paths) > 1:
        all_ids = pl.concat([path["row_id"] for path in paths])
        if all_ids.n_unique() != len(all_ids):
            raise ScoringDataError("held-out paths reuse row identifiers")
    metrics = {
        key: macro(
            [p["metrics"][key] for p in path_results], unit="paths", require_complete=True, metric_name=key
        )
        for key in path_results[0]["metrics"]
    }
    detectable = False if world_type == "controlled" and not has_target else None
    confirmed = None
    if calibration is not None:
        if (
            world_type != "controlled"
            or not calibration.qualified
            or calibration.profile != calibration_profile
        ):
            raise ScoringDataError("discovery calibration is unqualified or belongs to a different profile")
        if type(world_id) is not str or not world_id or world_id in calibration.reserved_worlds:
            raise ScoringDataError("a fresh evaluation world ID is required")
        layout = tuple(sorted((p["n_bars"], p["n_assets"]) for p in path_results))
        if layout != calibration.path_layout or any(
            p["n_rows"] != p["n_bars"] * p["n_assets"] for p in path_results
        ):
            raise ScoringDataError("evaluation path layout differs from the calibrated design")
        if has_target and (type(signal_stratum) is not str or not signal_stratum):
            raise ScoringDataError("a positive world requires its preregistered signal stratum")
        if qualified_only and has_target and signal_stratum != calibration.positive_stratum:
            raise ScoringDataError("unqualified stratum in a prospectively closed population")
        if has_target and signal_stratum == calibration.positive_stratum:
            detectable = True
            confirmed = decision == "found" and calibration.passes(
                metrics["return_ic"]["value"], metrics["recovery_pearson"]["value"]
            )
    if confirmed is not None:
        interpretation = "confirmed_discovery" if confirmed else "missed_detectable_target"
    elif has_target:
        interpretation = "uncalibrated_target_claim" if decision == "found" else "no_target_claim"
    elif world_type == "controlled":
        interpretation = "false_positive" if decision == "found" else "no_claim_on_null"
    else:
        interpretation = "unverified_background_claim" if decision == "found" else "no_injection_claim"
    variable_paths = sum(p["variable_score"] for p in path_results)
    if scores is None:
        predictor_state = "absent"
    elif variable_paths == len(paths):
        predictor_state = "variable"
    elif variable_paths == 0:
        predictor_state = "constant"
    else:
        predictor_state = "partly_constant"
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "evaluator_version": EVALUATOR_VERSION,
        "calibration_version": calibration.version if calibration else CALIBRATION_VERSION,
        "calibration_status": "calibrated" if calibration else "uncalibrated",
        "world_type": world_type,
        "has_target": has_target,
        "decision": decision,
        "confidence_alpha": confidence,
        "interpretation": interpretation,
        "detectable_target": detectable,
        "confirmed_discovery": confirmed,
        "qualified_only": qualified_only,
        "brier_score": metric((confidence - int(detectable)) ** 2)
        if detectable is not None
        else metric(
            reason="detectability_unqualified" if world_type == "controlled" else "unknown_background_truth"
        ),
        "target_presence_brier": metric((confidence - int(has_target)) ** 2)
        if world_type == "controlled"
        else metric(reason="unknown_background_truth"),
        "economics": {
            "training_scale": training_scale,
            "bars_per_year": bars_per_year,
            "per_side_cost_bps": _COST_BPS,
        },
        "n_paths": len(paths),
        "n_rows": sum(p["n_rows"] for p in path_results),
        "predictor_state": predictor_state,
        "metrics": metrics,
        "paths": path_results,
    }
