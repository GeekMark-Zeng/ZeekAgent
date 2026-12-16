"""User-result obligations, selected before implementation and frozen in each check."""

from dataclasses import dataclass, replace
from typing import Annotated, Literal

from pydantic import Field, StrictBool

from zeekagent.domain.models import StrictModel
from zeekagent.domain.serialization import content_digest


@dataclass(frozen=True, slots=True)
class AssignedOutcome:
    """A verifier's immutable reference to an original passage owned by this work item."""

    input_id: str
    start: int
    end: int
    text: str
    local_text: str | None = None
    work_item_id: str | None = None

    def for_participant(self, original: str, item: str, participants: int) -> "AssignedOutcome":
        if not item or participants < 2 or original[self.start : self.end] != self.text:
            return self
        from zeekagent.domain.hyper_batch_orders import batch_contribution

        local = batch_contribution(original, self.text, participants)
        return replace(self, local_text=local, work_item_id=item) if local else self

    @property
    def criterion_id(self) -> str:
        digest = content_digest(
            [self.input_id, self.start, self.end, self.text, self.work_item_id]
            if self.work_item_id
            else [self.input_id, self.start, self.end, self.text]
        )
        return "criterion:" + digest.removeprefix("sha256:")

    @property
    def label(self) -> str:
        wording = self.local_text or self.text
        if len(wording) <= 2048:
            return wording
        # AcceptanceEvidence has a bounded label. The review context carries the full passage.
        return f"{wording[:256]}\u2026 [{self.input_id}:{self.start}:{self.end}]"


OutcomeKind = Literal[
    "behavior",
    "touch",
    "navigation",
    "editing",
    "transaction",
    "data_semantics",
    "backup_restore",
    "appearance",
    "documentation",
]
Viewport = Literal["desktop", "narrow"]
VIEWPORT_SUFFIX = {
    "narrow": " [Viewport: narrow, at most 480 CSS px.]",
    "desktop": " [Viewport: desktop, at least 768 CSS px.]",
}


class UserOutcome(StrictModel):
    requirement: Annotated[str, Field(min_length=1, max_length=1024)] = Field(
        description="One independently verifiable result promised to the user, derived from the "
        "request before inspecting implementation tests. Separate required screens and operations."
    )
    kind: OutcomeKind = Field(
        description="touch: a requested touchscreen action and its visible result, separate from "
        "keyboard and mouse controls; navigation: reach a required view from the actual entry; "
        "editing: update "
        "existing record fields and reopen them; transaction: commit a business action such as "
        "a sale or refund and check resulting balances or records, not transient input fields. "
        "Separate record editing from transactions; data_semantics: reject invalid values "
        "of the correct primitive type and accept valid boundaries; backup_restore: restore "
        "persisted records from the promised browser JSON backup after local corruption; "
        "appearance: rendered layout; "
        "documentation: inspected prose only; behavior: other executed functionality."
    )
    viewports: Annotated[list[Viewport], Field(max_length=2)] = Field(
        description="Use desktop and narrow for UI outcomes requested on computers and phones. "
        "Each becomes a separate obligation. Leave empty for outcomes independent of layout."
    )
    persistent: StrictBool = Field(
        description="Whether saved progress, edited fields or a committed result must "
        "survive reload."
    )


class OutcomeRequirement(StrictModel):
    id: Annotated[str, Field(pattern=r"^criterion:[a-f0-9]{64}$")]
    requirement: Annotated[str, Field(min_length=1, max_length=2048)]
    kind: OutcomeKind
    viewport: Literal["any", "desktop", "narrow"] = "any"
    persistent: StrictBool = False
