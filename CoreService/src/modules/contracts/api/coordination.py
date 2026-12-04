"""Host-issued coordination facts, independent of project sessions and tool execution."""

from dataclasses import dataclass
from typing import ClassVar, Literal

from zeekagent.domain.serialization import content_digest

CoordinationPurpose = Literal["coordinate", "compress", "memory_extraction", "index"]
SourceKind = Literal["user_input", "objective_state", "workspace_report", "history", "memory"]


@dataclass(frozen=True, slots=True)
class CoordinationJobIdentity:
    objective_id: str
    job_id: str
    input_revision: int
    context_epoch: int
    coordinator_id: ClassVar[Literal["hyperagent"]] = "hyperagent"
    actor_kind: ClassVar[Literal["coordinator"]] = "coordinator"

    def __post_init__(self) -> None:
        if (
            not self.objective_id
            or not self.job_id
            or min(self.input_revision, self.context_epoch) < 1
        ):
            raise ValueError("A coordination job needs a goal and positive source revisions.")


@dataclass(frozen=True, slots=True)
class UserInputReference:
    objective_id: str
    input_id: str
    revision: int
    content_digest: str


@dataclass(frozen=True, slots=True)
class ReceiverPassage:
    """Exact text of one original user passage attributed to this recipient."""

    input_id: str
    revision: int
    start: int
    end: int
    text: str
    acceptance_owner: bool
    joint: bool
    local_text: str | None = None
    separate_participants: int = 0


@dataclass(frozen=True, slots=True)
class CoordinationInput:
    objective_id: str
    input_id: str
    revision: int
    text: str
    plan_revision: int | None = None
    issuer: ClassVar[Literal["user"]] = "user"

    def __post_init__(self) -> None:
        if not self.objective_id or not self.input_id or self.revision < 1 or not self.text.strip():
            raise ValueError(
                "A user input needs a goal, a versioned identity and its original text."
            )

    @property
    def plan(self) -> int:
        return self.plan_revision if self.plan_revision is not None else self.revision

    @property
    def reference(self) -> UserInputReference:
        return UserInputReference(
            self.objective_id, self.input_id, self.revision, content_digest(self.text)
        )


@dataclass(frozen=True, slots=True)
class DelegationBinding:
    objective_id: str
    work_item_id: str
    workspace_id: str
    mandate_id: str
    mandate_revision: int
    control_epoch: int
    database_epoch: str

    def __post_init__(self) -> None:
        if not all(
            (
                self.objective_id,
                self.work_item_id,
                self.workspace_id,
                self.mandate_id,
                self.database_epoch,
            )
        ):
            raise ValueError("A delegated instruction needs a complete host binding.")
        if min(self.mandate_revision, self.control_epoch) < 1:
            raise ValueError("A delegated instruction needs current authority revisions.")


@dataclass(frozen=True, slots=True)
class DelegatedInstruction:
    source: UserInputReference
    binding: DelegationBinding
    text: str
    logical_key: str
    payload_digest: str
    issuer: ClassVar[Literal["coordinator"]] = "coordinator"


@dataclass(frozen=True, slots=True)
class CoordinationRoute:
    provider_id: str
    endpoint_ref: str
    # Only the host's registered processing route can assert local processing.
    # A loopback proxy or a provider name alone cannot establish locality.
    local_processing: bool = False


@dataclass(frozen=True, slots=True)
class ProcessingPolicy:
    revision: int
    allow_local: bool = False
    allowed_endpoints: frozenset[tuple[str, str]] = frozenset()
    purposes: frozenset[CoordinationPurpose] = frozenset({"coordinate"})

    def permits(self, route: CoordinationRoute, purpose: CoordinationPurpose) -> bool:
        return (
            self.revision > 0
            and bool(route.provider_id and route.endpoint_ref)
            and purpose in self.purposes
            and (
                (self.allow_local and route.local_processing)
                or (route.provider_id, route.endpoint_ref) in self.allowed_endpoints
            )
        )


@dataclass(frozen=True, slots=True)
class SourceReference:
    kind: SourceKind
    resource_id: str
    version: int
    policy_revision: int


@dataclass(frozen=True, slots=True)
class MaterialSource:
    objective_id: str
    kind: SourceKind
    resource_id: str
    version: int
    policy: ProcessingPolicy

    @property
    def reference(self) -> SourceReference:
        return SourceReference(self.kind, self.resource_id, self.version, self.policy.revision)


@dataclass(frozen=True, slots=True)
class CoordinationMaterial:
    text: str
    # A derived fragment carries the full lineage, not just the last summary's policy.
    sources: tuple[MaterialSource, ...]
    required: bool = True


@dataclass(frozen=True, slots=True)
class CoordinationManifestEntry:
    digest: str
    references: tuple[SourceReference, ...]
    included: bool


@dataclass(frozen=True, slots=True)
class CoordinationContext:
    identity: CoordinationJobIdentity
    route: CoordinationRoute
    purpose: CoordinationPurpose
    fragments: tuple[str, ...]
    # Local provenance; never serialize this manifest as model input.
    sources: tuple[CoordinationManifestEntry, ...]
