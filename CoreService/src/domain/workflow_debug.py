"""Public workflow debugger contracts and durable breakpoint preferences."""

from typing import Literal, Self

from pydantic import Field, JsonValue, model_validator

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString, _nonnullable_schema
from zeekagent.domain.runs import CheckpointRef, NonnegativeInt
from zeekagent.domain.workflows import JsonObject


class Breakpoint(StrictModel):
    graph_path: list[NonemptyString]
    node_id: NonemptyString
    when: Literal["before", "after"]


class BreakpointSet(StrictModel):
    version: PositiveInt = 1
    breakpoints: list[Breakpoint] = Field(default_factory=list)


class BreakpointsUpdate(StrictModel):
    breakpoints: list[Breakpoint]


class DebugState(StrictModel):
    checkpoint_ref: CheckpointRef
    superstep: NonnegativeInt
    next_nodes: list[str]
    values: JsonObject
    editable_fields: list[str]
    debug_capabilities: list[Literal["state", "step", "node_breakpoints", "update"]]


class DebugStep(StrictModel):
    expected_version: PositiveInt
    expected_generation: PositiveInt
    checkpoint_ref: CheckpointRef


class DebugUpdate(DebugStep):
    mode: Literal["update", "skip"]
    values: JsonObject | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    node_id: NonemptyString | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    replacement_output: JsonValue = None

    @model_validator(mode="after")
    def required_payload(self) -> Self:
        if any(
            getattr(self, field) is None for field in self.model_fields_set & {"values", "node_id"}
        ):
            raise ValueError("Optional update fields cannot be explicitly null.")
        if self.mode == "update" and self.values is None:
            raise ValueError("State updates require values.")
        if self.mode == "skip" and (
            self.node_id is None or "replacement_output" not in self.model_fields_set
        ):
            raise ValueError("Skipping requires a node and a replacement output.")
        return self
