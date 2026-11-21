"""Public workspace, conversation, and immutable message contracts."""

from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal, Self

from pydantic import Field, GetJsonSchemaHandler, JsonValue, StrictBool, model_validator
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

from zeekagent.domain.models import Diagnostic, PositiveInt, ReasoningEffort, StrictModel
from zeekagent.domain.serialization import new_id
from zeekagent.domain.workspace_profile import WorkspaceAliases, WorkspaceDescription
from zeekagent.modules.contracts.api.permissions import PermissionLevel

NonemptyString = Annotated[str, Field(min_length=1)]
ExecutionMode = Literal["trusted_local", "isolated"]
MessageRole = Literal["user", "assistant", "tool", "system", "coordinator"]


def _nonnullable_schema(value: JsonSchemaValue) -> None:
    if value.get("default") is None:
        value.pop("default", None)
    alternatives = [item for item in value.get("anyOf", []) if item != {"type": "null"}]
    if len(alternatives) == 1:
        value.pop("anyOf", None)
        value.update(alternatives[0])


class Resource(StrictModel):
    id: NonemptyString
    version: PositiveInt = 1
    created_at: datetime
    updated_at: datetime


class PatchModel(StrictModel):
    nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def provided_fields_are_valid(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one field is required.")
        for name in self.model_fields_set - self.nullable_fields:
            if getattr(self, name) is None:
                raise ValueError(f"The {name} field cannot be null.")
        return self

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        schema = super().__get_pydantic_json_schema__(core_schema, handler)
        schema["minProperties"] = 1
        for name, value in schema.get("properties", {}).items():
            if name in cls.nullable_fields:
                continue
            _nonnullable_schema(value)
        return schema


class WorkspaceCreate(StrictModel):
    root_path: NonemptyString
    description: WorkspaceDescription = Field(default="", exclude_if=lambda v: not v)
    aliases: WorkspaceAliases = Field(default_factory=list, exclude_if=lambda v: not v)
    name: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )

    @model_validator(mode="before")
    @classmethod
    def name_is_not_null(cls, value: Any) -> Any:
        if isinstance(value, dict) and "name" in value and value["name"] is None:
            raise ValueError("The name field cannot be null.")
        return value


class WorkspacePatch(PatchModel):
    name: NonemptyString | None = None
    archived: StrictBool | None = None
    description: WorkspaceDescription | None = None
    aliases: WorkspaceAliases | None = None


class Workspace(Resource):
    description: WorkspaceDescription = Field(default="", exclude_if=lambda v: not v)
    aliases: WorkspaceAliases = Field(default_factory=list, exclude_if=lambda v: not v)
    modified_at: datetime | None = Field(default=None, exclude_if=lambda v: v is None)
    archived: bool = False
    deleted_at: datetime | None = None
    root_path: str
    name: str
    vcs_kind: Literal["git", "none"]
    configuration_version: PositiveInt = 1
    execution_backends: list[ExecutionMode] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class SessionCreate(StrictModel):
    workspace_id: NonemptyString | None
    execution_mode: ExecutionMode
    title: str = "New session"
    model_ref: str | None = None
    reasoning_effort: ReasoningEffort | None = None
    permission_level: PermissionLevel = "workspace_full"


class SessionPatch(PatchModel):
    nullable_fields: ClassVar[frozenset[str]] = frozenset({"model_ref", "reasoning_effort"})
    workspace_id: NonemptyString | None = Field(
        default=None,
        description="Attach a workspace to an idle projectless session. Existing workspace "
        "bindings and frozen run configurations cannot be changed; null is not allowed.",
    )
    title: str | None = None
    model_ref: str | None = None
    reasoning_effort: ReasoningEffort | None = None
    archived: StrictBool | None = None
    permission_level: PermissionLevel | None = None


class Session(Resource):
    deleted_at: datetime | None = None
    purged_at: datetime | None = None
    deletion_job_id: NonemptyString | None = None
    workspace_id: NonemptyString | None
    title: str
    model_ref: str | None = None
    reasoning_effort: ReasoningEffort | None = None
    permission_level: PermissionLevel = "workspace_full"
    execution_mode: ExecutionMode
    parent_session_id: NonemptyString | None = None
    working_copy_id: NonemptyString | None = None
    active_run_id: NonemptyString | None = None
    archived: bool = False
    context_epoch: Annotated[int, Field(ge=0)] = 0


class InputTextBlock(StrictModel):
    type: Literal["text"]
    text: NonemptyString


class InputImageBlock(StrictModel):
    type: Literal["image"]
    artifact_id: NonemptyString
    detail: Literal["auto", "low", "high"] = "auto"


InputBlock = Annotated[InputTextBlock | InputImageBlock, Field(discriminator="type")]


class UserInput(StrictModel):
    content_blocks: Annotated[list[InputBlock], Field(min_length=1)]
    attachments: list[NonemptyString] = Field(
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )
    mentioned_agents: list[NonemptyString] = Field(
        default_factory=list,
        json_schema_extra={"uniqueItems": True},
        description="Forced specialist references for turns and steering inputs. "
        "Answers cannot request new specialists.",
    )
    selected_skill_ids: list[NonemptyString] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        json_schema_extra={"uniqueItems": True},
        description="Explicit skill resource IDs to load before the main Agent "
        "processes this input.",
    )

    @model_validator(mode="after")
    def unique_references(self) -> Self:
        for values in (self.attachments, self.mentioned_agents, self.selected_skill_ids):
            if len(values) != len(set(values)):
                raise ValueError("Input resource references must be unique.")
        return self


class ContentBlock(StrictModel):
    type: Literal["text", "image", "reasoning", "tool_call", "tool_result", "artifact"]
    block_id: NonemptyString = Field(default_factory=lambda: new_id("block"))
    text: str | None = None
    artifact_id: NonemptyString | None = None
    tool_call_id: NonemptyString | None = None
    tool_name: str | None = None
    data: JsonValue = None


class Message(Resource):
    session_id: NonemptyString
    turn_id: NonemptyString | None = None
    invocation_id: NonemptyString | None = None
    attempt_id: NonemptyString | None = None
    role: MessageRole
    agent_name: str | None = None
    content_blocks: list[ContentBlock]
    status: Literal["streaming", "completed", "failed", "superseded"]
    source_ids: list[NonemptyString] = Field(default_factory=list)
    content_digest: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class Turn(Resource):
    session_id: NonemptyString
    ordinal: PositiveInt
    status: Literal["queued", "active", "completed", "failed", "cancelled"]
    input: UserInput
    effective_run_id: NonemptyString | None = None


class MessageHit(StrictModel):
    message: Message
    snippet: str
    score: float | None = None


class Page[T](StrictModel):
    items: list[T]
    next_cursor: str | None
    snapshot_cursor: str


class WorkspacePage(Page[Workspace]):
    """A stable page of workspace resources."""


class SessionPage(Page[Session]):
    """A stable page of sessions."""


class MessagePage(Page[Message]):
    """A stable page of canonical message versions."""


class TurnPage(Page[Turn]):
    """A stable page of user turns."""


class MessageHitPage(Page[MessageHit]):
    """Keyword search results from a frozen list view."""
