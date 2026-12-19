"""The durable observations and commands needed by the engine-independent run loop."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, NamedTuple, Protocol

from zeekagent.domain.agent_tasks import TaskStatus
from zeekagent.domain.runs import PhaseSummary, Run, RunConfiguration, RunStatus


@dataclass(frozen=True, slots=True)
class TaskHeader:
    id: str
    revision: int
    status: TaskStatus
    dependencies: tuple[str, ...]
    position: int


class RunControlState(NamedTuple):
    status: RunStatus
    generation: int
    has_pending_input: bool


class RunControls(Protocol):
    async def control_states(self, identifiers: Sequence[str]) -> dict[str, RunControlState]: ...


class ClaimStore(Protocol):
    async def get(self, run_id: str) -> Run: ...
    async def configuration(self, run_id: str) -> RunConfiguration: ...
    async def account_active_time(self, run_id: str, generation: int) -> Run: ...
    async def apply_live_adoption(self, run: Run, configuration: RunConfiguration) -> Run: ...
    async def has_workflow_in_progress(self, run: Run) -> bool: ...
    async def needs_source_routing(self, run: Run) -> bool: ...
    async def completion_pending(self, run: Run) -> bool: ...
    async def await_children(self, run: Run) -> None: ...
    async def set_waiting(
        self,
        run_id: str,
        generation: int,
        status: Literal["paused", "waiting_input", "waiting_approval"],
        reason: str,
    ) -> Run: ...
    async def finish(
        self,
        run_id: str,
        generation: int,
        status: Literal["succeeded", "failed", "cancelled", "recovery_required"],
        reason: str | None = None,
    ) -> Run: ...


class InputBoundary(Protocol):
    @property
    def run(self) -> Run: ...


class ClaimInputs(Protocol):
    async def boundary(
        self, run_id: str, generation: int, *, preserve_generation: bool = False
    ) -> InputBoundary: ...


class ClaimJournal(Protocol):
    async def phase(self, run_id: str, generation: int, phase: PhaseSummary) -> Run: ...


class InterruptibleScope(Protocol):
    async def cancel(self) -> None: ...
    def steer_generation(self) -> bool: ...
