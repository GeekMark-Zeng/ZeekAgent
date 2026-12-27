"""Immutable, user-selected execution policy. It never grants capabilities."""

from collections.abc import Mapping
from typing import Literal, Self

from pydantic import ConfigDict, Field, JsonValue, field_validator

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import StrictModel

HarnessMode = Literal["standard", "sim"]
HarnessSource = Literal["draft", "workspace", "user", "default"]
HarnessFeature = Literal[
    "sim_harness",
    "compact_prompts",
    "dynamic_tools",
    "working_context",
    "resource_feedback",
    "automatic_evidence_binding",
    "simplified_execution",
]


class HarnessPolicy(StrictModel):
    """A missing policy on an older execution means legacy behavior, not new defaults."""

    model_config = ConfigDict(frozen=True)
    # Version 1 is part of existing development and checkpoint digests.
    version: Literal[1, 2, 3] = 1
    mode: HarnessMode
    source: HarnessSource
    disabled: tuple[HarnessFeature, ...] = Field(default=(), exclude_if=lambda value: not value)

    @field_validator("version", mode="before")
    @classmethod
    def supported_version(cls, value: object) -> object:
        if type(value) is not int or value not in (1, 2, 3):
            raise ValueError("This harness policy version cannot be resumed.")
        return value

    def enables(self, feature: HarnessFeature) -> bool:
        return feature not in self.disabled

    @property
    def sim(self) -> bool:
        return self.mode == "sim"

    @property
    def single_agent(self) -> bool:
        return self.sim and self.version in (2, 3)

    @property
    def compact_sim(self) -> bool:
        return self.single_agent and self.enables("compact_prompts")

    def require_delegation(self) -> None:
        if self.single_agent:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Sim uses one development agent. Start a new task in Standard mode to delegate.",
                403,
                details={"reason": "sim_single_agent"},
            )

    @classmethod
    def select(
        cls,
        draft: HarnessMode | None,
        workspace: Mapping[str, JsonValue],
        user: Mapping[str, JsonValue],
        disabled: tuple[HarnessFeature, ...],
    ) -> Self:
        choices: tuple[tuple[HarnessSource, object], ...] = (
            ("draft", draft),
            ("workspace", workspace.get("harness_mode")),
            ("user", user.get("harness_mode")),
            ("default", "standard"),
        )
        for source, mode in choices:
            if mode is None:
                continue
            if mode not in ("standard", "sim"):
                raise ServiceError(ErrorCode.INVALID_REQUEST, "Invalid harness mode.", 422)
            if mode == "sim" and "sim_harness" in disabled and source != "draft":
                return cls(mode="standard", source="default", disabled=disabled)
            return cls(
                # The archived Python fixture can read native v3, but only creates v2 snapshots.
                version=2 if mode == "sim" else 1,
                mode="sim" if mode == "sim" else "standard",
                source=source,
                disabled=disabled,
            )
        raise AssertionError("Missing product default.")

    def require_available(self) -> None:
        if self.sim and not self.enables("sim_harness"):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Sim is unavailable on this service. Select Standard for a new task.",
                409,
                details={"reason": "sim_unavailable"},
            )
