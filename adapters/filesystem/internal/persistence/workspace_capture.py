"""Bounded stable capture of regular files without following filesystem links."""

import os
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pathspec import GitIgnoreSpec

from zeekagent.adapters.filesystem.internal.persistence.workspace_git import (
    CaptureControl,
    Repository,
    inspect_repository,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob, SnapshotFile, validate_snapshot_path
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.working_copies import WorkingCopySettings
from zeekagent.ports.api.blob_identity import content_digest
from zeekagent.ports.api.snapshots import SnapshotWriter

DEFAULT_EXCLUDE = (
    "/.zeek/.config-*.tmp",
    "node_modules/",
    ".venv/",
    "venv/",
    "__pycache__/",
    ".pytest_cache/",
    ".mypy_cache/",
    ".ruff_cache/",
    ".uv-cache/",
    ".cache/",
    ".env",
    ".env.*",
    "!.env.example",
    "!.env.sample",
    ".ssh/",
    ".aws/",
    ".azure/",
    ".gnupg/",
    "id_rsa*",
    "id_ed25519*",
    "*.key",
    "*.p12",
    "*.pfx",
    "credentials.json",
    "credentials.yaml",
)


@dataclass(frozen=True)
class CapturedTree:
    manifest: SnapshotBlob
    repository: Repository
    captured_at: datetime


def identity(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


class StableCapture:
    def __init__(
        self,
        store: SnapshotWriter,
        settings: WorkingCopySettings,
        control: CaptureControl,
        project_exclude: list[str] | None = None,
        include_empty_directories: bool = False,
        force_include: tuple[str, ...] = (),
    ) -> None:
        self.store = store
        self.settings = settings
        self.control = control
        self.include_empty_directories = include_empty_directories
        self.defaults = GitIgnoreSpec.from_lines(DEFAULT_EXCLUDE)
        self.excludes = GitIgnoreSpec.from_lines(settings.exclude + (project_exclude or []))
        self.forced = frozenset(validate_snapshot_path(path) for path in force_include)
        self.includes = frozenset(settings.include) | self.forced

    def excluded(self, path: str, directory: bool) -> bool:
        if any(part.casefold() == ".git" for part in path.split("/")):
            return True
        if path in self.forced or (
            directory and any(value.startswith(path + "/") for value in self.forced)
        ):
            return False
        key = path + "/" if directory else path
        if self.excludes.match_file(key):
            return True
        if not directory and path in self.includes:
            return False
        if directory and any(value.startswith(path + "/") for value in self.includes):
            return False
        return bool(self.defaults.match_file(key))

    def inventory(self, root: Path, repository: Repository) -> dict[str, tuple[int, ...]]:
        result: dict[str, tuple[int, ...]] = {"": identity(root.lstat())}
        candidate_dirs = {
            "/".join(path.split("/")[:index])
            for path in (repository.candidates or frozenset()) | self.includes
            for index in range(1, len(path.split("/")))
        }
        file_count = 0
        stack: list[tuple[Path, str, list[tuple[str, GitIgnoreSpec]]]] = [(root, "", [])]
        while stack:
            self.control.check()
            directory, prefix, inherited = stack.pop()
            if directory.is_symlink() or directory.is_junction():
                self.unsupported(prefix)
            rules = list(inherited)
            ignore_file = directory / ".gitignore"
            if (
                repository.candidates is None or self.include_empty_directories
            ) and ignore_file.exists():
                if ignore_file.is_symlink() or ignore_file.is_junction():
                    self.unsupported(prefix + ".gitignore")
                with ignore_file.open("rb") as source:
                    raw = source.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    self.capacity(prefix + ".gitignore")
                patterns = raw.decode("utf-8-sig", errors="surrogateescape").splitlines()
                rules.append((prefix, GitIgnoreSpec.from_lines(patterns)))
            with os.scandir(directory) as entries:
                for entry in entries:
                    self.control.check()
                    path = prefix + entry.name
                    is_directory = entry.is_dir(follow_symlinks=False)
                    if self.excluded(path, is_directory):
                        continue
                    if entry.name.casefold() == ".git":
                        continue
                    if repository.candidates is None and path not in self.includes:
                        ignored: bool | None = None
                        for base, spec in rules:
                            decision = spec.check_file(
                                path[len(base) :] + ("/" if is_directory else "")
                            )
                            if decision.include is not None:
                                ignored = decision.include
                        if ignored and not (
                            is_directory and any(p.startswith(path + "/") for p in self.includes)
                        ):
                            continue
                    elif (
                        not is_directory
                        and path not in (repository.candidates or ())
                        and path not in self.includes
                    ):
                        continue
                    if is_directory and repository.candidates is not None:
                        if path not in candidate_dirs:
                            if not self.include_empty_directories:
                                continue
                            ignored = None
                            for base, spec in rules:
                                decision = spec.check_file(path[len(base) :] + "/")
                                if decision.include is not None:
                                    ignored = decision.include
                            if ignored:
                                continue
                    target = Path(entry.path)
                    if entry.is_symlink() or target.is_junction():
                        self.unsupported(path)
                    info = target.lstat()
                    if stat.S_ISDIR(info.st_mode):
                        if (target / ".git").exists() or (target / ".git").is_symlink():
                            self.unsupported(
                                path, "Nested repositories are not supported in V1 copies."
                            )
                        stack.append((target, path + "/", rules))
                    elif not stat.S_ISREG(info.st_mode):
                        self.unsupported(path)
                    if stat.S_ISREG(info.st_mode):
                        file_count += 1
                        if file_count > self.settings.max_files:
                            self.capacity(path)
                    result[path] = identity(info)
        return result

    def _read_regular(self, root: Path, path: str, observed: tuple[int, ...]) -> bytes:
        self.control.check()
        target = root / path
        for parent in (target, *target.parents):
            if parent.is_symlink() or parent.is_junction():
                raise FileNotFoundError("A file path changed during capture.")
            if parent == root:
                break
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(target, flags), "rb") as source:
            if identity(os.fstat(source.fileno()))[:5] != observed[:5]:
                raise FileNotFoundError("A file changed during capture.")
            # The checked size plus one byte detects growth without reserving
            # the entire file limit for every small file in parallel captures.
            data = source.read(observed[3] + 1)
            if identity(os.fstat(source.fileno()))[:5] != observed[:5] or len(data) != observed[3]:
                raise FileNotFoundError("A file changed during capture.")
        return data

    def capture(
        self, root: Path, expected_identity: dict[str, int], *, expected_git: bool
    ) -> CapturedTree:
        for _ in range(self.settings.capture_attempts):
            self.control.check()
            initial = root.lstat()
            if (
                root.is_symlink()
                or root.is_junction()
                or not stat.S_ISDIR(initial.st_mode)
                or initial.st_dev != expected_identity["device"]
                or initial.st_ino != expected_identity["inode"]
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The workspace root identity changed.", 409
                )
            repository = inspect_repository(root, self.control, expected_git=expected_git)
            try:
                before = self.inventory(root, repository)
                files: list[SnapshotFile] = []
                directories: list[str] = []
                total = 0
                for path, observed in sorted(before.items()):
                    self.control.check()
                    if not path:
                        continue
                    if stat.S_ISDIR(observed[2]):
                        directories.append(path)
                        continue
                    total += observed[3]
                    if (
                        observed[3] > self.settings.max_file_bytes
                        or total > self.settings.max_total_bytes
                        or len(files) >= self.settings.max_files
                    ):
                        self.capacity(path)
                    data = self._read_regular(root, path, observed)
                    files.append(
                        self.store.put_file(path, data, executable=bool(observed[2] & 0o111))
                    )
                    del data
                after_repository = inspect_repository(root, self.control, expected_git=expected_git)
                if repository != after_repository or before != self.inventory(
                    root, after_repository
                ):
                    continue
                # Identical timestamps do not imply identical bytes, particularly on Windows.
                # Check the sealed contents again after all writes, within the original limits.
                if any(
                    content_digest(self._read_regular(root, entry.path, before[entry.path]))
                    != entry.digest
                    for entry in files
                ):
                    continue
                return CapturedTree(
                    self.store.publish(files, directories=directories), repository, utc_now()
                )
            except FileNotFoundError:
                continue
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The workspace kept changing; retry preparation after edits settle.",
            409,
        )

    @staticmethod
    def capacity(path: str) -> None:
        raise ServiceError(
            ErrorCode.CAPACITY_EXCEEDED,
            "The workspace exceeds its capture limits.",
            413,
            details={"path": path},
        )

    @staticmethod
    def unsupported(
        path: str, message: str = "Only regular files and directories can be captured."
    ) -> None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, message, 422, details={"path": path})
