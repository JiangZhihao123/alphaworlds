import json
import math
from copy import deepcopy

import numpy as np
import polars as pl
import pytest
from alphaworlds_core.feedback import TruthUnavailable, training_feedback
from alphaworlds_core.scoring import (
    EVALUATOR_VERSION,
    InvalidSubmission,
    ScoringDataError,
    aggregate_results,
    fit_training_scale,
    score_submission,
)
from alphaworlds_core.scoring_aggregate import private_confidence_reliability


def panel(oracle, target, prefix="p", **extra):
    n = len(oracle)
    return pl.DataFrame(
        {
            "row_id": [f"{prefix}-{i}" for i in range(n)],
            "asset_id": ["a"] * n,
            "timestamp": list(range(n)),
            "oracle": oracle,
            "target_return": target,
            **extra,
        }
    )


def evaluate(paths, arrays=None, **kwargs):
    outputs = (
        [
            pl.DataFrame({"row_id": p["row_id"], "score": a}).reverse()
            for p, a in zip(paths, arrays, strict=True)
        ]
        if arrays is not None
        else None
    )
    params = {
        "world_type": "controlled",
        "has_target": True,
        "decision": "found" if outputs is not None else "insufficient_evidence",
        "confidence_alpha": 0.8,
    }
    return score_submission(paths=paths, scores=outputs, **(params | kwargs))


def value(report, key):
    return report["metrics"][key]["value"]


def test_ac05_oracle_equivalent_partial_reverse_random_constant_on_preregistered_paths():
    paths, all_scores = (
        [],
        {k: [] for k in ("oracle", "equivalent", "monotone", "partial", "reverse", "noise", "constant")},
    )
    for i in range(3):
        x, z, e, u = [
            np.random.default_rng(np.random.SeedSequence([5105, i, j])).normal(size=2048) for j in range(4)
        ]
        oracle = 0.01 * (x + z) / np.sqrt(2)
        paths.append(panel(oracle, oracle + 0.03 * e, prefix=str(i)))
        for k, a in zip(
            all_scores,
            (oracle, 0.1 + 2 * oracle, np.tanh(100 * oracle), x, -oracle, u, np.zeros(2048)),
            strict=True,
        ):
            all_scores[k].append(a)
    reports = {k: evaluate(paths, arrays) for k, arrays in all_scores.items()}
    for report in reports.values():
        assert len(report["paths"]) == 3 and report["n_rows"] == 6144
        assert report["calibration_status"] == "uncalibrated"
        assert report["confirmed_discovery"] is None
        json.dumps(report, allow_nan=False)
    for k, expected in (("oracle", 1), ("equivalent", 1), ("reverse", -1)):
        for stat in ("recovery_pearson", "recovery_spearman"):
            assert value(reports[k], stat) == pytest.approx(expected)
            assert all(p["metrics"][stat]["value"] == pytest.approx(expected) for p in reports[k]["paths"])
    assert value(reports["monotone"], "recovery_spearman") == pytest.approx(1)
    assert 0.8 < value(reports["monotone"], "recovery_pearson") < 0.99
    assert value(reports["partial"], "recovery_pearson") == pytest.approx(1 / np.sqrt(2), abs=0.06)
    assert abs(value(reports["noise"], "recovery_pearson")) < 0.06
    assert value(reports["oracle"], "return_ic") == pytest.approx(1 / np.sqrt(10), abs=0.06)
    assert value(reports["oracle"], "amplitude_rmse") == 0
    assert value(reports["equivalent"], "amplitude_rmse") > 0.05
    assert reports["constant"]["metrics"]["recovery_pearson"]["reason"] == "constant_score"
    assert reports["partial"]["metrics"]["recovery_pearson"]["ci95"] is None
    assert reports["partial"]["metrics"]["recovery_pearson"]["ci_reason"] == "fewer_than_30_independent_units"


def test_macro_is_equal_path_weighted_and_does_not_hide_missing_paths():
    paths = [panel(np.arange(n), np.arange(n), prefix=str(i)) for i, n in enumerate((4, 8, 80))]
    arrays = [paths[0]["oracle"], paths[1]["oracle"], -paths[2]["oracle"]]
    report = evaluate(paths, arrays)
    assert value(report, "recovery_pearson") == pytest.approx(1 / 3)
    assert report["metrics"]["recovery_pearson"]["ci95"] is None
    arrays[1] = np.zeros(8)
    m = evaluate(paths, arrays)["metrics"]["recovery_pearson"]
    assert m["value"] is None and m["reason"] == "incomplete_coverage"
    assert m["n_valid_paths"] == 2 and m["n_paths"] == 3
    absent = evaluate(paths)
    assert absent["metrics"]["return_ic"]["reason"] == "no_predictor"
    assert absent["decision"] == "insufficient_evidence"


def test_economics_uses_training_rms_next_return_simple_weighted_pnl_and_both_boundaries():
    # Constant long A, flip B from short to long. Hand-compute the two
    # equal-capital bars with initial opening and final liquidation.
    prices = [100.0, 100.0, 110.0, 90.0]
    p = pl.DataFrame(
        {
            "row_id": ["a0", "b0", "a1", "b1"],
            "asset_id": ["a", "b"] * 2,
            "timestamp": [0, 0, 1, 1],
            "close": prices,
            "oracle": [1, 0, 1, 0],
            "target_return": np.log([1.10, 0.90, 0.95, 1.01]),
        }
    )
    train = pl.DataFrame({"row_id": ["t0", "t1"], "score": [-2.0, 2.0]})
    scale = fit_training_scale(train)
    assert scale == 2 and fit_training_scale(train.with_columns(pl.lit(0.0).alias("score"))) is None
    tiny = pl.DataFrame({"row_id": [str(i) for i in range(8)], "score": [5e-324] + [0.0] * 7})
    assert fit_training_scale(tiny) is None
    output = [[2.0, -2.0, 2.0, 2.0]]
    report = evaluate([p], output, training_scale=scale)
    net = np.array([0.10 - 0.001, (-0.05 + 0.01) / 2 - 0.002])
    assert value(report, "net_log_return") == pytest.approx(np.log1p(net).sum())
    assert value(report, "turnover") == 3
    assert value(report, "max_drawdown") == pytest.approx(-net[1])
    assert value(report, "annualized_volatility") == pytest.approx(
        np.std(np.log1p(net), ddof=1) * math.sqrt(8760)
    )
    assert value(evaluate([p], output, training_scale=4), "net_log_return") != value(report, "net_log_return")
    assert evaluate([p], output)["metrics"]["net_log_return"]["reason"] == "training_scale_unavailable"
    assert (
        evaluate([p.drop("close")], output, training_scale=2)["metrics"]["turnover"]["reason"]
        == "price_unavailable"
    )
    assert (
        evaluate([p.head(3)], [output[0][:3]], training_scale=2)["metrics"]["turnover"]["reason"]
        == "unbalanced_asset_panel"
    )
    expected_momentum = [0, 0, np.log(1.1), np.log(0.9)]
    assert value(report, "momentum_return_ic") == pytest.approx(
        np.corrcoef(expected_momentum, p["target_return"])[0, 1]
    )


def test_boundaries_for_extreme_finite_scores_and_bankruptcy_are_json_safe():
    p = panel([-1.0, 1.0, 0.0], [1.0, 1.0, 1.0], close=[1.0, 2.0, 3.0])
    f = np.finfo(float).max
    result = evaluate([p], [[-f, f, 0.0]], training_scale=1e-250)
    assert value(result, "recovery_pearson") == pytest.approx(1)
    assert result["metrics"]["net_log_return"]["reason"] == "nonpositive_portfolio_equity"
    assert result["metrics"]["return_ic"]["reason"] == "constant_return"
    json.dumps(result, allow_nan=False)


def test_controlled_null_and_realistic_paired_scope():
    x, bg = np.arange(8.0) - 3.5, np.array([2.0, 0.0, 3.0, 5.0, 1.0, 4.0, 6.0, 7.0])
    no_injection = panel(np.zeros(8), bg, background_return=bg)
    strict = evaluate([no_injection], [bg], has_target=False)
    assert strict["interpretation"] == "false_positive"
    assert strict["metrics"]["recovery_pearson"]["reason"] == "controlled_null"
    assert value(strict, "return_ic") == pytest.approx(1)
    real = evaluate([no_injection], [bg], world_type="realistic", has_target=False)
    assert real["interpretation"] == "unverified_background_claim"
    assert real["brier_score"]["value"] is None
    assert real["metrics"]["recovery_pearson"]["reason"] == "no_injected_target"
    assert value(real, "paired_ic_difference") == pytest.approx(0)
    injected = panel(x, x + bg, background_return=bg)
    result = evaluate([injected], [x], world_type="realistic")
    assert value(result, "recovery_pearson") == pytest.approx(1)
    assert value(result, "paired_background_ic") == pytest.approx(np.corrcoef(x, bg)[0, 1])
    no_pair = evaluate([injected.drop("background_return")], [x], world_type="realistic")
    assert no_pair["metrics"]["paired_background_ic"]["reason"] == "paired_background_unavailable"
    with pytest.raises(ScoringDataError, match="reproduce"):
        evaluate([injected.with_columns(pl.lit(0.0).alias("background_return"))], [x], world_type="realistic")
    with pytest.raises(ScoringDataError, match="zero"):
        evaluate([injected], [x], has_target=False)


def test_strict_join_and_invalid_research_are_never_counted_as_null_results():
    path = panel([1.0, -1.0], [0.01, 0.02])
    good = pl.DataFrame({"row_id": path["row_id"], "score": [1.0, -1.0]})
    kwargs = {
        "paths": [path],
        "world_type": "controlled",
        "has_target": True,
        "decision": "found",
        "confidence_alpha": 0.6,
    }
    for bad in (
        [],
        [None],
        [good.head(1)],
        [good.with_columns(pl.lit("p-0").alias("row_id"))],
        [good.with_columns(pl.Series("row_id", ["p-0", "x"]))],
        [good.with_columns(pl.Series("row_id", ["p-0", None]))],
        [good.with_columns(pl.lit(None, dtype=pl.Float64).alias("score"))],
        [good.with_columns(pl.lit(float("nan")).alias("score"))],
        [good.with_columns(pl.lit(float("inf")).alias("score"))],
        [good.with_columns(pl.lit("1.0").alias("score"))],
        [good.with_columns(pl.lit(1).alias("extra"))],
        None,
    ):
        with pytest.raises(InvalidSubmission):
            score_submission(scores=bad, **kwargs)
    for fields in ({"decision": "maybe"}, {"confidence_alpha": 1.1}, {"confidence_alpha": False}):
        with pytest.raises(InvalidSubmission):
            score_submission(scores=[good], **(kwargs | fields))
    for bad_path in (
        path.with_columns(pl.lit(float("nan")).alias("oracle")),
        path.with_columns(pl.lit(None, dtype=pl.Float64).alias("target_return")),
        path.with_columns(pl.lit(1).alias("timestamp")),
    ):
        with pytest.raises(ScoringDataError):
            score_submission(scores=[good], **(kwargs | {"paths": [bad_path]}))
    with pytest.raises(ScoringDataError, match="reuse row"):
        evaluate([path, path], [[1, 2], [1, 2]])


def test_fixed_cohort_rates_privacy_and_world_level_weighting():
    positives, nulls = [], []
    for i in range(20):
        n = 5 if i < 10 else 30
        signal, returns = np.arange(n), np.arange(n) * 0.02
        a = panel(signal, returns)
        b = panel(np.zeros(n), returns)
        # Exactly ten declarations in each stratum; everyone submits scores.
        d = "found" if i % 2 else "insufficient_evidence"
        positives.append(evaluate([a], [signal if i < 10 else -signal], decision=d))
        nulls.append(evaluate([b], [signal], decision=d, has_target=False))
    cohort = positives + nulls
    public = aggregate_results(cohort)
    assert public == aggregate_results(list(reversed(cohort)))
    c = public["by_world_type"]["controlled"]
    assert c["n_worlds"] == 40
    m = c["metrics"]
    assert m["fpr"]["value"] == 0.5 and m["fpr"]["n_worlds"] == 20
    assert m["recovery_pearson"]["value"] == 0 and m["recovery_pearson"]["n_worlds"] == 20
    assert m["brier_score"]["value"] is None
    assert positives[0]["brier_score"]["reason"] == "detectability_unqualified"
    assert positives[0]["target_presence_brier"]["value"] == pytest.approx(0.04)
    assert all(m[k]["reason"] == "uncalibrated" for k in ("tpr", "precision", "miss_rate"))
    assert set(m["fpr"]) == {"value", "reason", "ci95", "n_worlds"}
    assert public["by_world_type"]["realistic"]["n_worlds"] == 0
    assert "fpr" not in public["by_world_type"]["realistic"]["metrics"]
    for forbidden in ("paths", "has_target", "decision", "row_id", "confidence_alpha", "oracle", "family"):
        assert f'"{forbidden}"' not in json.dumps(public, allow_nan=False)
    assert all(
        v["value"] is None
        for v in aggregate_results(positives[:1])["by_world_type"]["controlled"]["metrics"].values()
    )
    altered = dict(positives[0], evaluator_version="different")
    with pytest.raises(ScoringDataError):
        aggregate_results([cohort[0], altered])
    one_claim = [dict(r, decision="not_found") for r in cohort]
    one_claim[0]["decision"] = "found"
    assert aggregate_results(one_claim)["by_world_type"]["controlled"]["metrics"]["fpr"]["n_worlds"] is None
    heterogeneous = [*cohort[:-1], dict(cohort[-1], confidence_alpha=0.123456)]
    assert (
        aggregate_results(heterogeneous)["by_world_type"]["controlled"]["metrics"]["brier_score"]["value"]
        is None
    )
    for single in (0, -1):
        minority = cohort.copy()
        minority[single] = dict(minority[single], predictor_state="partly_constant")
        statistic = aggregate_results(minority)["by_world_type"]["controlled"]["metrics"]["recovery_pearson"]
        assert statistic == {
            "value": None,
            "reason": "insufficient_cohort_support",
            "n_worlds": None,
            "ci95": None,
        }


def test_private_reliability_bins_and_training_reveal():
    paths = [panel([1.0, 2.0, 3.0], [0.1, 0.2, 0.3])]
    result = evaluate(paths, [[3.0, 2.0, 1.0]], confidence_alpha=1.0)
    negative = evaluate([panel([0.0] * 3, [0.1, 0.2, 0.3])], has_target=False, confidence_alpha=0.2)
    real = evaluate(paths, [[1.0, 1.0, 1.0]], world_type="realistic")
    bins = private_confidence_reliability([result, negative, real])
    assert [b["n_worlds"] for b in bins] == [0, 1, 0, 0, 0]
    assert bins[0]["target_frequency"] is None and bins[1]["target_frequency"] == 0
    truth = {
        "family": "linear",
        "expression": {"op": "feature", "name": "feature_00", "private_url": "private-secret"},
        "coefficient": 1.0,
        "target_ic": 0.2,
        "seed": "private-secret",
    }
    feedback = training_feedback(
        mode="training", truth=truth, result={**result, "object_key": "private-secret"}
    )
    assert feedback["evaluation"]["evaluator_version"] == EVALUATOR_VERSION
    assert feedback["diagnosis"][0]["code"] == "NEGATIVE_SIGNED_RECOVERY"
    assert "private-secret" not in json.dumps(feedback, allow_nan=False)
    with pytest.raises(TruthUnavailable):
        training_feedback(mode="blind", truth={}, result={})
    bad = deepcopy(truth)
    bad["family"] = "null"
    with pytest.raises(ScoringDataError):
        training_feedback(mode="training", truth=bad, result=result)


def test_validation_check_uses_observed_path_directions():
    target = [-1.0, -1.0, 1.0, 1.0]
    paths = [panel(target, target, prefix=str(i)) for i in range(4)]
    scores = [target, target[::-1], [-1.0, 1.0, -1.0, 1.0], [1.0] * 4]
    result = evaluate(paths, scores)
    truth = {"family": "linear", "expression": {"op": "feature", "name": "feature_00"}}
    check = training_feedback(mode="training", truth=truth, result=result)["validation_check"]
    assert check["held_out_paths"] == [
        {"path": i, "direction": direction, "return_ic": path["metrics"]["return_ic"]}
        for i, (path, direction) in enumerate(
            zip(result["paths"], ["positive", "negative", "zero", "unavailable"], strict=True), 1
        )
    ]
    assert check["held_out_paths"][-1]["return_ic"]["reason"] == "constant_score"


def test_validation_check_preserves_absent_predictor_and_unknown_background():
    path = panel([0.0] * 3, [0.1, 0.2, 0.3])
    result = evaluate([path], world_type="realistic", has_target=False)
    truth = {"family": "null", "expression": {"op": "constant", "value": 0.0}}
    check = training_feedback(mode="training", truth=truth, result=result)["validation_check"]
    assert check["held_out_paths"] == [
        {"path": 1, "direction": "unavailable", "return_ic": {"value": None, "reason": "no_predictor"}}
    ]
    assert "No predictor was submitted" in check["interpretation"]
    assert "background association remains unverified" in check["interpretation"]
    assert "insufficient_evidence" in check["next_steps"][-1]


def test_joint_blind_release_hides_the_single_scored_abstainer_in_both_truth_placements():
    answers = []
    for lone_positive in (20, 21):
        positives = {*range(10), *range(22, 31), lone_positive}
        cohort = []
        for i in range(40):
            x = np.arange(8, dtype=float)
            label = i in positives
            p = panel(x if label else np.zeros_like(x), x / 100, prefix=str(i))
            d = "found" if i < 20 else "insufficient_evidence"
            cohort.append(evaluate([p], [x] if i <= 20 else None, has_target=label, decision=d))
        answers.append(aggregate_results(cohort))
    assert answers[0] == answers[1]
    metrics = answers[0]["by_world_type"]["controlled"]["metrics"]
    for k in ("fpr", "recovery_pearson", "recovery_spearman", "brier_score"):
        assert metrics[k] == {
            "value": None,
            "n_worlds": None,
            "ci95": None,
            "reason": "insufficient_cohort_support",
        }
    assert metrics["return_ic"]["n_worlds"] == 21 and metrics["return_ic"]["ci95"] is None


def test_realistic_injected_declarations_remain_distinct_from_background_claims():
    x = np.arange(8.0)
    bg = np.array([1.0, 2.0, 0.0, 4.0, 3.0, 6.0, 5.0, 7.0])
    results = []
    for found_positive in (5, 15):
        reports = []
        for i in range(40):
            injected = i < 20
            oracle = x if injected else np.zeros_like(x)
            p = panel(oracle, bg + oracle, prefix=str(i), background_return=bg)
            decision = "found" if i < found_positive or 20 <= i < 30 else "not_found"
            reports.append(evaluate([p], [x], world_type="realistic", has_target=injected, decision=decision))
        results.append(aggregate_results(reports)["by_world_type"]["realistic"]["metrics"])
    assert [m["injected_claim_rate"]["value"] for m in results] == [0.25, 0.75]
    assert [m["uninjected_claim_rate"]["value"] for m in results] == [0.5, 0.5]
    assert all("fpr" not in m for m in results)
