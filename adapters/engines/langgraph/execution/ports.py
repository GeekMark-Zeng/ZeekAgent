"""Read-only host interfaces required by execution gates."""

from typing import Protocol

from zeekagent.adapters.storage.api.run_repository import RunInputBoundary
from zeekagent.domain.runs import Run


class RunReader(Protocol):
    async def input_boundary(self, run_id: str) -> RunInputBoundary: ...

    async def get(self, run_id: str) -> Run: ...

    async def has_workflow_in_progress(self, run: Run) -> bool: ...

    async def live_adoption_ready(self, run: Run) -> bool: ...
