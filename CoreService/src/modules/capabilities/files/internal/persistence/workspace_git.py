"""Noninteractive Git inspection without hooks, checkout filters, or inherited routing."""

import os
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.processes.api.process_flags import creation_flags


@dataclass(frozen=True)
class Repository:
    kind: Literal["worktree", "snapshot"]
    head: str | None = None
    diagnostic: str | None = None
    candidates: frozenset[str] | None = None

    def snapshot_head(self, base_head: str | None) -> str | None:
        # A selected subtree has a file manifest. Its parent's live HEAD is provenance,
        # whereas the copy's fixed baseline keeps existing run and preview IDs reproducible.
        return base_head if self.diagnostic == "git_subdirectory_snapshot" else self.head


class CaptureControl:
    def __init__(self, timeout: float) -> None:
        self.stop = threading.Event()
        self.deadline = time.monotonic() + timeout

    def check(self) -> None:
        if self.stop.is_set():
            raise InterruptedError("Working copy preparation was cancelled.")
        if time.monotonic() >= self.deadline:
            raise TimeoutError("Working copy preparation exceeded its deadline.")


def git(
    root: Path,
    args: list[str],
    control: CaptureControl,
    *,
    required: bool = True,
    max_bytes: int = 32 * 1024 * 1024,
    input_data: bytes | None = None,
    extra_environment: dict[str, str] | None = None,
) -> bytes:
    executable = shutil.which("git")
    if executable is None:
        raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Git is unavailable.", 503)
    return _invoke(
        executable,
        root,
        args,
        control,
        required=required,
        max_bytes=max_bytes,
        input_data=input_data,
        extra_environment=extra_environment,
    )


def _invoke(
    executable: str,
    root: Path,
    args: list[str],
    control: CaptureControl,
    *,
    required: bool = True,
    max_bytes: int = 32 * 1024 * 1024,
    input_data: bytes | None = None,
    extra_environment: dict[str, str] | None = None,
) -> bytes:
    control.check()
    environment = {
        key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")
    }
    environment.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1")
    environment.update(extra_environment or {})
    # Output goes to temporary files so process pipes cannot deadlock or allocate unbounded RAM.
    with (
        tempfile.TemporaryFile() as output,
        tempfile.TemporaryFile() as errors,
        tempfile.TemporaryFile() if input_data is not None else nullcontext() as input_file,
    ):
        if input_data is not None and input_file is not None:
            input_file.write(input_data)
            input_file.seek(0)
        process = subprocess.Popen(
            [
                executable,
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=/dev/null",
                "-C",
                str(root),
                *args,
            ],
            stdin=input_file if input_file is not None else subprocess.DEVNULL,
            stdout=output,
            stderr=errors,
            env=environment,
            creationflags=creation_flags(),
        )
        try:
            while process.poll() is None:
                control.check()
                if (
                    os.fstat(output.fileno()).st_size + os.fstat(errors.fileno()).st_size
                    > max_bytes
                ):
                    raise ServiceError(
                        ErrorCode.CAPACITY_EXCEEDED, "Git output exceeded its limit.", 413
                    )
                if os.name == "nt":
                    # A process handle wakes on exit. Keep the cancellation polling bound.
                    with suppress(subprocess.TimeoutExpired):
                        process.wait(timeout=0.02)
                else:
                    control.stop.wait(0.02)
            control.check()
            output.seek(0)
            size = min(max_bytes, os.fstat(output.fileno()).st_size)
            data = output.read(size + 1)
            if len(data) > size:
                raise ServiceError(
                    ErrorCode.CAPACITY_EXCEEDED, "Git output exceeded its limit.", 413
                )
            if process.returncode and required:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "The controlled Git command failed.", 503
                )
            return data if process.returncode == 0 else b""
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()


def _may_have_repository(root: Path) -> bool:
    """Only skip discovery for a definitely plain path. Never cache absence across captures."""
    try:
        resolved = root.resolve(strict=True)
        for directory in (resolved, *resolved.parents):
            for marker in (".git", "HEAD"):
                try:
                    (directory / marker).lstat()
                except FileNotFoundError:
                    continue
                # Includes worktree pointer files, links and bare repositories.
                return True
    except (OSError, RuntimeError):
        return True
    return False


def is_worktree(root: Path) -> bool:
    """Registration is a hint. Actual capture verifies repository state again."""
    if not _may_have_repository(root):
        return False
    try:
        result = git(
            root, ["rev-parse", "--is-inside-work-tree"], CaptureControl(5), required=False
        )
    except (OSError, ServiceError):
        return False
    return result.strip() == b"true"


def inspect_repository(root: Path, control: CaptureControl, *, expected_git: bool) -> Repository:
    control.check()
    if not expected_git and not _may_have_repository(root):
        return Repository("snapshot")
    executable = shutil.which("git")
    if executable is None:
        if expected_git:
            raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Git is unavailable.", 503)
        return Repository("snapshot")
    # Git emits the worktree flag, the relative path to its root (empty at the
    # root), and the commit if HEAD exists. No user-supplied path needs parsing.
    location = _invoke(
        executable,
        root,
        ["rev-parse", "--is-inside-work-tree", "--show-cdup", "--revs-only", "HEAD"],
        control,
        required=False,
    ).splitlines()
    if len(location) < 2 or location[0] != b"true":
        if expected_git or (root / ".git").exists():
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The Git repository is unavailable.", 503
            )
        return Repository("snapshot")
    if location[1]:
        # The selected directory is the snapshot boundary. An ancestor repository's
        # ignored-directory rule must not silently turn this explicit workspace into an empty tree.
        parent_head = location[2].decode("ascii") if len(location) > 2 else None
        return Repository("snapshot", parent_head, "git_subdirectory_snapshot")
    sparse = _invoke(
        executable, root, ["config", "--bool", "core.sparseCheckout"], control, required=False
    ).strip()
    entries = _invoke(executable, root, ["ls-files", "--stage", "-z"], control).split(b"\0")
    if sparse == b"true" or any(entry.startswith(b"160000 ") for entry in entries if entry):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Sparse checkouts and submodules are not supported in V1 copies.",
            422,
        )
    if any(entry.split(b"\t", 1)[0].rsplit(b" ", 1)[-1] != b"0" for entry in entries if entry):
        raise ServiceError(ErrorCode.MERGE_CONFLICT, "Resolve the Git index conflicts first.", 409)
    candidates = frozenset(
        os.fsdecode(path)
        for path in _invoke(
            executable,
            root,
            ["ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            control,
        ).split(b"\0")
        if path
    )
    if candidates:
        attributes = _invoke(
            executable,
            root,
            ["check-attr", "-z", "--stdin", "filter"],
            control,
            input_data=b"".join(os.fsencode(path) + b"\0" for path in candidates),
        )
        if b"lfs" in attributes.split(b"\0")[2::3]:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Git LFS is not supported in V1 copies.", 422
            )
    head = _invoke(
        executable, root, ["rev-parse", "--verify", "HEAD"], control, required=False
    ).strip()
    if not head:
        return Repository("snapshot", diagnostic="git_unborn_snapshot", candidates=candidates)
    return Repository("worktree", head.decode("ascii"), candidates=candidates)
