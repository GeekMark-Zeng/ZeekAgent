"""Read-only model usage partitions for one visible execution, across generations."""

from zeekagent.domain.harness import HarnessMode, HarnessSource
from zeekagent.domain.models import StrictModel
from zeekagent.domain.runs import NonnegativeInt, Usage


class UsageBreakdown(StrictModel):
    requests: NonnegativeInt
    input_tokens: NonnegativeInt | None
    output_tokens: NonnegativeInt | None
    total_tokens: NonnegativeInt | None
    cache_read_tokens: NonnegativeInt | None
    cache_creation_tokens: NonnegativeInt | None
    reasoning_tokens: NonnegativeInt | None


class RunMetrics(StrictModel):
    run_id: str
    harness_mode: HarnessMode | None
    harness_mode_source: HarnessSource | None
    requests: NonnegativeInt
    usage: Usage
    actor: dict[str, UsageBreakdown]
    activity: dict[str, UsageBreakdown]
    input_estimates: dict[str, NonnegativeInt | None]
    latest_input: dict[str, NonnegativeInt | None]
    working_context: dict[str, int | str]
