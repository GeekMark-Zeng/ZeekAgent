"""Local, per-attempt output measurements and the status-bar rate projection."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.models import StrictModel


class ModelOutputPerformance(StrictModel):
    duration_ms: float = Field(ge=0)
    first_output_ms: float | None = Field(default=None, ge=0)
    first_text_ms: float | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    observed_output_tokens: int = Field(default=0, ge=0)
    source: Literal["provider", "local_estimate", "unavailable"]


class OutputRate(StrictModel):
    run_id: str
    invocation_id: str | None = None
    mode: Literal["realtime", "average"]
    tokens_per_second: float | None = Field(default=None, ge=0)
    estimated: bool
    incomplete: bool = False
    output_tokens: int | None = Field(default=None, ge=0)
    model_duration_ms: float = Field(default=0, ge=0)
    model_calls: int = Field(default=0, ge=0)
    window_ms: int = 3000
    refresh_ms: int = 1000
    sampled_at: datetime
