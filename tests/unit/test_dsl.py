import json

import numpy as np
import pytest
from alphaworlds_core.dsl import (
    FAMILIES,
    FEATURE_COLUMNS,
    MECHANISMS,
    InvalidExpression,
    evaluate_expression,
    make_expression,
    validate_expression,
)

X = {"op": "feature", "name": "feature_00"}
ONE = {"op": "constant", "value": 1}


def node(op, *args, **params):
    return {"op": op, "args": list(args), **params}


@pytest.mark.parametrize(
    "expression",
    [
        {"op": "eval", "code": "anything"},
        {"op": "feature", "name": "target_return"},
        {"op": "feature", "name": "oracle"},
        {"op": "feature", "name": "regime"},
        {"op": "feature", "name": "future_close"},
        {"op": "feature", "name": "feature_00", "offset": 1},
        {"op": "constant", "value": float("inf")},
        {"op": "constant", "value": float("nan")},
        {"op": "constant", "value": True},
        {"op": "constant", "value": 10**400},
        node("lag", X, bars=-1),
        node("lag", X, bars=0),
        node("lag", X, bars=49),
        node("lag", X, bars=True),
        node("lag", node("lag", X, bars=30), bars=19),
        node("threshold", X, value=0.2),
        node("gate", X, ONE),
        node("mul", X, node("threshold", X, value=0)),
        node("clip", X, lower=2, upper=1),
        node("clip", X, lower=-1),
        node("add", X),
        node("state_weight", ONE, window=4, low=-1, high=1),
        node("state_weight", node("threshold", node("lag", X, bars=47), value=0), window=3, low=-1, high=1),
    ],
)
def test_malformed_future_hidden_and_mistyped_trees_are_rejected(expression):
    with pytest.raises(InvalidExpression):
        validate_expression(expression)


def test_cycle_depth_and_node_budgets():
    cyclic = node("tanh")
    cyclic["args"].append(cyclic)
    deep, wide = X, X
    for _ in range(5):
        deep = node("abs", deep)
    for _ in range(4):
        wide = node("add", wide, wide)
    for expression in (cyclic, deep, wide):
        with pytest.raises(InvalidExpression, match="cyclic|budget"):
            validate_expression(expression)


def test_every_operator_has_causal_panel_semantics():
    x = np.array([[-1, 2], [3, -2], [-5, 4], [2, 5]], dtype=float)
    inputs = {"feature_00": x}
    gate = node("threshold", X, value=0)
    expected = [
        (ONE, np.ones_like(x)),
        (node("lag", X, bars=2), [[0, 0], [0, 0], [-1, 2], [3, -2]]),
        (node("add", X, ONE), x + 1),
        (node("mul", X, X), x * x),
        (node("tanh", X), np.tanh(x)),
        (node("abs", X), np.abs(x)),
        (node("square", X), x * x),
        (node("clip", X, lower=-2, upper=3), np.clip(x, -2, 3)),
        (node("gate", X, gate), np.maximum(x, 0)),
        (node("state_weight", gate, low=-1, high=1, window=2), [[-1, 1], [0, 0], [0, 0], [0, 1]]),
    ]
    for expression, result in expected:
        actual = evaluate_expression(expression, inputs)
        np.testing.assert_allclose(actual, result)
        for end in range(1, len(x)):
            np.testing.assert_array_equal(
                evaluate_expression(expression, {"feature_00": x[:end]}), actual[:end]
            )


def test_numeric_boundaries_fail_explicitly():
    for inputs in (
        {},
        {"feature_01": np.ones(3)},
        {"feature_00": np.array([np.nan])},
        {"feature_00": np.empty(0)},
        {"feature_00": np.zeros((2, 2, 2))},
        {"feature_00": np.ones(2) * 1e300},
    ):
        with pytest.raises(InvalidExpression):
            evaluate_expression(node("square", X), inputs)


def topology(expression):
    return expression["op"], tuple(topology(arg) for arg in expression.get("args", []))


@pytest.mark.parametrize("family", FAMILIES)
def test_frozen_split_trees_are_valid_and_prefix_invariant(family):
    assert MECHANISMS["training", family] != MECHANISMS["blind", family]
    features = dict(zip(FEATURE_COLUMNS, np.random.default_rng(9).normal(size=(32, 65, 2)), strict=True))
    shapes = {"training": set(), "blind": set()}
    for mode, structures in shapes.items():
        for seed in range(12):
            expression = make_expression(family=family, mode=mode, rng=np.random.default_rng(seed))
            assert json.loads(json.dumps(expression, allow_nan=False)) == expression
            full = evaluate_expression(expression, features)
            short = evaluate_expression(expression, {k: v[:33] for k, v in features.items()})
            np.testing.assert_array_equal(short, full[:33])
            structures.add(topology(expression))
    if family != "null":
        assert shapes["training"].isdisjoint(shapes["blind"])
