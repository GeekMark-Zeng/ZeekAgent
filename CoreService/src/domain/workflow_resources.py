"""Workflow catalog and immutable executable version contracts."""

from typing import Annotated, ClassVar, Literal

from pydantic import Field, JsonValue, StrictBool

from zeekagent.domain.agents import AgentBinding
from zeekagent.domain.configuration import ResourceSource, WriteScope
from zeekagent.domain.mcp import McpToolBinding
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.operations import Digest
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.resources import (
    NonemptyString,
    Page,
    PatchModel,
    Resource,
    _nonnullable_schema,
)
from zeekagent.domain.skills import FrozenSkill
from zeekagent.domain.workflows import WorkflowDocument


class JsonWorkflowSource(StrictModel):
    format: Literal["json"]
    document: WorkflowDocument


class YamlWorkflowSource(StrictModel):
    format: Literal["yaml"]
    yaml: NonemptyString


WorkflowSource = Annotated[JsonWorkflowSource | YamlWorkflowSource, Field(discriminator="format")]


class Workflow(Resource):
    name: str
    description: str
    source: ResourceSource
    enabled: StrictBool
    current_version_id: str | None
    node_types: list[Literal["agent", "branch", "approval", "mcp_tool", "subgraph"]]
    template_document: WorkflowDocument | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )


class WorkflowCreate(StrictModel):
    name: NonemptyString
    description: str = ""
    write_scope: WriteScope
    document: WorkflowDocument
    enabled: StrictBool = False


class WorkflowPatch(PatchModel):
    nullable_fields: ClassVar[frozenset[str]] = frozenset()
    name: NonemptyString | None = None
    description: str | None = None
    enabled: StrictBool | None = None


class WorkflowVersion(Resource):
    workflow_id: str
    document: WorkflowDocument
    document_digest: Digest
    compiled_graph_digest: Digest
    resource_digests: dict[str, Digest]
    compiler_version: str


class WorkflowVersionCreate(StrictModel):
    source: WorkflowSource


class WorkflowValidation(StrictModel):
    source: WorkflowSource
    workspace_id: NonemptyString | None = None


class WorkflowValidationResult(StrictModel):
    valid: bool
    diagnostics: list[Diagnostic]
    compiled_graph_digest: Digest | None = None


class WorkflowPage(Page[Workflow]):
    pass


class WorkflowVersionPage(Page[WorkflowVersion]):
    pass


class WorkflowDelegateBinding(StrictModel):
    agent: AgentBinding
    model: ModelBinding | None = None
    fallbacks: list[ModelBinding] = Field(default_factory=list)


class WorkflowDependencies(StrictModel):
    """Internal snapshots retain references and public configuration, never resolved secrets."""

    agents: dict[str, AgentBinding] = Field(default_factory=dict)
    skills: dict[str, list[FrozenSkill]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    models: dict[str, ModelBinding] = Field(default_factory=dict)
    fallbacks: dict[str, list[ModelBinding]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    mcp: dict[str, McpToolBinding] = Field(default_factory=dict)
    agent_mcp: dict[str, list[McpToolBinding]] = Field(default_factory=dict)
    delegates: dict[str, list[WorkflowDelegateBinding]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    subgraphs: dict[str, WorkflowVersion] = Field(default_factory=dict)
    digests: dict[str, Digest] = Field(default_factory=dict)


class WorkflowRunCreate(StrictModel):
    version_id: NonemptyString
    session_id: NonemptyString
    input: dict[str, JsonValue]
    debug: StrictBool = False
    busy_action: Literal["reject", "queue"] = "queue"


class WorkflowRunBinding(StrictModel):
    workflow_id: NonemptyString
    version_id: NonemptyString
    compiled_graph_digest: Digest
    input: dict[str, JsonValue]
    debug: StrictBool = False


class WorkflowToolBinding(StrictModel):
    workflow_id: NonemptyString
    version_id: NonemptyString
    name: NonemptyString
    display_name: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    description: str = Field(default="", exclude_if=lambda value: not value)
    compiled_graph_digest: Digest
    input_schema: dict[str, JsonValue]


class WorkflowCallInput(StrictModel):
    workflow_id: NonemptyString
    input: dict[str, JsonValue]
