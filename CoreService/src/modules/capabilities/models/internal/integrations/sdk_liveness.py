"""Bound stalled SDK I/O without imposing an inference-duration deadline."""

import asyncio
from typing import Any

from langchain_core.exceptions import ModelConnectionError, ModelTimeoutError

from zeekagent.modules.capabilities.models.internal.integrations.sdk_wire import Channel


class SDKWorkerTimeoutError(ModelTimeoutError):
    def __init__(self, phase: str, timeout: float) -> None:
        super().__init__("SDK worker stopped responding.")
        self.zeek_details = {
            "reason": "sdk_worker_inactive",
            "phase": phase,
            "timeout_seconds": timeout,
        }


class SDKWorkerConnectionError(ModelConnectionError):
    def __init__(self, phase: str) -> None:
        super().__init__("SDK worker disconnected.")
        self.zeek_details = {"reason": "sdk_worker_disconnected", "phase": phase}


class SDKWorkerActivity:
    def __init__(self, timeout: float) -> None:
        self.timeout = timeout
        self.deadline: asyncio.Timeout | None = None

    def touch(self) -> None:
        if self.deadline is not None and not self.deadline.expired():
            self.deadline.reschedule(asyncio.get_running_loop().time() + self.timeout)

    async def write(self, channel: Channel, value: dict[str, Any]) -> None:
        async with asyncio.timeout(self.timeout):
            await channel.write(value)
        self.touch()

    async def read(self, channel: Channel, relay: asyncio.Task[None] | None) -> dict[str, Any]:
        # The timeout covers waiting for I/O, never a consumer processing a yielded chunk.
        async with asyncio.timeout(self.timeout) as deadline:
            self.deadline = deadline
            receive = asyncio.create_task(channel.read())
            try:
                if relay is not None:
                    if not relay.done():
                        await asyncio.wait((receive, relay), return_when=asyncio.FIRST_COMPLETED)
                    if relay.done():
                        # Owner authorization and HTTP failures take precedence over EOF.
                        relay.result()
                return await receive
            finally:
                self.deadline = None
                if not receive.done():
                    receive.cancel()
                await asyncio.gather(receive, return_exceptions=True)
