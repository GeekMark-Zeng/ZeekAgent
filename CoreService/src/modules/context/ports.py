"""Scoped history observations consumed by context projection."""

from typing import Protocol

from zeekagent.domain.runs import Run, RunConfiguration


class RunContextReader(Protocol):
    async def user_text(self, run_id: str) -> str: ...

    async def run(self, run_id: str) -> Run: ...

    async def inline_guidance_allowed(self, run: Run, configuration: RunConfiguration) -> bool: ...
