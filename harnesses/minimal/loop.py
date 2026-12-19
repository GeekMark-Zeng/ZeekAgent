"""One developer, with the same settlement barrier before independent verification."""

from collections.abc import Sequence
from typing import Any, Protocol

from zeekagent.domain.harness import HarnessPolicy

# Keep the durable dispatch boundary for old checkpoints, without a worker fan-out.
DEVELOPMENT = (("dispatch", "agent"), ("agent", "task_boundary"))


class Settlement(Protocol):
    async def completion_status(self) -> dict[str, Any]: ...
    async def barrier(self) -> None: ...


def dispatch(policy: HarnessPolicy, requested: Sequence[str]) -> tuple[str, ...]:
    if requested:
        policy.require_delegation()
    return ()


async def settled(coordinator: "Settlement") -> bool:
    """Only a settled task may advance. Outstanding review work uses the durable wait path."""
    if (await coordinator.completion_status())["complete"]:
        await coordinator.barrier()
        return True
    return False
