import json
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest
from alphaworlds_core.predictor import (
    InvalidSubmission,
    predict_expression,
    validate_expression,
)
from alphaworlds_core.scoring_contracts import ScoringDataError


def feature(name="feature_x"):
    return {"op": "feature", "name": name}


def lag(arg, n):
    return {"op": "lag", "arg": arg, "periods": n}


def market():
    times = [datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=i) for i in range(4)]
    return pl.DataFrame(
        {
            "row_id": [f"{a}{i}" for i in range(4) for a in "ab"],
            "asset_id": ["a", "b"] * 4,
            "timestamp": [t for t in times for _ in "ab"],
            "feature_x": [1, 100, 2, 101, 3, 102, 4, 103],
            "close": [5] * 8,
            "target_return": [0.5] * 8,
            "oracle": [9.0] * 8,
        }
    )


def test_lags_are_causal_panel_local_and_return_original_row_order():
    expr = {"op": "add", "args": [feature(), lag(lag(feature(), 1), 1)]}
    frame = market().reverse()
    result = predict_expression(expr, frame)
    assert result["row_id"].to_list() == frame["row_id"].to_list()
    assert result["score"].to_list() == [204, 6, 202, 4, 101, 2, 100, 1]
    for time in frame["timestamp"].unique():
        history = frame.filter(pl.col("timestamp") <= time)
        expected = result.filter(pl.col("row_id").is_in(history["row_id"].to_list()))
        assert predict_expression(expr, history).equals(expected)
    assert predict_expression(expr, frame.drop("target_return", "oracle")).equals(result)
    assert result.columns == ["row_id", "score"]


def test_explicit_null_policy_numeric_operators_and_no_historical_rows():
    frame = market().head(1).with_columns(pl.lit(None).alias("feature_x"))
    with pytest.raises(InvalidSubmission, match="fill"):
        predict_expression(feature(), frame)
    x = {**feature(), "fill": -3}
    clipped = {"op": "clip", "min": -2, "max": 2, "arg": x}
    absolute = {"op": "abs", "arg": clipped}
    gate = {"op": "threshold", "arg": feature("close"), "value": 5}
    assert predict_expression(absolute, frame)["score"].item() == 2.0
    assert predict_expression(gate, frame)["score"].item() == 0
    assert predict_expression(lag(x, 48), frame)["score"].item() == 0
    tree = {"op": "sub", "args": [{"op": "square", "arg": x}, {"op": "constant", "value": 4}]}
    assert predict_expression(tree, frame)["score"].item() == 5


@pytest.mark.parametrize(
    "expr",
    [
        feature("row_id"),
        feature("target_return"),
        feature("oracle"),
        feature("background_return"),
        feature("feature_*"),
        feature("future_close"),
        {"op": "lead", "arg": feature()},
        {"op": "constant", "value": True},
        {"op": "constant", "value": float("nan")},
        {"op": "constant", "value": float("inf")},
        {"op": "constant", "value": 10**1000},
        {"op": "add", "args": [feature()]},
        {"op": "add", "args": [feature()] * 3},
        {"op": "add", "args": (feature(), feature())},
        {**feature(), "unknown": True},
        {"op": ["feature"]},
        "feature_x",
        lag(feature(), -1),
        lag(feature(), True),
        lag(lag(feature(), 48), 1),
        {"op": "clip", "min": 3, "max": 2, "arg": feature()},
    ],
)
def test_tree_contract_rejects_invalid_input(expr):
    with pytest.raises(InvalidSubmission):
        validate_expression(expr)


def test_tree_resource_budget_cycle_and_numerical_overflow_fail_explicitly():
    expr = feature()
    for _ in range(4):
        expr = {"op": "mul", "args": [expr, expr]}
    with pytest.raises(InvalidSubmission, match="node limit"):
        validate_expression(json.loads(json.dumps(expr)))
    cycle = {"op": "abs"}
    cycle["arg"] = cycle
    with pytest.raises(InvalidSubmission, match="depth"):
        validate_expression(cycle)
    huge = {"op": "tanh", "arg": {"op": "square", "arg": {"op": "constant", "value": 1e250}}}
    with pytest.raises(InvalidSubmission, match="nonfinite intermediate"):
        predict_expression(huge, market())


def test_malformed_panel_or_incompatible_feature_is_rejected():
    frame = market()
    with pytest.raises(InvalidSubmission, match="absent"):
        predict_expression(feature("feature_missing"), frame)
    with pytest.raises(ScoringDataError):
        predict_expression(feature(), frame.with_columns(pl.lit("a").alias("asset_id")))
    with pytest.raises(ScoringDataError):
        predict_expression(feature(), frame.with_columns(pl.lit("id").alias("row_id")))
    with pytest.raises(ScoringDataError, match="nonempty"):
        predict_expression(feature(), frame.with_columns(pl.lit("").alias("asset_id")))
    with pytest.raises(ScoringDataError, match="numeric dtype"):
        predict_expression(feature(), frame.with_columns(pl.lit("bad").alias("feature_x")))
    for bad in [float("inf"), float("nan")]:
        with pytest.raises(ScoringDataError, match="nonfinite"):
            predict_expression({**feature(), "fill": 0.0}, frame.with_columns(pl.lit(bad).alias("feature_x")))
