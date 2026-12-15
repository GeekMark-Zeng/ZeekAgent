"""Native request parameters and physical model capacity."""

from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from zeekagent.domain.providers import ModelBinding, ModelProfile

WindowKind = Literal["shared", "input"]


def input_capacity(window: int, output: int, kind: WindowKind = "shared") -> int:
    if window < 1 or output < 1 or kind not in {"shared", "input"}:
        raise ValueError("Model capacity requires positive declared limits and a window kind.")
    capacity = window - output if kind == "shared" else window
    if capacity < 1:
        raise ValueError("The shared context window must leave room for input.")
    return capacity


def requested_output_tokens(profile: "ModelProfile", parameters: dict[str, Any]) -> int:
    """Read the actual wire setting, including provider-specific parameter names."""
    for key in ("max_output_tokens", "max_completion_tokens", "max_tokens"):
        value = parameters.get(key)
        if value is not None:
            if type(value) is not int or not 1 <= value <= profile.max_output_tokens:
                raise ValueError("The request output limit exceeds the frozen model capability.")
            return value
    return profile.max_output_tokens


def output_parameter(binding: "ModelBinding") -> str:
    # The pinned ChatOpenAI adapter converts this field for both OpenAI protocols.
    if binding.provider.sdk_runtime_ref is None and binding.provider.protocol in {
        "openai_chat",
        "openai_responses",
    }:
        return "max_completion_tokens"
    return "max_tokens"


def requested_input_capacity(profile: "ModelProfile", parameters: dict[str, Any]) -> int:
    return input_capacity(
        profile.context_window_tokens,
        requested_output_tokens(profile, parameters),
        profile.context_window_kind,
    )
