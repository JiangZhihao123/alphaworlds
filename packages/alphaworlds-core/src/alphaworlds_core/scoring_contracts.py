"""Data contracts shared by the trusted scorer and the numeric interpreter."""

import math

import numpy as np
import polars as pl

EVALUATOR_VERSION = "alpha-evaluator-v0.1.1"
RESULT_SCHEMA_VERSION = "1.0"


class InvalidSubmission(ValueError):
    """An invalid decision, expression or predictor output."""


class ScoringDataError(ValueError):
    """Inconsistent evaluator inputs. Do not record a research failure."""


def finite_number(value: object, field: str, error: type[ValueError]) -> float:
    if type(value) not in (int, float):
        raise error(f"{field} must be a finite number")
    try:
        number = float(value)
    except OverflowError as exc:
        raise error(f"{field} exceeds the numeric range") from exc
    if not math.isfinite(number):
        raise error(f"{field} must be finite")
    return number


def check_row_ids(frame: pl.DataFrame, error: type[ValueError]) -> None:
    if not isinstance(frame, pl.DataFrame) or frame.is_empty():
        raise error("expected a nonempty Polars DataFrame")
    if frame.schema.get("row_id") != pl.String:
        raise error("row_id must be a string column")
    ids = frame["row_id"]
    if ids.null_count() or (ids == "").any() or ids.n_unique() != frame.height:
        raise error("row_id must be nonempty, nonnull and unique within a path")


def check_panel(frame: pl.DataFrame) -> None:
    check_row_ids(frame, ScoringDataError)
    schema = frame.schema
    if "asset_id" not in schema or "timestamp" not in schema:
        raise ScoringDataError("asset_id and timestamp are required")
    if schema["asset_id"] != pl.String and not schema["asset_id"].is_integer():
        raise ScoringDataError("asset_id must be a string or integer")
    if not (schema["timestamp"].base_type() in (pl.Datetime, pl.Date) or schema["timestamp"].is_integer()):
        raise ScoringDataError("timestamp must be a datetime, date or integer bar index")
    if frame["asset_id"].null_count() or frame["timestamp"].null_count():
        raise ScoringDataError("asset_id and timestamp must be nonnull")
    if schema["asset_id"] == pl.String and (frame["asset_id"] == "").any():
        raise ScoringDataError("asset_id must be nonempty")
    if frame.select("asset_id", "timestamp").is_duplicated().any():
        raise ScoringDataError("duplicate asset and timestamp")


def numeric_column(frame: pl.DataFrame, name: str, error: type[ValueError]) -> np.ndarray:
    if name not in frame.schema or not frame.schema[name].is_numeric():
        raise error(f"{name} must be a numeric column")
    column = frame[name]
    if column.null_count():
        raise error(f"{name} contains a null")
    values = column.cast(pl.Float64).to_numpy()
    if not np.isfinite(values).all():
        raise error(f"{name} contains a nonfinite value")
    return values


def check_score_frame(frame: pl.DataFrame) -> None:
    check_row_ids(frame, InvalidSubmission)
    if set(frame.columns) != {"row_id", "score"}:
        raise InvalidSubmission("output must contain exactly row_id and score")
    numeric_column(frame, "score", InvalidSubmission)
