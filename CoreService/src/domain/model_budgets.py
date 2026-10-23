"""Use declared model capacity while application token quotas are disabled."""

from dataclasses import dataclass
from typing import Any, Literal

from zeekagent.domain.model_capacity import input_capacity
from zeekagent.domain.providers import ModelBinding, ModelProfile

BudgetPurpose = Literal["agent", "intent", "summary", "job", "probe"]


@dataclass(frozen=True)
class OutputBudgetPolicy:
    purpose: BudgetPurpose = "agent"
    recover_truncation: bool = True

    def tokens(self, profile: ModelProfile) -> int:
        return profile.max_output_tokens

    def input_limit(self, profile: ModelProfile) -> int:
        return profile.input_token_limit


def requested_output_tokens(profile: ModelProfile, parameters: dict[str, Any]) -> int:
    """Validate the native protocol's output capacity without adding an application quota."""
    for key in ("max_output_tokens", "max_completion_tokens", "max_tokens"):
        if key in parameters and parameters[key] is not None:
            value = parameters[key]
            if type(value) is not int or not 1 <= value <= profile.max_output_tokens:
                raise ValueError("The request output limit exceeds the frozen model capability.")
            return value
    return profile.max_output_tokens


def output_parameter(binding: ModelBinding) -> str:
    if binding.provider.sdk_runtime_ref is not None:
        return "max_tokens"
    # The pinned ChatOpenAI adapter converts this field for both protocols.
    if binding.provider.protocol in {"openai_chat", "openai_responses"}:
        return "max_completion_tokens"
    return "max_tokens"


def requested_input_capacity(profile: ModelProfile, parameters: dict[str, Any]) -> int:
    return input_capacity(
        profile.context_window_tokens,
        requested_output_tokens(profile, parameters),
        profile.context_window_kind,
    )
