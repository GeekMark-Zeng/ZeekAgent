"""Transport-independent results of an idempotent resource mutation."""

from pydantic import Field, JsonValue

from zeekagent.domain.models import StrictModel


class MutationResult(StrictModel):
    status_code: int = Field(ge=200, lt=300)
    body: dict[str, JsonValue] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
