"""Capture explicit package sources using managed processes and immutable in-memory entries."""

import asyncio
import contextlib
import os
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import GitSource, InstallationSettings, SourceReference
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.files.internal.integrations.package_files import (
    read_archive,
    read_directory,
)
from zeekagent.modules.capabilities.processes.api.native_process import (
    NativeExecutor,
    StreamName,
    process_environment,
)


@dataclass(frozen=True)
class CapturedPackage:
    files: dict[str, bytes]
    executable_paths: set[str]
    git_commit: str | None = None


async def capture_source(
    source: SourceReference,
    limits: InstallationSettings,
    staging_root: Path,
    artifact_reader: Callable[[str], Awaitable[bytes]],
) -> CapturedPackage:
    if source.kind == "git":
        return await capture_git(source, limits, staging_root)
    executable: set[str] = set()
    if source.kind == "artifact":
        data = await artifact_reader(source.artifact_id)
    else:
        path = await asyncio.to_thread(Path(source.path).expanduser)
        if not path.is_absolute() or any(
            item.is_symlink() or item.is_junction() for item in (path, *path.parents)
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Package sources require an absolute path without links.",
                422,
            )
        if path.is_dir():
            control = CaptureControl(limits.source_timeout_seconds)
            task = asyncio.create_task(
                asyncio.to_thread(
                    read_directory, path, limits, control, executable_paths=executable
                )
            )
            try:
                files = await asyncio.shield(task)
            except BaseException:
                control.stop.set()
                with contextlib.suppress(BaseException):
                    await task
                raise
            return CapturedPackage(files, executable)

        def read() -> bytes:
            try:
                with path.open("rb") as stream:
                    return stream.read(limits.max_archive_bytes + 1)
            except OSError as error:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "The local package file is unavailable.", 404
                ) from error

        data = await asyncio.to_thread(read)
        if path.name == "SKILL.md":
            if len(data) > limits.max_file_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "The skill exceeds its file limit.", 413
                )
            return CapturedPackage({"SKILL.md": data}, set())
    files = await asyncio.to_thread(read_archive, data, limits, executable_paths=executable)
    return CapturedPackage(files, executable)


async def capture_git(
    source: GitSource, limits: InstallationSettings, staging_root: Path
) -> CapturedPackage:
    executable = shutil.which("git")
    if executable is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "Git is required to import this source.", 503
        )
    if any(
        path.is_symlink() or path.is_junction() for path in (staging_root, *staging_root.parents)
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Package staging cannot traverse links.", 403
        )
    await asyncio.to_thread(staging_root.mkdir, parents=True, exist_ok=True)
    environment = process_environment()
    environment = {
        key: value for key, value in environment.items() if not key.upper().startswith("GIT_")
    }
    environment.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_SYSTEM=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_SSH_COMMAND="ssh -oBatchMode=yes -oStrictHostKeyChecking=yes",
    )
    stop = asyncio.Event()
    executor = NativeExecutor()
    deadline = asyncio.get_running_loop().time() + limits.source_timeout_seconds

    async def discard(stream: StreamName, data: bytes) -> None:
        pass

    with tempfile.TemporaryDirectory(prefix="git-package-", dir=staging_root) as temporary:
        root = Path(temporary)

        def disk_usage() -> int:
            total, count = 0, 0
            pending = [root]
            while pending:
                with os.scandir(pending.pop()) as entries:
                    for entry in entries:
                        count += 1
                        if count > limits.max_files * 4:
                            return limits.max_archive_bytes + 1
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            try:
                                total += entry.stat(follow_symlinks=False).st_size
                            except FileNotFoundError:
                                continue
                        if total > limits.max_archive_bytes:
                            return total
            return total

        async def monitor() -> None:
            while True:
                try:
                    if await asyncio.to_thread(disk_usage) > limits.max_archive_bytes:
                        stop.set()
                        return
                except FileNotFoundError:
                    pass
                await asyncio.sleep(0.1)

        async def git(*args: str, output_limit: int = 1024 * 1024) -> bytes:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0 or stop.is_set():
                raise ServiceError(
                    ErrorCode.CAPACITY_EXCEEDED,
                    "Repository capture exceeded its time or storage limit.",
                    413,
                )
            result = await executor.run(
                [
                    executable,
                    "-c",
                    "core.hooksPath=" + os.devnull,
                    "-c",
                    "core.fsmonitor=false",
                    "-c",
                    "protocol.allow=never",
                    "-c",
                    "protocol.https.allow=always",
                    "-c",
                    "protocol.ssh.allow=always",
                    "-c",
                    "protocol.file.allow=always",
                    "-c",
                    "fetch.fsckObjects=true",
                    "-c",
                    "transfer.fsckObjects=true",
                    *args,
                ],
                root,
                discard,
                timeout_seconds=remaining,
                max_output_bytes=output_limit,
                stop=stop,
                env=environment,
            )
            if result.exit_code != 0 or result.reason != "completed":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "The controlled repository capture failed or exceeded a limit.",
                    503,
                )
            return result.stdout

        watching = asyncio.create_task(monitor())
        try:
            await git("init", "--bare", "--template=", ".")
            await git(
                "fetch",
                "--depth=1",
                "--no-tags",
                "--no-recurse-submodules",
                "--",
                source.url,
                source.ref or "HEAD",
            )
            commit = (
                (await git("rev-parse", "--verify", "FETCH_HEAD^{commit}")).decode("ascii").strip()
            )
            tree = await git("ls-tree", "-r", "-z", commit, output_limit=limits.max_files * 512)
            entries = [entry for entry in tree.split(b"\0") if entry]
            if len(entries) > limits.max_files or any(
                entry.startswith(b"160000 ") for entry in entries
            ):
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "Package repositories cannot contain submodules or exceed the entry limit.",
                    422,
                )
            data = await git(
                "archive", "--format=tar", commit, output_limit=limits.max_archive_bytes
            )
            if await asyncio.to_thread(disk_usage) > limits.max_archive_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "The repository exceeds its storage limit.", 413
                )
            modes: set[str] = set()
            files = await asyncio.to_thread(
                read_archive, data, limits, tar=True, executable_paths=modes
            )
            return CapturedPackage(files, modes, commit)
        finally:
            watching.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watching
