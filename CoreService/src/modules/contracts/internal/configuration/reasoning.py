"""Apply an explicit session preference without changing shared provider definitions."""

from pydantic import JsonValue, ValidationError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import ReasoningEffort
from zeekagent.domain.providers import ModelBinding, ModelProfile


def with_reasoning_effort(binding: ModelBinding, effort: ReasoningEffort | None) -> ModelBinding:
    if effort is None:
        return binding
    try:
        profile = ModelProfile.model_validate(
            {**binding.profile.model_dump(), "reasoning_effort": effort}
        )
    except ValidationError:
        levels: list[JsonValue] = [level for level in binding.profile.reasoning_effort_levels]
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "The selected model does not support the requested reasoning effort.",
            422,
            details={
                "reason": "reasoning_effort_unsupported",
                "field": "reasoning_effort",
                "model_ref": binding.model_ref,
                "reasoning": binding.profile.reasoning,
                "allowed_levels": levels,
            },
        ) from None
    return binding.model_copy(update={"profile": profile})
