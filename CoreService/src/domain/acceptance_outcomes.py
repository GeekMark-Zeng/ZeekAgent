"""User-result obligations, selected before implementation and frozen in each check."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool

from zeekagent.domain.models import StrictModel

OutcomeKind = Literal[
    "behavior", "navigation", "editing", "data_semantics", "appearance", "documentation"
]
Viewport = Literal["desktop", "narrow"]


class UserOutcome(StrictModel):
    requirement: Annotated[str, Field(min_length=1, max_length=1024)] = Field(
        description="One independently verifiable result promised to the user, derived from the "
        "request before inspecting implementation tests. Separate required screens and operations."
    )
    kind: OutcomeKind = Field(
        description="navigation: reach a required view from the actual entry; editing: change "
        "existing visible editable values and commit them; data_semantics: reject invalid values "
        "of the correct primitive type and accept valid boundaries; appearance: rendered layout; "
        "documentation: inspected prose only; behavior: other executed functionality."
    )
    viewports: Annotated[list[Viewport], Field(max_length=2)] = Field(
        description="Use desktop and narrow for UI outcomes requested on computers and phones. "
        "Each becomes a separate obligation. Leave empty for outcomes independent of layout."
    )
    persistent: StrictBool = Field(
        description="For editing outcomes whose accepted changes must survive reopening/reload."
    )


class OutcomeRequirement(StrictModel):
    id: Annotated[str, Field(pattern=r"^criterion:[a-f0-9]{64}$")]
    requirement: Annotated[str, Field(min_length=1, max_length=2048)]
    kind: OutcomeKind
    viewport: Literal["any", "desktop", "narrow"] = "any"
    persistent: StrictBool = False
