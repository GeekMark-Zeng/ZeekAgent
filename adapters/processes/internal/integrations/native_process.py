"""Noninteractive native execution with bounded streaming and owned process-tree cleanup."""

import asyncio
import json
import os
import signal
import subprocess
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from io import BufferedReader
from pathlib import Path
from threading import Lock, Thread
from typing import TYPE_CHECKING, Literal, cast

from zeekagent.adapters.processes.internal.integrations.process_flags import (
    creation_flags,
)
from zeekagent.adapters.processes.internal.integrations.windows_job import WindowsJob

if TYPE_CHECKING:
    from zeekagent.adapters.processes.internal.integrations.windows_validation import (
        ValidationMonitor,
    )

StreamName = Literal["stdout", "stderr"]
TerminationReason = Literal["completed", "cancelled", "timeout", "budget", "error", "unknown"]
OutputSink = Callable[[StreamName, bytes], Awaitable[None]]


class OutputLimitError(Exception):
    """Output reached the configured maximum; terminate while retaining the accepted prefix."""


@dataclass(frozen=True)
class ProcessResult:
    exit_code: int
    reason: TerminationReason
    stdout: bytes
    stderr: bytes
    launches: tuple[tuple[str, str, int], ...] = ()


def process_environment() -> dict[str, str]:
    """Pass OS/tool lookup essentials without copying provider credentials into commands."""
    allowed = {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "HOME",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMDATA",
        "LANG",
        "LC_ALL",
        "TERM",
    }
    result = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    result.update(PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", GIT_TERMINAL_PROMPT="0")
    return result


def guard_interpreter() -> str:
    if sys.platform != "win32":
        return sys.executable
    # A venv redirector may spawn its interpreter before the redirector joins our job.
    # The isolated standard-library guard must itself be the process assigned to the job.
    executable = Path(sys.base_prefix) / "python.exe"
    if not executable.is_file():
        raise OSError("The base Python interpreter required by the native guard is unavailable.")
    return str(executable)


class NativeProcess:
    def __init__(
        self,
        argv: list[str],
        cwd: Path,
        env: dict[str, str],
        *,
        duplex: bool = False,
        monitor: "ValidationMonitor | None" = None,
        validation_stream: "_ValidationStream | None" = None,
    ) -> None:
        if not argv or any("\x00" in value for value in [*argv, str(cwd), *env, *env.values()]):
            raise ValueError("Command arguments and environment must be nonempty and NUL-free.")
        request: dict[str, object] = {"argv": argv, "cwd": str(cwd), "env": env}
        if duplex:
            request["stdio"] = True
        if len(json.dumps(request).encode()) > 1024 * 1024 - 128:
            raise ValueError("The native launch description exceeds its limit.")
        self.job: WindowsJob | None = None
        self.monitor = monitor
        self.validation_stream = validation_stream
        self.closed = False
        self.terminated = False
        self.command_exit_code: int | None = None
        self.result_reader: int | None = None
        result_writer: int | None = None
        if sys.platform != "win32":
            self.result_reader, result_writer = os.pipe()
            os.set_blocking(self.result_reader, False)
            request["result_fd"] = result_writer
        payload = json.dumps(request).encode() + b"\n"
        try:
            self.process = subprocess.Popen(
                [
                    guard_interpreter(),
                    "-I",
                    "-S",
                    "-u",
                    str(Path(__file__).with_name("process_guard.py")),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=process_environment(),
                close_fds=True,
                pass_fds=(result_writer,) if result_writer is not None else (),
                start_new_session=sys.platform != "win32",
                creationflags=creation_flags(),
            )
        except BaseException:
            if self.result_reader is not None:
                os.close(self.result_reader)
            raise
        finally:
            if result_writer is not None:
                os.close(result_writer)
        try:
            if os.name == "nt":
                self.job = WindowsJob(self.process.pid)
                if monitor:
                    monitor.attach(self.job.handle, self.process.pid)
            if validation_stream is not None:
                # The guard is still waiting for its launch request. A fast child may
                # finish before this worker can hand the process back to the loop.
                assert self.process.stderr is not None
                validation_stream.start(cast(BufferedReader, self.process.stderr))
            assert self.process.stdin is not None
            # The trusted guard cannot launch user code until tree ownership is established.
            self.process.stdin.write(payload)
            self.process.stdin.flush()
        except BaseException:
            self.close()
            raise

    def terminate(self) -> None:
        if self.terminated:
            return
        if self.job is not None:
            self.job.terminate()
        elif sys.platform != "win32":
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        elif self.process.poll() is None:
            self.process.kill()
        self.terminated = True

    def exited(self) -> bool:
        if self.command_exit_code is not None:
            return True
        if sys.platform != "win32":
            assert self.result_reader is not None
            try:
                data = os.read(self.result_reader, 32)
            except BlockingIOError:
                return False
            self.command_exit_code = int(data) if data.endswith(b"\n") else 125
            return True
        return self.process.poll() is not None

    def close(self) -> None:
        if self.closed:
            return
        try:
            self.terminate()
            self.process.wait(timeout=10)
        finally:
            for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
                if stream is not None:
                    stream.close()
            if self.validation_stream:
                self.validation_stream.join()
            if self.monitor:
                self.monitor.close()
            if self.job is not None:
                self.job.close()
            if self.result_reader is not None:
                os.close(self.result_reader)
            self.closed = True


class _ValidationStream:
    """Read stderr continuously without making test attribution wait for journal writes."""

    def __init__(self, monitor: "ValidationMonitor", limit: int) -> None:
        self.monitor = monitor
        self.loop = asyncio.get_running_loop()
        self.limit = limit
        self.ready = asyncio.Event()
        self.lock = Lock()
        self.pending = bytearray()
        self.done = False
        self.thread: Thread | None = None
        self.error: Exception | None = None

    def start(self, stream: BufferedReader) -> None:
        reader = Thread(target=self.pump, args=(stream,), name="validation-stderr", daemon=True)
        reader.start()
        self.thread = reader

    def join(self) -> None:
        if self.thread is not None:
            self.thread.join()

    def pump(self, stream: BufferedReader) -> None:
        try:
            while data := stream.read1(4096):
                with self.lock:
                    notify = not self.pending
                    self.pending.extend(data)
                    self.monitor.cursor += len(data)
                if notify:
                    self.loop.call_soon_threadsafe(self.ready.set)
                if self.monitor.cursor > self.limit:
                    return
        except Exception as error:
            self.error = error
        finally:
            with self.lock:
                self.done = True
            self.loop.call_soon_threadsafe(self.ready.set)

    async def read(self) -> bytes:
        while True:
            await self.ready.wait()
            self.ready.clear()
            with self.lock:
                if self.done:
                    self.ready.set()
                    if not self.pending and self.error:
                        raise self.error
                if self.pending or self.done:
                    data = bytes(self.pending)
                    self.pending.clear()
                    return data


class NativeExecutor:
    async def run(
        self,
        argv: list[str],
        cwd: Path,
        sink: OutputSink,
        *,
        timeout_seconds: float | None,
        max_output_bytes: int,
        stop: asyncio.Event | None = None,
        env: dict[str, str] | None = None,
        started: Callable[[int], Awaitable[None]] | None = None,
        monitor: "ValidationMonitor | None" = None,
    ) -> ProcessResult:
        if (
            (timeout_seconds is None and stop is None)
            or (timeout_seconds is not None and timeout_seconds <= 0)
            or max_output_bytes < 1
        ):
            raise ValueError("Timeout and output limits must be positive.")
        pending = _ValidationStream(monitor, max_output_bytes) if monitor else None
        spawn = asyncio.create_task(
            asyncio.to_thread(
                NativeProcess,
                argv,
                cwd,
                env or process_environment(),
                monitor=monitor,
                validation_stream=pending,
            )
        )
        try:
            child = await asyncio.shield(spawn)
        except asyncio.CancelledError:
            child = await spawn
            await asyncio.to_thread(child.close)
            raise
        buffers = {"stdout": bytearray(), "stderr": bytearray()}
        total = 0

        async def drain(name: StreamName, stream: BufferedReader) -> None:
            nonlocal total
            while data := (
                await pending.read()
                if pending and name == "stderr"
                else await asyncio.to_thread(stream.read1, 4096)
            ):
                truncated = len(data) > max_output_bytes - total
                data = data[: max_output_bytes - total]
                total += len(data)
                buffers[name].extend(data)
                if data:
                    await sink(name, data)
                if truncated:
                    raise OutputLimitError

        assert child.process.stdout is not None and child.process.stderr is not None
        err = cast(BufferedReader, child.process.stderr)
        readers = [
            asyncio.create_task(drain("stdout", cast(BufferedReader, child.process.stdout))),
            asyncio.create_task(drain("stderr", err)),
        ]
        reason: TerminationReason = "completed"
        try:
            if started is not None:
                await started(child.process.pid)
            # SDK workers use an independently bounded I/O watchdog and an owned stop
            # event. Command callers continue to provide a positive absolute timeout.
            deadline = (
                asyncio.get_running_loop().time() + timeout_seconds
                if timeout_seconds is not None
                else None
            )
            while not child.exited():
                for reader in readers:
                    if reader.done():
                        if isinstance(reader.exception(), OutputLimitError):
                            reason = "error"
                            break
                        reader.result()
                if reason == "error":
                    break
                if stop is not None and stop.is_set():
                    reason = "cancelled"
                    break
                if deadline is not None and asyncio.get_running_loop().time() >= deadline:
                    reason = "timeout"
                    break
                await asyncio.sleep(0.02)
            # Commands cannot leave descendants alive after the root command finishes.
            child.terminate()
            await asyncio.to_thread(child.process.wait, 10)
            outcomes = await asyncio.gather(*readers, return_exceptions=True)
            for outcome in outcomes:
                if isinstance(outcome, OutputLimitError):
                    reason = "error"
                elif isinstance(outcome, BaseException):
                    raise outcome
            assert child.process.returncode is not None
            stderr = bytes(buffers["stderr"])
            observations = (
                await asyncio.to_thread(monitor.finish, stderr)
                if monitor and reason == "completed" and child.process.returncode == 0
                else ()
            )
            return ProcessResult(
                child.command_exit_code
                if child.command_exit_code is not None
                else child.process.returncode,
                reason,
                bytes(buffers["stdout"]),
                stderr,
                observations,
            )
        finally:
            child.terminate()
            await asyncio.gather(*readers, return_exceptions=True)
            await asyncio.to_thread(child.close)
