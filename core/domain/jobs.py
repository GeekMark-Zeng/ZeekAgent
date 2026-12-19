"""Durable background jobs and the result types implemented by their handlers."""

from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, PrivateAttr, model_validator

from zeekagent.domain.exports import ExportFormat
from zeekagent.domain.hyper_context import HyperContextSource, HyperMemoryRetrieval
from zeekagent.domain.hyper_inquiries import (
    HyperReportReference,
    HyperReviewAdvice,
    ProposedAcceptanceOwner,
    ProposedDependencyChange,
)
from zeekagent.domain.hyper_planning import HyperModelFallback, HyperPlan, HyperPlanningWindow
from zeekagent.domain.hyper_synthesis import HyperSynthesis
from zeekagent.domain.hyper_workspace_registration import (
    DirectoryInspection,
    WorkspaceRegistrationJobResult,
)
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.providers import DiscoveredModel
from zeekagent.domain.resources import NonemptyString, Resource
from zeekagent.domain.runs import NonnegativeInt, Usage
from zeekagent.domain.workflows import WorkflowConversionResult

JobKind = Literal[
    "approval_continuation",
    "hyper_coordination",
    "hyper_conversation",
    "hyper_review",
    "hyper_experience",
    "session_delete",
    "session_title",
    "provider_test",
    "model_discovery",
    "export",
    "share",
    "working_copy",
    "changeset",
    "fork",
    "memory_extraction",
    "mcp_connection",
    "workflow_conversion",
    "installation",
    "git",
    "workspace_export",
    "workspace_import",
    "workspace_registration",
    "index_rebuild",
]
JobStatus = Literal[
    "queued",
    "running",
    "cancelling",
    "waiting_approval",
    "succeeded",
    "failed",
    "cancelled",
    "recovery_required",
]


class SessionDeleteJobResult(StrictModel):
    kind: Literal["session_delete"] = "session_delete"
    session_id: NonemptyString
    deleted_messages: NonnegativeInt = 0
    retained_shared_messages: NonnegativeInt = 0
    deleted_artifacts: NonnegativeInt = 0
    deleted_snapshots: NonnegativeInt = 0
    deleted_blobs: NonnegativeInt = 0
    deleted_working_copies: NonnegativeInt = 0


class ApprovalContinuationJobResult(StrictModel):
    kind: Literal["approval_continuation"] = "approval_continuation"
    run_id: NonemptyString
    generation: PositiveInt
    checkpoint_id: NonemptyString
    approval_id: NonemptyString
    approval_version: PositiveInt


class HyperConversationJobResult(StrictModel):
    kind: Literal["hyper_conversation"] = "hyper_conversation"
    turn_id: NonemptyString
    model_ref: str | None = None
    reason: str | None = None
    fallback: HyperModelFallback | None = None
    usage: Usage = Field(default_factory=Usage)
    _answer: tuple[Literal["reply", "clarify"], str] | None = PrivateAttr(default=None)
    _reply_routes: dict[str, str] = PrivateAttr(default_factory=dict)


class HyperCoordinationJobResult(StrictModel):
    fallback: HyperModelFallback | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    history_window: HyperPlanningWindow | None = Field(default=None, exclude_if=lambda v: v is None)
    memory_retrieval: HyperMemoryRetrieval | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    _memory_sources: tuple[HyperContextSource, ...] = PrivateAttr(default=())
    _memory_routes: dict[str, str] = PrivateAttr(default_factory=dict)
    _file_versions: tuple[tuple[str, int], ...] | None = PrivateAttr(default=None)
    _directory_hints: dict[str, list[HyperWorkspaceSummary]] = PrivateAttr(default_factory=dict)
    _project_directories: dict[str, DirectoryInspection] = PrivateAttr(default_factory=dict)
    kind: Literal["hyper_coordination"] = "hyper_coordination"
    objective_id: NonemptyString
    input_revision: PositiveInt
    model_ref: NonemptyString | None = None
    plan: HyperPlan | None = None
    reason: str | None = None
    source_refs: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)


class HyperReviewJobResult(StrictModel):
    fallback: HyperModelFallback | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    memory_retrieval: HyperMemoryRetrieval | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    kind: Literal["hyper_review"] = "hyper_review"
    objective_id: NonemptyString
    review_id: NonemptyString
    model_ref: str | None = None
    reason: str | None = None
    usage: Usage = Field(default_factory=Usage)
    # Only the inquiry owns the derived text and source manifest after publication.
    _memory_sources: tuple[HyperContextSource, ...] = PrivateAttr(default=())
    _analysis: HyperReviewAdvice | None = PrivateAttr(default=None)
    _synthesis: HyperSynthesis | None = PrivateAttr(default=None)
    _references: list[HyperReportReference] = PrivateAttr(default_factory=list)
    _source_signature: str | None = PrivateAttr(default=None)
    _assignments: list[ProposedAcceptanceOwner] = PrivateAttr(default_factory=list)
    _assignment_fence: str | None = PrivateAttr(default=None)
    _assignment_source: str | None = PrivateAttr(default=None)
    _dependency_changes: list[ProposedDependencyChange] = PrivateAttr(default_factory=list)
    _dependency_fence: str | None = PrivateAttr(default=None)
    _dependency_rules: dict[str, int] = PrivateAttr(default_factory=dict)
    _dependency_members: dict[str, str] = PrivateAttr(default_factory=dict)
    _dependency_revision: int | None = PrivateAttr(default=None)
    _checked_routes: dict[str, str] = PrivateAttr(default_factory=dict)


class HyperExperienceJobResult(StrictModel):
    kind: Literal["hyper_experience"] = "hyper_experience"
    report_id: NonemptyString
    proposed: NonnegativeInt = 0
    reason: str | None = None
    usage: Usage = Field(default_factory=Usage)


class SessionTitleJobResult(StrictModel):
    kind: Literal["session_title"] = "session_title"
    session_id: NonemptyString
    title: str
    applied: bool = False
    usage: Usage = Field(default_factory=Usage)


class ProviderTestJobResult(StrictModel):
    kind: Literal["provider_test"] = "provider_test"
    provider_id: NonemptyString
    test_kind: Literal["chat", "embedding"]
    valid: bool
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)


class MemoryExtractionJobResult(StrictModel):
    kind: Literal["memory_extraction"] = "memory_extraction"
    memory_ids: list[str]
    source_digest: str
    usage: Usage = Field(default_factory=Usage)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class IndexRebuildJobResult(StrictModel):
    kind: Literal["index_rebuild"] = "index_rebuild"
    index_name: Literal["memory_keyword", "memory_semantic"]
    items_indexed: NonnegativeInt
    items_skipped: NonnegativeInt = 0
    scope: Literal["user", "workspace"] = "user"
    workspace_id: str | None = None
    usage: Usage = Field(default_factory=Usage)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class McpConnectionJobResult(StrictModel):
    kind: Literal["mcp_connection"] = "mcp_connection"
    connection_id: NonemptyString
    status: Literal["ready", "disconnected"]


class WorkflowConversionJobResult(StrictModel):
    kind: Literal["workflow_conversion"] = "workflow_conversion"
    draft: WorkflowConversionResult
    usage: Usage = Field(default_factory=Usage)


class InstallationJobResult(StrictModel):
    kind: Literal["installation"] = "installation"
    resource_kind: Literal["skill", "plugin"]
    installed_resource_id: NonemptyString
    environment_id: NonemptyString | None = None


class GitJobResult(StrictModel):
    kind: Literal["git"] = "git"
    operation_id: NonemptyString
    head: NonemptyString
    branch: NonemptyString
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class WorkspaceExportJobResult(StrictModel):
    kind: Literal["workspace_export"] = "workspace_export"
    artifact_id: NonemptyString


class WorkspaceImportJobResult(StrictModel):
    kind: Literal["workspace_import"] = "workspace_import"
    workspace_id: NonemptyString
    imported_counts: dict[str, NonnegativeInt]
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class ModelDiscoveryJobResult(StrictModel):
    kind: Literal["model_discovery"] = "model_discovery"
    provider_id: NonemptyString
    models: list[DiscoveredModel] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class ExportJobResult(StrictModel):
    kind: Literal["export"] = "export"
    artifact_id: NonemptyString
    format: ExportFormat


class ShareJobResult(StrictModel):
    kind: Literal["share"] = "share"
    gist_id: NonemptyString
    gist_url: NonemptyString
    visibility: Literal["public", "secret"]

    @model_validator(mode="after")
    def receipt_is_a_gist_url(self) -> Self:
        parsed = urlsplit(self.gist_url)
        if (
            parsed.scheme != "https"
            or parsed.netloc != "gist.github.com"
            or parsed.query
            or parsed.fragment
            or parsed.path.rstrip("/").rsplit("/", 1)[-1] != self.gist_id
        ):
            raise ValueError("A Gist receipt requires its matching HTTPS Gist URL.")
        return self


class WorkingCopyJobResult(StrictModel):
    kind: Literal["working_copy"] = "working_copy"
    working_copy_id: NonemptyString
    snapshot_id: NonemptyString
    root_path: NonemptyString


class ForkJobResult(StrictModel):
    kind: Literal["fork"] = "fork"
    session_id: NonemptyString
    working_copy_id: NonemptyString | None
    projection_boundary: NonemptyString | None
    root_path: NonemptyString | None = None


class ChangeSetJobResult(StrictModel):
    kind: Literal["changeset"] = "changeset"
    changeset_id: NonemptyString


JobResult = Annotated[
    SessionTitleJobResult
    | ApprovalContinuationJobResult
    | HyperCoordinationJobResult
    | HyperConversationJobResult
    | HyperReviewJobResult
    | HyperExperienceJobResult
    | SessionDeleteJobResult
    | ProviderTestJobResult
    | ModelDiscoveryJobResult
    | ExportJobResult
    | ShareJobResult
    | WorkingCopyJobResult
    | ChangeSetJobResult
    | ForkJobResult
    | MemoryExtractionJobResult
    | IndexRebuildJobResult
    | McpConnectionJobResult
    | WorkflowConversionJobResult
    | InstallationJobResult
    | GitJobResult
    | WorkspaceExportJobResult
    | WorkspaceImportJobResult
    | WorkspaceRegistrationJobResult,
    Field(discriminator="kind"),
]


class Job(Resource):
    kind: JobKind
    status: JobStatus = "queued"
    run_id: str | None = None
    attempts: NonnegativeInt = 0
    result: JobResult | None = None
    artifact_ids: list[str] = Field(default_factory=list)
    approval_ids: list[str] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)

    @model_validator(mode="after")
    def result_matches_job(self) -> Self:
        if self.status == "succeeded" and self.result is None:
            raise ValueError("A successful job requires a validated result.")
        if self.result is not None and self.kind != self.result.kind:
            raise ValueError("The result kind must match its job.")
        return self


class JobAccepted(StrictModel):
    job_id: NonemptyString
    status: Literal["queued", "running", "waiting_approval"]
    operation_id: str | None = None
    links: dict[str, str]


class JobResume(StrictModel):
    expected_version: PositiveInt
