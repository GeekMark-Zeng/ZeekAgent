"""A bounded conversation reference, separate from the user's instruction."""

from pydantic import Field

from zeekagent.domain.models import StrictModel


class HyperMessageQuote(StrictModel):
    message_id: str = Field(min_length=1, max_length=256)
    excerpt: str = Field(min_length=1, max_length=240)
    objective_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    source_task_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
