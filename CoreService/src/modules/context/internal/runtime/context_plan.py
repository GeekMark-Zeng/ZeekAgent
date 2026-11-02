"""Predict input pressure without limiting model output or cumulative task usage."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil, floor

from zeekagent.domain.models import Diagnostic


@dataclass(frozen=True)
class ContextPressure:
    input_tokens: int
    input_limit: int
    error_margin: int
    expected_growth: int
    headroom: int
    estimate_error_ratio: float

    @property
    def threshold(self) -> int:
        return max(0, self.input_limit - self.error_margin - self.expected_growth)

    @property
    def needs_compaction(self) -> bool:
        return self.input_tokens > self.threshold

    @property
    def target(self) -> int:
        available = max(0, self.input_limit - self.expected_growth - self.headroom)
        target = floor(available / (1 + self.estimate_error_ratio))
        # Uncertainty scales with the projected input, not the original history.
        return max(0, min(target, available - ceil(target * self.estimate_error_ratio)))

    def diagnostic(self) -> Diagnostic:
        return Diagnostic(
            code="context_compaction_plan",
            severity="info",
            message="Compression pressure includes observed growth and estimation uncertainty; "
            "the target never authorizes dropping required evidence or limits task usage.",
            details={
                "policy": "incremental/1",
                "input_tokens": self.input_tokens,
                "input_limit": self.input_limit,
                "error_margin_tokens": self.error_margin,
                "estimate_error_ratio": self.estimate_error_ratio,
                "expected_growth_tokens": self.expected_growth,
                "headroom_tokens": self.headroom,
                "compression_threshold_tokens": self.threshold,
                "target_input_tokens": self.target,
                "compaction_recommended": self.needs_compaction,
            },
        )


def context_pressure(
    input_tokens: int,
    input_limit: int,
    recent_growth: Sequence[int] = (),
    *,
    estimate_error_ratio: float | None = None,
) -> ContextPressure:
    if min(input_tokens, *recent_growth, 0) < 0 or input_limit < 1:
        raise ValueError("Context measurements must be nonnegative with positive capacity.")
    # Bootstrap uncertainty is not a model output or task token quota.
    ratio = max(0.01, estimate_error_ratio) if estimate_error_ratio is not None else 0.03
    margin = ceil(input_tokens * ratio)
    samples = sorted(value for value in recent_growth[-8:] if value > 0)
    growth = samples[ceil(len(samples) * 0.75) - 1] if samples else 0
    return ContextPressure(input_tokens, input_limit, margin, growth, growth, ratio)


def stable_prefix_boundary(
    rows: Sequence[tuple[str | None, str, str]],
    current_turn_id: str | None = None,
) -> int:
    """Freeze only a completed prefix before the current user input or unfinished work."""
    current = next(
        (index for index, row in enumerate(rows) if current_turn_id and row[0] == current_turn_id),
        max((index for index, row in enumerate(rows) if row[1] == "user"), default=len(rows)),
    )
    return min(
        current, next((index for index, row in enumerate(rows) if row[2] != "completed"), len(rows))
    )
