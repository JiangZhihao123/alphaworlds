"""Deterministic training truth and diagnostic templates."""

import re

from .scoring_contracts import RESULT_SCHEMA_VERSION, ScoringDataError, finite_number


class TruthUnavailable(ValueError):
    """Used by the service to deny truth outside completed training assignments."""


def _reveal_expression(node: dict) -> dict:
    # Serialize only the known generator DSL fields. Provenance can contain
    # seeds and private object references and is never attached to a reveal.
    ops = (
        "feature",
        "constant",
        "lag",
        "add",
        "mul",
        "tanh",
        "abs",
        "square",
        "clip",
        "threshold",
        "gate",
        "state_weight",
    )
    if type(node) is not dict or node.get("op") not in ops:
        raise ScoringDataError("invalid generated truth expression")
    out = {"op": node["op"]}
    if "name" in node:
        if not isinstance(node["name"], str) or not re.fullmatch(r"feature_[A-Za-z0-9_]{1,64}", node["name"]):
            raise ScoringDataError("invalid generated feature name")
        out["name"] = node["name"]
    for k in ("bars", "window", "value", "lower", "upper", "low", "high"):
        if k in node:
            finite_number(node[k], k, ScoringDataError)
            out[k] = node[k]
    if "args" in node:
        out["args"] = [_reveal_expression(arg) for arg in node["args"]]
    return out


def training_feedback(*, mode: str, truth: dict, result: dict) -> dict:
    """Call only after the service authorizes the completed, immutable assignment."""
    if mode != "training":
        raise TruthUnavailable("truth is available only for completed training")
    family = truth["family"]
    if family not in ("null", "linear", "nonlinear", "interaction", "conditional", "dynamic"):
        raise ScoringDataError("unknown truth family")
    if (family != "null") != result["has_target"] or truth.get("has_signal", result["has_target"]) != result[
        "has_target"
    ]:
        raise ScoringDataError("world truth and scoring label disagree")
    scope = "conditional_mean" if result["world_type"] == "controlled" else "injected_component_only"
    ground = {
        "family": family,
        "has_target": result["has_target"],
        "scope": scope,
        "expression": _reveal_expression(truth["expression"]),
    }
    for key in ("target_ic", "center", "coefficient"):
        if key in truth:
            ground[key] = finite_number(truth[key], key, ScoringDataError)

    rho = result["metrics"]["recovery_pearson"]
    if rho["value"] is None:
        diagnosis = [{"code": "RECOVERY_UNAVAILABLE", "metric": "recovery_pearson", "reason": rho["reason"]}]
    else:
        code = "NEGATIVE_SIGNED_RECOVERY" if rho["value"] < 0 else "MEASURED_SIGNED_RECOVERY"
        diagnosis = [{"code": code, "metric": "recovery_pearson", "value": rho["value"]}]
    diagnosis.append({"code": result["interpretation"].upper(), "decision": result["decision"]})
    limitations = ["The submitted experiment history has not been independently verified."]
    if result["calibration_status"] == "uncalibrated":
        limitations.append("Formal discovery evidence thresholds are uncalibrated for this evaluation.")
    elif result["has_target"] and result["detectable_target"] is None:
        limitations.append("The evaluation rule has no detectable-target qualification for this stratum.")
    if scope == "injected_component_only":
        limitations.append("The paired background can contain additional unknown directional signals.")
    evaluation = {
        k: result[k]
        for k in (
            "evaluator_version",
            "calibration_version",
            "calibration_status",
            "decision",
            "confidence_alpha",
            "detectable_target",
            "confirmed_discovery",
            "brier_score",
            "target_presence_brier",
            "economics",
            "n_paths",
            "n_rows",
            "metrics",
            "paths",
        )
    }
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "mode": mode,
        "ground_truth": ground,
        "evaluation": evaluation,
        "diagnosis": diagnosis,
        "limitations": limitations,
    }
