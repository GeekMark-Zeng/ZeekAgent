"""Read-only model usage partitions for one visible execution, across generations."""

from pydantic import Field

from zeekagent.domain.harness import HarnessMode, HarnessSource
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.runs import NonnegativeInt, Usage


class UsageSubtotal(StrictModel):
    known_sum: NonnegativeInt
    reported_requests: PositiveInt


class UsageBreakdown(StrictModel):
    requests: NonnegativeInt
    input_tokens: NonnegativeInt | None
    output_tokens: NonnegativeInt | None
    total_tokens: NonnegativeInt | None
    cache_read_tokens: NonnegativeInt | None
    cache_creation_tokens: NonnegativeInt | None
    reasoning_tokens: NonnegativeInt | None
    partial_usage: dict[str, UsageSubtotal] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )


class RunMetrics(StrictModel):
    run_id: str
    harness_mode: HarnessMode | None
    harness_mode_source: HarnessSource | None
    requests: NonnegativeInt
    usage: Usage
    partial_usage: dict[str, UsageSubtotal] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    actor: dict[str, UsageBreakdown]
    activity: dict[str, UsageBreakdown]
    input_estimates: dict[str, NonnegativeInt | None]
    latest_input: dict[str, NonnegativeInt | None]
    working_context: dict[str, int | str]
