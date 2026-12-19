"""A retrieval-only view that does not expose memory mutations or storage handles."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from zeekagent.domain.memories import Memory


class MemoryReader(Protocol):
    async def relevant(self, query: str, workspace_id: str | None, limit: int) -> list[Memory]: ...


@dataclass(frozen=True, slots=True)
class MemoryReadView:
    _retrieve: Callable[[str, str | None, int], Awaitable[list[Memory]]]

    async def relevant(self, query: str, workspace_id: str | None, limit: int) -> list[Memory]:
        return await self._retrieve(query, workspace_id, limit)
