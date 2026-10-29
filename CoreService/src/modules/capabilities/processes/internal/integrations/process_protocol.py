"""Shared process contract for native and isolated command execution."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol

from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    OutputSink,
    ProcessResult,
)


class ProcessExecutor(Protocol):
    async def run(
        self,
        argv: list[str],
        cwd: Path,
        sink: OutputSink,
        *,
        timeout_seconds: float,
        max_output_bytes: int,
        stop: asyncio.Event | None = None,
        started: Callable[[int], Awaitable[None]] | None = None,
    ) -> ProcessResult: ...
