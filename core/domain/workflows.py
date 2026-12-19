"""Strict V1 workflow documents; these structures do not imply executable compilation."""

from typing import Annotated, Literal, Self

from pydantic import (
    ConfigDict,
    Field,
    JsonValue,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.operations import Digest
from zeekagent.domain.resources import NonemptyString, _nonnullable_schema
from zeekagent.domain.task_constraints import WriteScope

Permission = Literal["workspace_readonly", "workspace_full", "full"]
JsonObject = dict[str, JsonValue]


class ReferenceBinding(StrictModel):
    model_config = ConfigDict(serialize_by_alias=True)
    from_: Annotated[str, Field(alias="from", pattern=r"^/(input|state|nodes|output)(/.*)?$")]


class LiteralBinding(StrictModel):
    value: JsonValue


Binding = ReferenceBinding | LiteralBinding


class StopPolicy(StrictModel):
    mode: Literal["pause", "terminate"]


class SkipPolicy(StrictModel):
    mode: Literal["skip"]
    replacement_output: JsonValue


ErrorPolicy = Annotated[StopPolicy | SkipPolicy, Field(discriminator="mode")]


class NodeFields(StrictModel):
    join: Literal["all", "any"] | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    input_schema: JsonObject
    bindings: dict[str, Binding]
    permission: Permission | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    timeout_seconds: PositiveInt | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    on_error: ErrorPolicy | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    state_writes: JsonObject = Field(default_factory=dict)

    @model_serializer(mode="wrap")
    def preserve_optional_omission(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        # Keep required nullable model_ref while omitting absent node options.
        value = handler(self)
        for name in ("permission", "timeout_seconds", "on_error", "output_schema", "join"):
            if value.get(name) is None:
                value.pop(name, None)
        return value

    @model_validator(mode="before")
    @classmethod
    def optional_fields_are_not_null(cls, value: object) -> object:
        if isinstance(value, dict) and any(
            name in value and value[name] is None
            for name in (
                "permission",
                "timeout_seconds",
                "on_error",
                "output_schema",
                "join",
                "write_scope",
            )
        ):
            raise ValueError("Optional node configuration cannot be explicitly null.")
        return value


class AgentNode(NodeFields):
    type: Literal["agent"]
    output_schema: JsonObject
    agent_ref: NonemptyString
    model_ref: str | None
    tools: list[str]
    prompt: str = ""
    write_scope: WriteScope | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )


class BranchRule(StrictModel):
    when: JsonObject
    to: NonemptyString


class BranchNode(NodeFields):
    type: Literal["branch"]
    output_schema: JsonObject | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    rules: Annotated[list[BranchRule], Field(min_length=1)]
    default_to: NonemptyString


class ApprovalNode(NodeFields):
    type: Literal["approval"]
    output_schema: JsonObject
    prompt: NonemptyString
    decision_field: NonemptyString
    on_reject: Literal["terminate", "pause"] = "terminate"


class McpToolNode(NodeFields):
    type: Literal["mcp_tool"]
    output_schema: JsonObject
    server_ref: NonemptyString
    tool_name: NonemptyString


class SubgraphNode(NodeFields):
    type: Literal["subgraph"]
    output_schema: JsonObject
    workflow_ref: NonemptyString
    workflow_digest: Digest


WorkflowNode = Annotated[
    AgentNode | BranchNode | ApprovalNode | McpToolNode | SubgraphNode, Field(discriminator="type")
]


class Edge(StrictModel):
    model_config = ConfigDict(serialize_by_alias=True)
    from_: NonemptyString = Field(alias="from")
    to: NonemptyString


class Loop(StrictModel):
    id: NonemptyString
    counter: NonemptyString
    entry: NonemptyString
    back_edge: Edge
    initial: Literal[0] = 0
    max_iterations: PositiveInt
    on_exhausted: Literal["pause"] = "pause"

    @field_validator("initial", mode="before")
    @classmethod
    def initial_is_not_boolean(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("A loop counter cannot be a boolean.")
        return value


class Reducer(StrictModel):
    kind: Literal["replace", "merge_disjoint", "unique_by_id"]
    id_field: str = "id"


class WorkflowDocument(StrictModel):
    model_config = ConfigDict(serialize_by_alias=True)
    schema_version: Literal["zeek.workflow/1"]
    id: NonemptyString
    version: NonemptyString
    definitions: dict[str, JsonObject] = Field(default_factory=dict, alias="$defs")
    input_schema: JsonObject
    output_schema: JsonObject
    state_schema: JsonObject
    initial_state: JsonObject = Field(default_factory=dict)
    reducers: dict[str, Reducer] = Field(default_factory=dict)
    nodes: Annotated[dict[NonemptyString, WorkflowNode], Field(min_length=1)]
    edges: list[Edge]
    loops: list[Loop] = Field(default_factory=list)
    entry: NonemptyString
    output_bindings: dict[str, Binding]
    display: JsonObject = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def reject_v2_code_nodes(cls, value: object) -> object:
        nodes = value.get("nodes") if isinstance(value, dict) else None
        if isinstance(nodes, dict):
            for identifier, node in nodes.items():
                if isinstance(node, dict) and node.get("type") == "code":
                    raise ServiceError(
                        ErrorCode.NODE_TYPE_NOT_SUPPORTED,
                        "Workflow code nodes are not supported in V1.",
                        422,
                        details={
                            "node_id": str(identifier),
                            "node_type": "code",
                            "current_phase": "V1",
                            "supported_phase": "V2",
                        },
                    )
        return value


class WorkflowConversion(StrictModel):
    source: Literal["conversation", "yaml", "graph"]
    target: Literal["yaml", "graph"]
    session_id: NonemptyString | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    through_message_id: NonemptyString | None = Field(
        default=None, json_schema_extra=_nonnullable_schema
    )
    yaml: NonemptyString | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    document: WorkflowDocument | None = Field(default=None, json_schema_extra=_nonnullable_schema)

    @model_validator(mode="after")
    def selected_source_is_present(self) -> Self:
        name = {"conversation": "session_id", "yaml": "yaml", "graph": "document"}[self.source]
        if getattr(self, name) is None:
            raise ValueError("The selected workflow conversion source is required.")
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Conversion fields cannot be explicitly null.")
        return self


class WorkflowConversionResult(StrictModel):
    document: WorkflowDocument | None
    yaml: str | None
    diagnostics: list[Diagnostic]
    inferred_dependencies: list[str]
    requires_confirmation: Literal[True]
