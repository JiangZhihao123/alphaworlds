import json
from dataclasses import asdict, replace

import numpy as np
import polars as pl
import pytest
from alphaworlds_core.scoring import (
    ScoringDataError,
    aggregate_results,
    score_submission,
)
from alphaworlds_core.scoring_aggregate import private_confidence_reliability
from alphaworlds_core.scoring_calibration import (
    PositiveReference,
    fit_discovery_calibration,
)
from alphaworlds_core.scoring_reference import load_reference_calibration
from alphaworlds_core.scoring_statistics import audit_reference_calibration

PROFILE = "analytical-0.35-X/PCG64/v1/three-independent-128-bar-paths"
STRATUM = "linear/0.35-coefficient"
LAYOUT = ((128, 1),) * 3


def draws(domain, world, positive):
    for path in range(3):
        x, e, u = [
            np.random.default_rng(np.random.SeedSequence([domain, world, path, j])).normal(size=128)
            for j in range(3)
        ]
        oracle = 0.35 * x if positive else np.zeros_like(x)
        yield x, u, oracle, e + oracle


def reference(domain, world, positive):
    stats = []
    for x, u, oracle, target in draws(domain, world, positive):
        # Independent NumPy reference, without the production correlation or bootstrap code.
        baseline_ic = np.corrcoef(x, target)[0, 1]
        decoy_ic = np.corrcoef(u, target)[0, 1]
        if positive:
            stats.append(
                [
                    baseline_ic,
                    np.corrcoef(x, oracle)[0, 1],
                    np.corrcoef(u, oracle)[0, 1],
                    np.corrcoef(oracle, target)[0, 1],
                    decoy_ic,
                ]
            )
        else:
            stats.append([baseline_ic, 0, 0, 0, decoy_ic])
    return np.mean(stats, axis=0).tolist()


def test_preregistered_reference_operating_point_and_negative_comparator():
    null_fit = {f"5106-{i}": reference(5106, i, False)[0] for i in range(63)}
    null = {f"5107-{i}": reference(5107, i, False)[0] for i in range(128)}
    positive = {f"5108-{i}": reference(5108, i, True) for i in range(128)}
    result = audit_reference_calibration(null_fit, null, {k: v[0] for k, v in positive.items()})
    control = audit_reference_calibration(null_fit, null, {k: v[-1] for k, v in positive.items()})
    assert result["order_statistic"] == 61
    assert result["threshold"] == sorted(null_fit.values())[60]
    assert result["audit_null_exceedance"]["value"] < 0.20
    assert result["audit_positive_exceedance"]["value"] > 0.80
    assert control["audit_positive_exceedance"]["value"] < 0.20
    with pytest.raises(ScoringDataError, match="overlap"):
        audit_reference_calibration(null_fit, null, null)
    with pytest.raises(ScoringDataError, match="too few"):
        audit_reference_calibration({"only": 0.1}, null, {k: v[0] for k, v in positive.items()})


@pytest.fixture(scope="module")
def registered():
    fits = {f"6101-{i}": reference(6101, i, False)[0] for i in range(256)}
    decoys = {f"6102-{i}": reference(6102, i, True)[2] for i in range(256)}
    null = {f"6103-{i}": reference(6103, i, False)[0] for i in range(256)}
    positive = {f"6104-{i}": PositiveReference(*reference(6104, i, True)[:4]) for i in range(256)}
    args = {
        "profile": PROFILE,
        "positive_stratum": STRATUM,
        "path_layout": LAYOUT,
        "calibration_null": fits,
        "calibration_decoy": decoys,
        "audit_null": null,
        "audit_positive": positive,
    }
    return args, fit_discovery_calibration(**args)


def evaluate(rule, i=0, *, positive=True, prediction="oracle", **kwargs):
    paths, scores = [], []
    for p, (x, _, oracle, target) in enumerate(draws(6105, i, positive)):
        ids = [f"6105-{i}-{p}-{row}" for row in range(128)]
        paths.append(
            pl.DataFrame(
                {
                    "row_id": ids,
                    "asset_id": ["a"] * 128,
                    "timestamp": np.arange(128),
                    "oracle": oracle,
                    "target_return": target,
                }
            )
        )
        pred = {"oracle": x, "reverse": -x, "constant": np.ones(128), "abstain": x}[prediction]
        scores.append(pl.DataFrame({"row_id": ids, "score": pred}))
    params = {
        "paths": paths,
        "scores": scores if prediction != "abstain" else None,
        "world_type": "controlled",
        "has_target": positive,
        "confidence_alpha": 0.5,
        "decision": "insufficient_evidence" if prediction == "abstain" else "found",
        "calibration": rule,
        "calibration_profile": PROFILE,
        "world_id": f"6105-{i}",
        "signal_stratum": STRATUM if positive else None,
    }
    return score_submission(**(params | kwargs))


def test_locked_gates_scope_provenance_and_reproducibility(registered):
    args, rule = registered
    assert rule.qualified
    assert rule.audit_report()["null_reference"]["ci95"][1] <= 0.10
    assert rule.audit_report()["positive_decoy"]["ci95"][1] <= 0.10
    assert rule.audit_report()["positive_baseline"]["ci95"][0] >= 0.80
    assert rule.audit_report()["positive_oracle"]["ci95"][0] >= 0.80
    for r in [
        rule,
        load_reference_calibration(
            json.loads(
                json.dumps(
                    args | {"audit_positive": {k: asdict(v) for k, v in args["audit_positive"].items()}}
                )
            )
        ),
    ]:
        assert r.version == rule.version
        assert evaluate(r)["confirmed_discovery"] is True
        assert evaluate(r, prediction="reverse")["confirmed_discovery"] is False
        assert evaluate(r, prediction="constant")["confirmed_discovery"] is False
        assert evaluate(r, prediction="abstain")["confirmed_discovery"] is False
        assert evaluate(r, positive=False)["interpretation"] == "false_positive"
        assert evaluate(r, signal_stratum="weaker")["detectable_target"] is None
    for override in (
        {"world_id": "6101-0"},
        {"world_id": None},
        {"calibration_profile": "other"},
        {"signal_stratum": None},
        {"world_type": "realistic"},
    ):
        with pytest.raises(ScoringDataError):
            evaluate(rule, **override)
    wrong_layout = replace(rule, path_layout=((512, 1),) * 3)
    with pytest.raises(ScoringDataError, match="layout"):
        evaluate(wrong_layout)
    fail_args = args | {
        "audit_positive": {k: replace(v, baseline_recovery=-1.0) for k, v in args["audit_positive"].items()}
    }
    failed = fit_discovery_calibration(**fail_args)
    assert not failed.qualified and failed.version != rule.version
    with pytest.raises(ScoringDataError, match="unqualified"):
        evaluate(failed)
    with pytest.raises(ScoringDataError, match="overlap"):
        fit_discovery_calibration(**(args | {"audit_null": args["calibration_null"]}))


def test_calibrated_discovery_counts_include_abstentions_and_obey_scope(registered):
    _, rule = registered
    cases = [
        evaluate(rule, i, prediction="oracle" if i < 10 else "reverse" if i < 20 else "abstain")
        for i in range(30)
    ]
    cases += [
        evaluate(rule, i, positive=False, prediction="oracle" if i < 40 else "abstain") for i in range(30, 50)
    ]
    result = aggregate_results(cases)
    assert result["calibration_version"] == rule.version
    metrics = result["by_world_type"]["controlled"]["metrics"]
    assert metrics["tpr"]["n_worlds"] == 30 and metrics["tpr"]["value"] == 0.333
    assert metrics["miss_rate"]["value"] == 0.667 and metrics["precision"]["value"] == 0.333
    assert metrics["fpr"]["n_worlds"] == 20 and metrics["fpr"]["value"] == 0.5
    assert metrics["brier_score"]["value"] == 0.25 and metrics["brier_score"]["n_worlds"] == 50
    private_bins = private_confidence_reliability(cases)
    assert private_bins[2]["target_frequency"] == 0.6 and private_bins[2]["mean_confidence"] == 0.5
    outlier = dict(cases[0], confidence_alpha=1.0, brier_score={"value": 0.0, "reason": None})
    assert (
        aggregate_results([outlier, *cases[1:]])["by_world_type"]["controlled"]["metrics"]["brier_score"][
            "n_worlds"
        ]
        is None
    )
    weak = evaluate(rule, 50, signal_stratum="unqualified-strength")
    assert not weak["confirmed_discovery"] and weak["detectable_target"] is None
    assert (
        aggregate_results(cases + [weak])["by_world_type"]["controlled"]["metrics"]["precision"]["value"]
        is None
    )
    with pytest.raises(ScoringDataError, match="incompatible"):
        aggregate_results(cases + [evaluate(None, 51)])
