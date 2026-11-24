"""Owned, bounded native stdio independent of higher-level protocols."""

import json
import queue
import tempfile
import threading
from collections.abc import Awaitable, Callable
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, cast

import anyio

from zeekagent.modules.capabilities.processes.api.native_process import (
    NativeProcess,
    process_environment,
)
from zeekagent.modules.capabilities.processes.api.workspace_process import (
    probe_workspace_isolation,
    workspace_executor_binary,
    workspace_policy,
)
from zeekagent.modules.contracts.api.threads import joined_thread


@dataclass(frozen=True)
class NativeStdioSpec:
    root: Path
    data_dir: Path
    argv: tuple[str, ...]
    runtime_paths: tuple[Path, ...] = ()
    denied_paths: tuple[Path, ...] = ()
    directory_name: str = "stdio-sandboxes"


class NativeStdioChannel:
    """Own subprocesses independently of SDK and protocol-specific launch helpers."""

    def __init__(
        self,
        spec: NativeStdioSpec,
        max_bytes: int = 16 * 1024 * 1024,
        collect: Callable[[Path], Awaitable[None]] | None = None,
    ):
        self.spec, self.max_bytes = spec, max_bytes
        self.process: NativeProcess | None = None
        self.directories = ExitStack()
        self.frames: queue.Queue[tuple[int, bytes]] = queue.Queue(maxsize=16)
        self.readers: list[threading.Thread] = []
        self.closed = False
        self.stderr_tail = b""
        self.scratch: Path | None = None
        self.collect = collect

    async def open(self) -> None:
        await probe_workspace_isolation(self.spec.root)
        try:
            await joined_thread(self._open)
        except BaseException:
            with anyio.CancelScope(shield=True):
                await self.close()
            raise

    @property
    def pid(self) -> int:
        if self.process is None:
            raise OSError("The isolated stdio process has not started.")
        return self.process.process.pid

    def _open(self) -> None:
        spec = self.spec
        root = spec.root.resolve(strict=True)
        denied = tuple(path.resolve(strict=True) for path in spec.denied_paths)
        runtime = tuple(path.resolve(strict=True) for path in spec.runtime_paths)
        profile = spec.data_dir.resolve()
        parent = (profile / spec.directory_name).resolve()
        if any(
            path.is_relative_to(blocked) for path in (root, parent, *runtime) for blocked in denied
        ):
            raise ValueError("The isolated stdio runtime or snapshot overlaps a denied workspace.")
        # Windows tools use the scratch path for their profile as well as TEMP. Keep it
        # independent of the nested policy path and grant only the unique child directory.
        candidates = (Path(tempfile.gettempdir()).resolve(strict=True), profile)
        parents = [
            path
            for path in candidates
            if not any(path.is_relative_to(source) for source in (root, *runtime, *denied))
        ]
        if not parents:
            raise ValueError("The private stdio directory overlaps a source or runtime directory.")
        scratch_parent = min(parents, key=lambda path: len(str(path)))
        parent.mkdir(parents=True, exist_ok=True)
        directory = self.directories.enter_context(
            tempfile.TemporaryDirectory(prefix="native-", dir=parent)
        )
        owned = Path(directory).resolve(strict=True)
        if owned.parent != parent:
            raise ValueError("The isolated stdio policy directory escaped its owner.")
        scratch = self.directories.enter_context(
            tempfile.TemporaryDirectory(prefix="zeek-stdio-", dir=scratch_parent)
        )
        self.scratch = Path(scratch).resolve(strict=True)
        if self.scratch.parent != scratch_parent:
            raise ValueError("The isolated stdio scratch escaped its owner.")
        policy = cast(
            dict[str, Any],
            workspace_policy(
                list(spec.argv), root, root, self.scratch, 1, read_only=True, denied_paths=denied
            ),
        )
        # The owning Job and individual call deadlines bound execution.
        policy["process"]["timeout"] = 0
        policy["filesystem"]["readonlyPaths"].extend(str(path) for path in runtime)
        config = owned / "policy.json"
        config.write_text(json.dumps(policy), encoding="utf-8")
        self.process = NativeProcess(
            [str(workspace_executor_binary()), str(config)],
            root,
            process_environment(),
            duplex=True,
        )
        for kind, stream in ((1, self.process.process.stdout), (2, self.process.process.stderr)):
            assert stream is not None
            reader = threading.Thread(target=self._read, args=(kind, stream), daemon=True)
            self.readers.append(reader)
            reader.start()

    def _read(self, kind: int, stream: BinaryIO) -> None:
        try:
            while not self.closed:
                data = stream.read1(65536)  # type: ignore[attr-defined]
                if not data:
                    break
                if kind == 2:
                    # Keep a bounded diagnostic tail even if session teardown wins
                    # the race with protocol delivery. It is never a protocol frame.
                    self.stderr_tail = (self.stderr_tail + data)[-4096:]
                while not self.closed:
                    try:
                        self.frames.put((kind, data), timeout=0.1)
                        break
                    except queue.Full:
                        continue
        except (OSError, ValueError):
            pass

    def read_frame(self) -> tuple[int, bytes] | None:
        while not self.closed:
            try:
                return self.frames.get(timeout=0.1)
            except queue.Empty:
                if (
                    self.process is not None
                    and self.process.exited()
                    and not any(reader.is_alive() for reader in self.readers)
                ):
                    return None
        return None

    def write(self, data: bytes) -> None:
        if self.closed or self.process is None or len(data) > self.max_bytes:
            raise OSError("The isolated stdio input is closed or exceeds the message boundary.")
        stream = self.process.process.stdin
        assert stream is not None
        stream.write(data)
        stream.flush()

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.process is not None:
            await joined_thread(self.process.close)
        for reader in self.readers:
            await joined_thread(reader.join, 5)
        try:
            if self.collect is not None and self.scratch is not None:
                await self.collect(self.scratch)
        finally:
            await joined_thread(self.directories.close)
