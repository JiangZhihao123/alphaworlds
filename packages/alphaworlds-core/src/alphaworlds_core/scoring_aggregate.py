"""Fixed blind cohort projection. Inputs are trusted private scorer reports."""

import re
from collections import defaultdict

from .scoring_contracts import (
    EVALUATOR_VERSION,
    RESULT_SCHEMA_VERSION,
    ScoringDataError,
)
from .scoring_statistics import CALIBRATION_VERSION, binomial_rate, macro

MIN_BLIND_SUPPORT = 5
_COMMON = ("return_ic", "net_log_return", "turnover", "annualized_volatility", "max_drawdown")


def _hidden(reason: str = "insufficient_cohort_support") -> dict:
    return {"value": None, "n_worlds": None, "ci95": None, "reason": reason}


def _release(m: dict, count: int) -> dict:
    interval = None
    if m["ci95"] is not None:
        lo, hi = m["ci95"]
        lower, upper = round(lo, 3), round(hi, 3)
        # Round outwards to preserve the stated interval's coverage.
        interval = [
            round(lower - 0.001, 3) if lower > lo else lower,
            round(upper + 0.001, 3) if upper < hi else upper,
        ]
    return {
        "value": round(m["value"], 3),
        "n_worlds": count,
        "ci95": interval,
        "reason": None,
    }


def _supported(n: int, total: int) -> bool:
    return n >= MIN_BLIND_SUPPORT and (n == total or total - n >= MIN_BLIND_SUPPORT)


def _joint_support(group: list[dict], kind: str, calibrated: bool, qualified_only: bool) -> bool:
    # Membership classes come from the frozen design, including possible
    # classes with zero observed members. Use one gate for all truth metrics.
    classes = 3 if kind == "controlled" and calibrated and not qualified_only else 2
    cells = defaultdict(lambda: [0] * classes)
    available = _COMMON + (("paired_background_ic",) if kind == "realistic" else ())
    for r in group:
        signature = (
            r["decision"],
            r["predictor_state"],
            tuple(r["metrics"][k]["value"] is not None for k in available),
        )
        label = int(r["has_target"])
        if label and classes == 3 and r["detectable_target"] is None:
            label = 2
        cells[signature][label] += 1
    return bool(cells) and all(min(counts) >= MIN_BLIND_SUPPORT for counts in cells.values())


def _cohort(group: list[dict], kind: str, calibrated: bool, qualified_only: bool) -> dict:
    total = len(group)
    positive = [r for r in group if r["has_target"]]
    negative = [r for r in group if not r["has_target"]]
    truth_supported = _joint_support(group, kind, calibrated, qualified_only)

    def mean(records: list[dict], key: str, *, conditioned: bool = False) -> dict:
        if conditioned and not truth_supported:
            return _hidden()
        values = [r["brier_score"] if key == "brier_score" else r["metrics"][key] for r in records]
        valid = [m for m in values if m["value"] is not None]
        if not (_supported(len(valid), len(records)) and _supported(len(valid), total)):
            return _hidden()
        return _release(macro(valid, unit="worlds", require_complete=True, metric_name=key), len(valid))

    def rate(records: list[dict], successes: int, *, declarations: bool = False) -> dict:
        if not truth_supported or not _supported(len(records), total):
            return _hidden()
        public_determines_rate = declarations and len({r["decision"] == "found" for r in group}) == 1
        if not public_determines_rate and min(successes, len(records) - successes) < MIN_BLIND_SUPPORT:
            return _hidden()
        return _release(binomial_rate(successes, len(records)), len(records))

    metrics = {key: mean(group, key) for key in _COMMON}
    prefix = "" if kind == "controlled" else "injected_"
    for key in ("recovery_pearson", "recovery_spearman"):
        metrics[prefix + key] = mean(positive, key, conditioned=True)
    on_negative = rate(negative, sum(r["decision"] == "found" for r in negative), declarations=True)
    if kind == "realistic":
        metrics["paired_background_ic"] = mean(group, "paired_background_ic", conditioned=True)
        metrics["uninjected_claim_rate"] = on_negative
        metrics["injected_claim_rate"] = rate(
            positive, sum(r["decision"] == "found" for r in positive), declarations=True
        )
    else:
        # A chosen vector of probabilities can encode individual hidden labels
        # into one Brier average. A common probability removes those weights.
        same_confidence = len({r["confidence_alpha"] for r in group}) == 1
        known = [r for r in group if r["detectable_target"] is not None]
        qualified_positives = sum(r["detectable_target"] is True for r in known)
        metrics["brier_score"] = (
            mean(known, "brier_score", conditioned=True)
            if same_confidence and qualified_positives >= MIN_BLIND_SUPPORT
            else _hidden()
        )
        metrics["fpr"] = on_negative
        if calibrated:
            eligible = [r for r in positive if r["detectable_target"] is True]
            successes = sum(r["confirmed_discovery"] is True for r in eligible)
            metrics["tpr"] = rate(eligible, successes)
            metrics["miss_rate"] = rate(eligible, len(eligible) - successes)
            claims = [r for r in group if r["decision"] == "found"]
            # Its release cannot depend on whether any weak claimant happened to occur.
            metrics["precision"] = rate(claims, successes) if qualified_only else _hidden()
        else:
            for key in ("tpr", "miss_rate", "precision"):
                metrics[key] = _hidden("uncalibrated")
    return {"n_worlds": total, "metrics": metrics}


def aggregate_results(results: list[dict]) -> dict:
    """Project one complete, fixed, compatible cohort. Service owns its seal."""
    if not results:
        raise ScoringDataError("a nonempty cohort is required")
    first = results[0]
    version, status = first["calibration_version"], first["calibration_status"]
    if not (
        (status == "uncalibrated" and version == CALIBRATION_VERSION)
        or (status == "calibrated" and re.fullmatch(r"discovery-evidence-v1-[0-9a-f]{64}", version))
    ):
        raise ScoringDataError("unknown discovery calibration version")
    for r in results:
        if (
            r["schema_version"] != RESULT_SCHEMA_VERSION
            or r["evaluator_version"] != EVALUATOR_VERSION
            or r["calibration_version"] != version
            or r["calibration_status"] != status
            or r["world_type"] not in ("controlled", "realistic")
            or r["qualified_only"] != first["qualified_only"]
            or r["economics"]["bars_per_year"] != first["economics"]["bars_per_year"]
            or r["economics"]["per_side_cost_bps"] != first["economics"]["per_side_cost_bps"]
        ):
            raise ScoringDataError("incompatible cohort evaluation rules")
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "evaluator_version": EVALUATOR_VERSION,
        "calibration_version": version,
        "calibration_status": status,
        "n_worlds": len(results),
        "by_world_type": {
            kind: _cohort(
                [r for r in results if r["world_type"] == kind],
                kind,
                status == "calibrated",
                first["qualified_only"],
            )
            for kind in ("controlled", "realistic")
        },
    }


def private_confidence_reliability(results: list[dict]) -> list[dict]:
    """Five fixed bins for prospectively labeled, detectable controlled targets."""
    bins = [[] for _ in range(5)]
    for result in results:
        if result["world_type"] == "controlled" and result["detectable_target"] is not None:
            p = result["confidence_alpha"]
            bins[min(int(p * 5), 4)].append((p, int(result["detectable_target"])))
    return [
        {
            "lower": i / 5,
            "upper": (i + 1) / 5,
            "n_worlds": len(rows),
            "mean_confidence": sum(p for p, _ in rows) / len(rows) if rows else None,
            "target_frequency": sum(y for _, y in rows) / len(rows) if rows else None,
        }
        for i, rows in enumerate(bins)
    ]
