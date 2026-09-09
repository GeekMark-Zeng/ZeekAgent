"""Portable workspace packages contain data and declarations, never live execution authority."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, model_validator

from zeekagent.domain.agents import AgentDefinition
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.exports import ExportDocument
from zeekagent.domain.installations import SourceReference
from zeekagent.domain.memories import Memory
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.resources import Turn, Workspace
from zeekagent.domain.runs import Run
from zeekagent.domain.skills import SkillDefinition
from zeekagent.domain.workflows import WorkflowDocument

TransferSelection = Literal[
    "configuration", "sessions", "memories", "workflows", "skills", "agents"
]


class WorkspaceExport(StrictModel):
    selection: Annotated[
        list[TransferSelection], Field(min_length=1, json_schema_extra={"uniqueItems": True})
    ]

    @model_validator(mode="after")
    def unique_selection(self) -> Self:
        if len(self.selection) != len(set(self.selection)):
            raise ValueError("Transfer selections must be unique.")
        return self


class WorkspaceImport(WorkspaceExport):
    source_ref: SourceReference
    conflict_policy: Literal["reject", "rename"] = "reject"


class PortableFile(StrictModel):
    path: str
    digest: str
    byte_length: Annotated[int, Field(ge=0)]
    executable: bool = False


class PortableSkill(StrictModel):
    source_id: str
    qualified_name: str
    definition: SkillDefinition
    enabled: bool
    files: list[PortableFile]


class PortableAgent(StrictModel):
    source_id: str
    qualified_name: str
    definition: AgentDefinition
    enabled: bool


class PortableWorkflow(StrictModel):
    source_id: str
    qualified_name: str
    document: WorkflowDocument


class PortableMessageLink(StrictModel):
    message_id: str
    context_epoch: int
    pinned: bool


class PortableConversation(ExportDocument):
    turns: list[Turn] = Field(default_factory=list)
    runs: list[Run] = Field(default_factory=list)
    links: list[PortableMessageLink] = Field(default_factory=list)


class WorkspaceBundle(StrictModel):
    format: Literal["zeek.workspace/1"] = "zeek.workspace/1"
    captured_at: datetime
    workspace: Workspace
    selection: list[TransferSelection]
    configuration: dict[str, JsonValue] | None = None
    sessions: list[PortableConversation] = Field(default_factory=list)
    memories: list[Memory] = Field(default_factory=list)
    agents: list[PortableAgent] = Field(default_factory=list)
    skills: list[PortableSkill] = Field(default_factory=list)
    workflows: list[PortableWorkflow] = Field(default_factory=list)
    artifacts: list[Artifact] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class WorkspaceExportPayload(StrictModel):
    workspace_id: str
    manifest_artifact_id: str
    artifact_id: str
    files: list[PortableFile]


class WorkspaceImportPayload(StrictModel):
    transfer_id: str
    workspace_id: str
    root: str
    device: int
    inode: int
    archive_id: str
    archive_digest: str
    archive_bytes: int
    selection: list[TransferSelection]
    names: dict[str, str]
    configuration_base_digest: str | None = None
    configuration: dict[str, JsonValue] | None = None
