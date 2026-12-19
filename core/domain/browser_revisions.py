"""Bounded argument edits to an owned browser recipe; assertions remain executable steps."""

from typing import Annotated, Any, Self

from pydantic import Field, field_validator, model_validator

from zeekagent.domain.browser_tools import BrowserCall, BrowserScenario
from zeekagent.domain.models import StrictModel
from zeekagent.domain.operations import Digest


class BrowserArgumentReplacement(StrictModel):
    index: Annotated[int, Field(strict=True, ge=0, le=127)] = Field(
        description="Zero-based index in the original calls array, excluding automatic navigation."
    )
    arguments: dict[str, Any] = Field(
        description="Complete replacement arguments for this one action. Keep required outcomes."
    )


class BrowserScenarioRevision(StrictModel):
    process_id: Annotated[str, Field(min_length=1, max_length=200)]
    digest: Digest
    replacements: Annotated[list[BrowserArgumentReplacement], Field(min_length=1, max_length=128)]

    @model_validator(mode="after")
    def unique_steps(self) -> Self:
        if len({item.index for item in self.replacements}) != len(self.replacements):
            raise ValueError("Each original browser step may be replaced only once.")
        return self


class BrowserScenarioInput(BrowserScenario):
    reuse: BrowserScenarioRevision | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="To fix an earlier scenario without rewriting it, copy its scenario_reference "
        "process_id and digest, then supply replacements for the incorrect action arguments. "
        "Omit calls; keep the same entry_path, input_paths, engine and entry_mode. The source must "
        "be your own settled browser execution in this run. Every step executes again in a fresh "
        "isolated page; this is recipe reuse, not reuse of a failed verdict or page state.",
    )

    @field_validator("calls")
    @classmethod
    def resolve_single_download(cls, calls: list[BrowserCall]) -> list[BrowserCall]:
        """Accept an explicit wire selector, never repair or guess a numeric index."""
        earlier: list[int] = []
        resolved = []
        for index, call in enumerate(calls):
            if call.tool == "browser_download":
                earlier.append(index)
            elif (
                call.tool in {"browser_upload", "browser_corrupt_saved_json"}
                and call.arguments.get("download_step") == "only"
                and len(earlier) == 1
            ):
                args = {**call.arguments, "download_step": earlier[0]}
                call = call.model_copy(update={"arguments": args})
            resolved.append(call)
        return resolved

    @model_validator(mode="after")
    def distinct_recipe_modes(self) -> Self:
        if self.reuse is not None and self.calls:
            raise ValueError("Use either calls or reuse, not both. No browser action was executed.")
        return self
