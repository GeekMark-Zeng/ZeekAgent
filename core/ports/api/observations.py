"""Request-local observation values shared without importing execution strategies."""

from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Literal

from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.models import Diagnostic

WorkflowStage = Literal["implementation", "verification", "repair", "delivery", "complete"]


@dataclass(frozen=True)
class ModelStage:
    stage: WorkflowStage
    run_id: str
    generation: int
    delivery_allowed: bool = False


@dataclass
class MemoryInjection:
    sources: list[ContextSource] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)


current_model_stage: ContextVar[ModelStage | None] = ContextVar(
    "workflow_model_stage", default=None
)
current_memory: ContextVar[MemoryInjection | None] = ContextVar(
    "zeek_memory_injection", default=None
)
report_correction: ContextVar[bool] = ContextVar("zeek_report_correction", default=False)
