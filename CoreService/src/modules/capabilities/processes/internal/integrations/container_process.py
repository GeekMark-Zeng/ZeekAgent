"""Run one bounded container effect with private lease renewal and deterministic cleanup."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast

from zeekagent.domain.container_network import NetworkTarget
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.modules.capabilities.processes.internal.integrations.container_egress import (
    AuthorizeTarget,
    EgressBridge,
    ProxyChannel,
)
from zeekagent.modules.capabilities.processes.internal.integrations.container_engine import (
    connect_engine,
    container_options,
    guard_result,
    service_label,
    verify_container,
)
from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    OutputSink,
    ProcessResult,
    StreamName,
    TerminationReason,
)
from zeekagent.modules.contracts.api.threads import joined_thread as joined_thread


class ContainerExecutor:
    def __init__(
        self,
        settings: SandboxSettings,
        root: Path,
        data_dir: Path,
        operation_id: str,
        environment_id: str,
        *,
        connect: Callable[[SandboxSettings], Any] = connect_engine,
        network_targets: list[NetworkTarget] | None = None,
        authorize_network: AuthorizeTarget | None = None,
    ) -> None:
        self.settings, self.root, self.operation_id, self.name = (
            settings,
            root,
            operation_id,
            environment_id,
        )
        self.owner = service_label(data_dir)
        self.connect = connect
        self.network_targets, self.authorize_network = network_targets or [], authorize_network
        if self.network_targets and authorize_network is None:
            raise ValueError("Container egress requires a live target authorizer.")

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
    ) -> ProcessResult:
        options = await joined_thread(
            container_options,
            self.settings,
            self.root,
            cwd,
            argv,
            self.name,
            self.owner,
            self.operation_id,
            timeout_seconds,
        )
        connecting = asyncio.create_task(asyncio.to_thread(self.connect, self.settings))
        if self.network_targets:
            request = json.loads(options["command"][0])
            request["proxy"] = True
            options["command"] = [json.dumps(request)]
        try:
            client = await asyncio.shield(connecting)
        except asyncio.CancelledError:
            client = await connecting
            await joined_thread(client.close)
            raise
        container = None
        stream = None
        reader: asyncio.Task[None] | None = None
        heartbeat: asyncio.Task[None] | None = None
        proxy: EgressBridge | None = None
        buffers = {"stdout": bytearray(), "stderr": bytearray()}
        queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=16)
        ended = object()
        stopped = False
        reason: TerminationReason = "completed"
        try:
            if stop is not None and stop.is_set():
                return ProcessResult(125, "cancelled", b"", b"")
            # create never pulls an image or overwrites an existing container name.
            creation = asyncio.create_task(asyncio.to_thread(client.containers.create, **options))
            try:
                container = await asyncio.shield(creation)
            except asyncio.CancelledError:
                container = await creation
                raise
            await joined_thread(
                verify_container, container, self.owner, self.operation_id, self.name
            )
            stream = await joined_thread(container.attach, stream=True, demux=True, logs=True)
            if stop is not None and stop.is_set():
                return ProcessResult(125, "cancelled", b"", b"")
            await joined_thread(container.start)
            if self.network_targets:
                assert self.authorize_network is not None
                proxy = EgressBridge(
                    ProxyChannel(client, container, self.settings.network_limits),
                    self.network_targets,
                    self.authorize_network,
                    self.settings.network_limits,
                )
                await proxy.start()
            if started is not None:
                await started(-1)
            loop = asyncio.get_running_loop()

            def consume() -> None:
                try:
                    for part in stream:
                        asyncio.run_coroutine_threadsafe(queue.put(part), loop).result()
                except Exception as error:
                    asyncio.run_coroutine_threadsafe(queue.put(error), loop).result()
                finally:
                    asyncio.run_coroutine_threadsafe(queue.put(ended), loop).result()

            reader = asyncio.create_task(asyncio.to_thread(consume))

            async def renew() -> None:
                while True:
                    await asyncio.sleep(self.settings.heartbeat_seconds)
                    result = await joined_thread(
                        container.exec_run,
                        [
                            "/usr/local/bin/python",
                            "-I",
                            "-S",
                            "-c",
                            "import os; os.utime('/run/zeek/heartbeat', None)",
                        ],
                        user="0:0",
                    )
                    if result.exit_code != 0:
                        await joined_thread(container.reload)
                        if container.attrs.get("State", {}).get("Running"):
                            raise OSError("The private container lease could not be renewed.")
                        return

            heartbeat = asyncio.create_task(renew())
            deadline = loop.time() + timeout_seconds
            total = 0
            while True:
                if not stopped and (
                    (stop is not None and stop.is_set()) or loop.time() >= deadline
                ):
                    reason = "cancelled" if stop is not None and stop.is_set() else "timeout"
                    await joined_thread(container.kill)
                    stopped = True
                if heartbeat.done():
                    heartbeat.result()
                if proxy is not None and (
                    proxy.failure is not None or (proxy.task is not None and proxy.task.done())
                ):
                    await joined_thread(container.reload)
                    if container.attrs.get("State", {}).get("Running"):
                        proxy.check()
                try:
                    part = await asyncio.wait_for(queue.get(), 0.1)
                except TimeoutError:
                    continue
                if part is ended:
                    break
                if isinstance(part, Exception):
                    raise part
                for name, data in zip(("stdout", "stderr"), part, strict=True):
                    if not data:
                        continue
                    accepted = data[: max(0, max_output_bytes - total)]
                    total += len(accepted)
                    buffers[name].extend(accepted)
                    if accepted:
                        await sink(cast(StreamName, name), accepted)
                    if len(accepted) != len(data) and not stopped:
                        reason, stopped = "error", True
                        await joined_thread(container.kill)
            await reader
            await joined_thread(container.reload)
            state = container.attrs.get("State", {})
            if state.get("Running"):
                raise OSError("The container output closed before a confirmed exit.")
            code = state.get("ExitCode")
            if type(code) is not int:
                raise OSError("The container exit code is unavailable.")
            if not stopped:
                saved = await joined_thread(guard_result, container)
                if saved is not None:
                    code, reason = saved
                else:
                    reason = "error"
            return ProcessResult(code, reason, bytes(buffers["stdout"]), bytes(buffers["stderr"]))
        except (asyncio.CancelledError, ServiceError):
            raise
        except Exception:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The container request failed; inspect its operation recovery state.",
                503,
            ) from None
        finally:
            if heartbeat is not None:
                heartbeat.cancel()
                await asyncio.gather(heartbeat, return_exceptions=True)
            try:
                if proxy is not None:
                    await proxy.close()
            finally:
                try:
                    await self.remove_container(container)
                finally:
                    try:
                        if stream is not None:
                            await joined_thread(stream.close)
                        if reader is not None and not reader.done():
                            while not reader.done():
                                try:
                                    await asyncio.wait_for(queue.get(), 0.1)
                                except TimeoutError:
                                    pass
                            await asyncio.gather(reader, return_exceptions=True)
                    finally:
                        await joined_thread(client.close)

    async def remove_container(self, container: Any) -> None:
        if container is not None:
            await joined_thread(
                verify_container, container, self.owner, self.operation_id, self.name
            )
            await joined_thread(container.remove, force=True)
