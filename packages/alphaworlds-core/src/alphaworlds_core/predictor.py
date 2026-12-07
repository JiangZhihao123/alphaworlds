"""Causal, bounded interpreter for the public JSON predictor contract."""

import re

import numpy as np
import polars as pl

from .scoring_contracts import (
    InvalidSubmission,
    ScoringDataError,
    check_panel,
    finite_number,
)

PREDICTOR_VERSION = "numeric-expression-v1"
MAX_DEPTH = 4
MAX_NODES = 24
MAX_LOOKBACK = 48
_MARKET_FIELDS = {"open", "high", "low", "close", "volume", "funding_rate", "open_interest"}
_FEATURE = re.compile(r"feature_[A-Za-z0-9_]{1,64}")
_BINARY = {"add": np.add, "sub": np.subtract, "mul": np.multiply}
_UNARY = {"abs": np.abs, "square": np.square, "tanh": np.tanh}
_KEYS = {
    "feature": {"op", "name"},
    "constant": {"op", "value"},
    **{op: {"op", "args"} for op in _BINARY},
    **{op: {"op", "arg"} for op in _UNARY},
    "lag": {"op", "arg", "periods"},
    "clip": {"op", "arg", "min", "max"},
    "threshold": {"op", "arg", "value"},
}


def _features(expression: dict) -> set[str]:
    count = 0
    names = set()

    def visit(node: dict, depth: int, lookback: int) -> None:
        nonlocal count
        count += 1
        if depth > MAX_DEPTH or count > MAX_NODES:
            raise InvalidSubmission("expression exceeds the depth or node limit")
        if type(node) is not dict or len(node) > 4:
            raise InvalidSubmission("each node must be a JSON object of the specified shape")
        op = node.get("op")
        if type(op) is not str or len(op) > 9 or op not in _KEYS:
            raise InvalidSubmission("unknown expression operator")
        keys = _KEYS[op]
        if op == "feature" and "fill" in node:
            keys = keys | {"fill"}
            finite_number(node["fill"], "fill", InvalidSubmission)
        if node.keys() != keys:
            raise InvalidSubmission(f"unexpected or missing field for {op}")
        if op == "feature":
            name = node["name"]
            if (
                type(name) is not str
                or len(name) > 72
                or not (name in _MARKET_FIELDS or _FEATURE.fullmatch(name))
            ):
                raise InvalidSubmission("feature must name an observable numeric column")
            names.add(name)
        elif op == "constant":
            finite_number(node["value"], "value", InvalidSubmission)
        elif op in _BINARY:
            if type(node["args"]) is not list or len(node["args"]) != 2:
                raise InvalidSubmission(f"{op} requires exactly two arguments")
            for child in node["args"]:
                visit(child, depth + 1, lookback)
        else:
            if op == "lag":
                periods = node["periods"]
                if type(periods) is not int or not 1 <= periods <= MAX_LOOKBACK - lookback:
                    raise InvalidSubmission("lag must fit the cumulative lookback limit")
                lookback += periods
            elif op == "clip":
                low = finite_number(node["min"], "min", InvalidSubmission)
                high = finite_number(node["max"], "max", InvalidSubmission)
                if low > high:
                    raise InvalidSubmission("clip min exceeds max")
            elif op == "threshold":
                finite_number(node["value"], "value", InvalidSubmission)
            visit(node["arg"], depth + 1, lookback)

    visit(expression, 0, 0)
    return names


def validate_expression(expression: dict) -> None:
    """Validate the public tree before accepting or hashing a submission."""
    _features(expression)


def predict_expression(expression: dict, observations: pl.DataFrame) -> pl.DataFrame:
    """Return one finite score per input row in its original order."""
    features = _features(expression)
    check_panel(observations)
    if not features.issubset(observations.columns):
        raise InvalidSubmission("a referenced feature is absent from the observations")
    frame = (
        observations.select("row_id", "asset_id", "timestamp", *sorted(features))
        .with_row_index("_ordinal")
        .sort("asset_id", "timestamp")
    )
    assets = frame["asset_id"].to_numpy()

    def evaluate(node: dict) -> np.ndarray:
        op = node["op"]
        if op == "feature":
            column = frame[node["name"]]
            if not column.dtype.is_numeric() and column.dtype != pl.Null:
                raise ScoringDataError("observable feature must have a numeric dtype")
            column = column.cast(pl.Float64)
            if column.null_count():
                if "fill" not in node:
                    raise InvalidSubmission("nullable feature requires an explicit fill value")
                column = column.fill_null(float(node["fill"]))
            values = column.to_numpy()
            if not np.isfinite(values).all():
                raise ScoringDataError("observable feature contains a nonfinite value")
            return values
        if op == "constant":
            return np.full(frame.height, float(node["value"]))
        if op in _BINARY:
            left, right = node["args"]
            return _BINARY[op](evaluate(left), evaluate(right))
        values = evaluate(node["arg"])
        if op in _UNARY:
            return _UNARY[op](values)
        if op == "clip":
            return np.clip(values, float(node["min"]), float(node["max"]))
        if op == "threshold":
            return (values > float(node["value"])).astype(np.float64)
        # A lag sees only preceding observations in the same sorted asset.
        n = node["periods"]
        result = np.zeros(frame.height)
        result[n:] = np.where(assets[n:] == assets[:-n], values[:-n], 0.0)
        return result

    try:
        with np.errstate(over="raise", invalid="raise"):
            score = evaluate(expression)
    except FloatingPointError as exc:
        raise InvalidSubmission("nonfinite intermediate predictor value") from exc
    return frame.with_columns(pl.Series("score", score)).sort("_ordinal").select("row_id", "score")
