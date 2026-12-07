"""The frozen, internal expression language for observable, causal alpha."""

import math
from collections.abc import Mapping
from types import MappingProxyType

import numpy as np

DSL_VERSION = "alpha-dsl/1"
FEATURE_COLUMNS = tuple(f"feature_{i:02d}" for i in range(32))
MAX_DEPTH, MAX_NODES, MAX_LOOKBACK = 4, 24, 48
FAMILIES = ("null", "linear", "nonlinear", "interaction", "conditional", "dynamic")
MECHANISMS = MappingProxyType(
    {
        ("training", "null"): "geometric-regime-null/1",
        ("blind", "null"): "bounded-duration-null/1",
        ("training", "linear"): "current-linear/1",
        ("blind", "linear"): "distributed-lag/1",
        ("training", "nonlinear"): "saturating/1",
        ("blind", "nonlinear"): "even-lag/1",
        ("training", "interaction"): "saturating-product/1",
        ("blind", "interaction"): "clipped-lag-product/1",
        ("training", "conditional"): "level-gate/1",
        ("blind", "conditional"): "magnitude-lag-gate/1",
        ("training", "dynamic"): "level-switch/1",
        ("blind", "dynamic"): "lagged-state-decay/1",
    }
)


class InvalidExpression(ValueError):
    """The input falls outside the DSL or its numeric domain."""


# Each entry declares the exact parameters, child types and return type.
_OPS = {
    "feature": ({"name"}, (), "number"),
    "constant": ({"value"}, (), "number"),
    "lag": ({"bars"}, ("number",), "number"),
    "add": (set(), ("number", "number"), "number"),
    "mul": (set(), ("number", "number"), "number"),
    "tanh": (set(), ("number",), "number"),
    "abs": (set(), ("number",), "number"),
    "square": (set(), ("number",), "number"),
    "clip": ({"lower", "upper"}, ("number",), "number"),
    "threshold": ({"value"}, ("number",), "boolean"),
    "gate": (set(), ("number", "boolean"), "number"),
    "state_weight": ({"low", "high", "window"}, ("boolean",), "number"),
}


def _finite_number(value: object) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def validate_expression(expression: dict) -> None:
    """Validate a JSON tree, including cumulative lookback across nested nodes."""
    count = 0

    def visit(node: dict, depth: int, parents: set[int]) -> tuple[str, int]:
        nonlocal count
        count += 1
        if id(node) in parents or depth > MAX_DEPTH or count > MAX_NODES:
            raise InvalidExpression("cyclic expression or tree budget exceeded")
        if type(node) is not dict or type(op := node.get("op")) is not str or op not in _OPS:
            raise InvalidExpression("unknown DSL operation")
        params, inputs, result = _OPS[op]
        fields = {"op", *params}
        if inputs:
            fields.add("args")
        if set(node) != fields:
            raise InvalidExpression(f"unexpected or missing fields for {op}")
        args = node.get("args", [])
        if type(args) is not list or len(args) != len(inputs):
            raise InvalidExpression(f"invalid arguments for {op}")
        if op == "feature" and node["name"] not in FEATURE_COLUMNS:
            raise InvalidExpression("feature must name a registered observable")
        for key in params & {"value", "lower", "upper", "low", "high"}:
            if not _finite_number(node[key]):
                raise InvalidExpression(f"{key} must be a finite JSON number")
        if op == "clip" and node["lower"] >= node["upper"]:
            raise InvalidExpression("clip bounds must be increasing")
        for key in params & {"bars", "window"}:
            if type(node[key]) is not int or not 1 <= node[key] <= MAX_LOOKBACK:
                raise InvalidExpression(f"{key} must be an integer from 1 to {MAX_LOOKBACK}")

        lookback = 0
        for child, required in zip(args, inputs, strict=True):
            actual, history = visit(child, depth + 1, parents | {id(node)})
            if actual != required:
                raise InvalidExpression(f"{op} requires {required}, got {actual}")
            lookback = max(lookback, history)
        if op == "lag":
            lookback += node["bars"]
        if op == "state_weight":
            lookback += node["window"] - 1
        if lookback > MAX_LOOKBACK:
            raise InvalidExpression("cumulative lookback exceeds the bar budget")
        return result, lookback

    if visit(expression, 0, set())[0] != "number":
        raise InvalidExpression("the signal must be numeric")


def evaluate_expression(expression: dict, features: Mapping[str, np.ndarray]) -> np.ndarray:
    """Evaluate on one chronological path, (time,) or (time, assets)."""
    validate_expression(expression)
    if not features:
        raise InvalidExpression("an observable panel is required")
    shape = np.shape(next(iter(features.values())))
    if len(shape) not in (1, 2) or 0 in shape:
        raise InvalidExpression("features must have time, optionally followed by assets")

    def run(node: dict) -> np.ndarray:
        op = node["op"]
        if op == "feature":
            name = node["name"]
            if name not in features:
                raise InvalidExpression(f"missing observable {name}")
            value = np.asarray(features[name], dtype=np.float64)
            if value.shape != shape or not np.isfinite(value).all():
                raise InvalidExpression(f"invalid observable panel for {name}")
            return value
        if op == "constant":
            return np.broadcast_to(float(node["value"]), shape)
        args = [run(child) for child in node["args"]]
        x = args[0]
        if op == "lag":
            k = node["bars"]
            result = np.zeros_like(x)
            result[k:] = x[:-k]
            return result
        if op == "add":
            return x + args[1]
        if op == "mul":
            return x * args[1]
        if op == "tanh":
            return np.tanh(x)
        if op == "abs":
            return np.abs(x)
        if op == "square":
            return np.square(x)
        if op == "clip":
            return np.clip(x, node["lower"], node["upper"])
        if op == "threshold":
            return x > node["value"]
        if op == "gate":
            return np.where(args[1], x, 0.0)
        # state_weight averages observed flags over a trailing finite window.
        window = node["window"]
        total = np.cumsum(x, axis=0, dtype=np.int64)
        total[window:] -= total[:-window]
        length = np.minimum(np.arange(1, shape[0] + 1), window)
        if len(shape) == 2:
            length = length[:, None]
        return node["low"] + (node["high"] - node["low"]) * (total / length)

    try:
        with np.errstate(over="raise", invalid="raise"):
            value = run(expression)
    except (FloatingPointError, OverflowError) as exc:
        raise InvalidExpression("non-finite expression result") from exc
    if not np.isfinite(value).all():
        raise InvalidExpression("non-finite expression result")
    return value


def _node(op: str, *args: dict, **params) -> dict:
    return {"op": op, "args": list(args), **params}


def make_expression(*, family: str, mode: str, rng: np.random.Generator) -> dict:
    """Draw only from the frozen mechanism family for this split."""
    if (mode, family) not in MECHANISMS:
        raise InvalidExpression("unknown mode or signal family")
    if family == "null":
        return {"op": "constant", "value": 0.0}
    names = rng.choice(FEATURE_COLUMNS, size=3, replace=False)
    x, y, z = ({"op": "feature", "name": str(name)} for name in names)
    weight = float(rng.choice([-1, 1]) * rng.uniform(0.7, 1.4))
    signed = _node("mul", {"op": "constant", "value": weight}, x)
    k = int(rng.integers(1, 5))
    lagged = _node("lag", signed, bars=k)
    blind = mode == "blind"
    if family == "linear":
        driver = lagged if blind else signed
        # The secondary driver is optional; its sign and support vary by world.
        if rng.random() < 0.75:
            alt = _node("lag", y, bars=k + 1) if blind else y
            w = float(rng.uniform(0.25, 0.65) * rng.choice([-1, 1]))
            driver = _node("add", driver, _node("mul", {"op": "constant", "value": w}, alt))
        return driver
    if family == "nonlinear":
        if blind:
            transform = str(rng.choice(["abs", "square"]))
            return _node(
                "mul", {"op": "constant", "value": weight}, _node(transform, _node("lag", x, bars=k))
            )
        return _node("tanh", signed)
    if family == "interaction":
        if blind:
            bound = float(rng.uniform(0.6, 1.4))
            return _node("mul", lagged, _node("clip", y, lower=-bound, upper=bound))
        return _node("tanh", _node("mul", signed, y))
    if family == "conditional":
        if blind:
            active = _node("threshold", _node("abs", y), value=float(rng.uniform(0.45, 0.95)))
            return _node("gate", lagged, active)
        active = _node("threshold", y, value=float(rng.uniform(-0.45, 0.45)))
        return _node("gate", signed, active)
    state = _node("lag", z, bars=k) if blind else z
    active = _node("threshold", state, value=float(rng.uniform(-0.4, 0.4)))
    weight_t = _node(
        "state_weight",
        active,
        low=-weight,
        high=weight * float(rng.uniform(0.7, 1.3)),
        window=int(rng.integers(3, 9)) if blind else 1,
    )
    return _node("mul", x, weight_t)
