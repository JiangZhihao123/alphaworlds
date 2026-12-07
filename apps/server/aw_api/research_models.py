"""The single public argument contract for the seven Remote MCP tools."""

import json
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator,
)

Mode = Literal["training", "blind"]
WorldType = Literal["controlled", "realistic"]
Decision = Literal["found", "not_found", "insufficient_evidence"]
MAX_PREDICTOR_BYTES = 256 * 1024


def canonical_json(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


def _valid_text(value: str) -> str:
    if not value.strip() or "\0" in value:
        raise ValueError("Expected non-empty text.")
    value.encode("utf-8")
    return value


def _bounded_object(value: dict, size: int) -> dict:
    data = canonical_json(value)
    if len(data) > size:
        raise ValueError("JSON object exceeds the size limit.")
    # PostgreSQL jsonb cannot represent U+0000, including in object keys.
    def check_strings(item):
        if isinstance(item, str) and "\0" in item:
            raise ValueError("JSON text contains a null character.")
        if isinstance(item, list):
            for child in item:
                check_strings(child)
        if isinstance(item, dict):
            for key, child in item.items():
                check_strings(key)
                check_strings(child)

    check_strings(value)
    return value


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


RequestId = Annotated[str, Field(min_length=1, max_length=128), AfterValidator(_valid_text)]
ShortText = Annotated[str, Field(min_length=1, max_length=256), AfterValidator(_valid_text)]


class GetWorld(Arguments):
    mode: Mode
    world_type: WorldType | None = None
    agent_version_id: UUID | None = None
    assignment_id: UUID | None = None
    request_id: RequestId


class AssignmentKey(Arguments):
    assignment_id: UUID


class PythonPredictor(Arguments):
    kind: Literal["python"]
    source: Annotated[str, Field(min_length=1, max_length=MAX_PREDICTOR_BYTES)]

    @field_validator("source")
    @classmethod
    def validate_source(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_PREDICTOR_BYTES:
            raise ValueError("Python source exceeds the UTF-8 byte limit.")
        return value


class ExpressionPredictor(Arguments):
    kind: Literal["expression"]
    expression: dict[str, JsonValue]

    @field_validator("expression")
    @classmethod
    def validate_size(cls, value: dict) -> dict:
        return _bounded_object(value, MAX_PREDICTOR_BYTES)


Predictor = Annotated[ExpressionPredictor | PythonPredictor, Field(discriminator="kind")]


class SubmitDiscovery(AssignmentKey):
    agent_version_id: UUID
    decision: Decision
    confidence_alpha: Annotated[float, Field(strict=True, ge=0, le=1)]
    predictor: Predictor | None = None
    evidence: dict[str, JsonValue]
    request_id: RequestId

    @field_validator("evidence")
    @classmethod
    def validate_evidence(cls, value: dict) -> dict:
        return _bounded_object(value, 16 * 1024)

    @model_validator(mode="after")
    def validate_decision(self) -> Self:
        if self.decision == "found" and self.predictor is None:
            raise ValueError("A found decision requires a predictor.")
        return self


class GetEvaluation(Arguments):
    model_config = ConfigDict(json_schema_extra={"oneOf": [
        {"properties": {"evaluation_id": {"type": "string"}, "batch_id": {"type": "null"}},
         "required": ["evaluation_id"]},
        {"properties": {"batch_id": {"type": "string"}, "evaluation_id": {"type": "null"}},
         "required": ["batch_id"]},
    ]})
    evaluation_id: UUID | None = None
    batch_id: UUID | None = None

    @model_validator(mode="after")
    def one_target(self) -> Self:
        if (self.evaluation_id is None) == (self.batch_id is None):
            raise ValueError("Specify exactly one evaluation or batch.")
        return self


class RecordEvolution(Arguments):
    parent_version_id: UUID | None = None
    base_model: ShortText | None = None
    runtime: ShortText | None = None
    change_summary: Annotated[str, Field(min_length=1, max_length=4000), AfterValidator(_valid_text)]
    config_hash: ShortText | None = None
    request_id: RequestId


class HistoryQuery(Arguments):
    cursor: UUID | None = None
    limit: Annotated[int, Field(strict=True, ge=1, le=100)] = 20
    mode: Mode | None = None
    agent_version_id: UUID | None = None


TOOL_MODELS = {
    "get_world": GetWorld,
    "get_world_schema": AssignmentKey,
    "submit_discovery": SubmitDiscovery,
    "get_evaluation": GetEvaluation,
    "get_feedback": AssignmentKey,
    "record_evolution": RecordEvolution,
    "get_research_history": HistoryQuery,
}
