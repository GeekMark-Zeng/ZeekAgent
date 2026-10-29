"""Observe registered directory metadata without reading file contents or authorizing effects."""

import asyncio
from collections.abc import AsyncGenerator
from pathlib import Path

from watchfiles import Change, awatch

from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.internal.integrations.git_read_view import (
    metadata_bytes,
    unavailable,
)


class WorkspaceFileWatch:
    def __init__(self, root: Path) -> None:
        self.files = ReadOnlyFiles(root)
        self.metadata: list[Path] = []
        repository = next((p for p in (root, *root.parents) if (p / ".git").exists()), None)
        if repository is not None:
            git = repository / ".git"
            if git.is_dir():
                metadata_bytes(git / "HEAD", 1024)
                self.metadata.append(git)
            else:
                pointer = metadata_bytes(git, 4096)
                if not pointer.startswith(b"gitdir: "):
                    raise unavailable("The Git directory pointer is invalid.")
                directory = Path(pointer[8:].decode().strip())
                directory = directory if directory.is_absolute() else repository / directory
                backlink = Path(metadata_bytes(directory / "gitdir", 4096).decode().strip())
                if backlink.absolute() != git.absolute():
                    raise unavailable("The Git directory backlink changed.")
                common = directory / metadata_bytes(directory / "commondir", 4096).decode().strip()
                metadata_bytes(common / "config", 1024 * 1024)
                self.metadata.extend((directory.resolve(), common.resolve()))
        self.paths = [self.files.root]
        for path in self.metadata:
            if not any(path.is_relative_to(other) for other in self.paths):
                self.paths.append(path)

    def accepts(self, change: Change, value: str) -> bool:
        path = Path(value)
        try:
            marker = self.files.root / ".git"
            if path == marker:
                return True
            for root in (*self.metadata, marker):
                if path.is_relative_to(root):
                    relative = path.relative_to(root).as_posix()
                    return relative in {
                        "HEAD",
                        "index",
                        "packed-refs",
                        "config",
                        "info/exclude",
                    } or (relative.startswith("refs/") and not relative.endswith(".lock"))
            relative = path.relative_to(self.files.root).as_posix()
            self.files.target(relative)
            return change != Change.modified or not path.is_dir()
        except (OSError, ValueError, ServiceError):
            return False

    async def batches(self, stop: asyncio.Event) -> AsyncGenerator[bool, None]:
        async for changes in awatch(
            *self.paths,
            watch_filter=self.accepts,
            stop_event=stop,
            debounce=300,
            step=75,
            rust_timeout=500,
            yield_on_timeout=True,
            force_polling=False,
            debug=False,
            ignore_permission_denied=False,
        ):
            self.files.target(".")
            yield bool(changes)
            if any(Path(path) == self.files.root / ".git" for _, path in changes):
                # Reconnect to validate and observe newly selected Git metadata.
                return
