"""Fixed blind cohort projection. Inputs are trusted private scorer reports."""

import re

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
    return {
        "value": round(m["value"], 3),
        "n_worlds": count,
        "ci95": [round(v, 3) for v in m["ci95"]],
        "reason": None,
    }


def _supported(n: int, total: int) -> bool:
    return n >= MIN_BLIND_SUPPORT and (n == total or total - n >= MIN_BLIND_SUPPORT)


def _cohort(group: list[dict], kind: str, calibrated: bool) -> dict:
    total = len(group)
    positive = [r for r in group if r["has_target"]]
    negative = [r for r in group if not r["has_target"]]
    labels_supported = min(len(positive), len(negative)) >= MIN_BLIND_SUPPORT

    def safe_split(selected) -> bool:
        count = sum(selected(r) for r in group)
        if count in (0, total):
            return True
        for label in (positive, negative):
            n = sum(selected(r) for r in label)
            if min(n, len(label) - n) < MIN_BLIND_SUPPORT:
                return False
        return True

    # Selection (including a single intentionally flat or omitted predictor)
    # is known to the participant. Suppress both possible label placements.
    variable_split = safe_split(lambda r: r["has_variable_scores"])
    declaration_split = safe_split(lambda r: r["decision"] == "found")

    def mean(records: list[dict], key: str, *, conditioned: bool = False) -> dict:
        if conditioned and (not labels_supported or (key != "brier_score" and not variable_split)):
            return _hidden()
        values = [r["brier_score"] if key == "brier_score" else r["metrics"][key] for r in records]
        valid = [m for m in values if m["value"] is not None]
        if not (_supported(len(valid), len(records)) and _supported(len(valid), total)):
            return _hidden()
        return _release(macro(valid, unit="worlds", require_complete=True), len(valid))

    def rate(records: list[dict], successes: int) -> dict:
        if not labels_supported or not _supported(len(records), total):
            return _hidden()
        if 0 < successes < len(records) and min(successes, len(records) - successes) < MIN_BLIND_SUPPORT:
            return _hidden()
        # The agent knows who declared found. Publishing an extreme or small
        # declaration-by-label cell can identify a particular assignment.
        if not declaration_split:
            return _hidden()
        return _release(binomial_rate(successes, len(records)), len(records))

    metrics = {key: mean(group, key) for key in _COMMON}
    prefix = "" if kind == "controlled" else "injected_"
    for key in ("recovery_pearson", "recovery_spearman"):
        metrics[prefix + key] = mean(positive, key, conditioned=True)
    on_negative = rate(negative, sum(r["decision"] == "found" for r in negative))
    if kind == "realistic":
        metrics["paired_background_ic"] = mean(group, "paired_background_ic")
        metrics["uninjected_claim_rate"] = on_negative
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
            evidence_supported = variable_split and _supported(len(eligible), len(positive))
            metrics["tpr"] = rate(eligible, successes) if evidence_supported else _hidden()
            metrics["miss_rate"] = (
                rate(eligible, len(eligible) - successes) if evidence_supported else _hidden()
            )
            claims = [r for r in group if r["decision"] == "found"]
            unknown = any(r["has_target"] and r["detectable_target"] is None for r in claims)
            metrics["precision"] = _hidden() if unknown or not evidence_supported else rate(claims, successes)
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
            kind: _cohort([r for r in results if r["world_type"] == kind], kind, status == "calibrated")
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
