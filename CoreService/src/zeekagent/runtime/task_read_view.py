"""Materialize immutable task input with only the owning task's live overlay."""

import difflib
import os
import tempfile
from pathlib import Path
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.persistence.file_ownership import exact_path
from zeekagent.persistence.file_snapshots import SnapshotContentStore
from zeekagent.persistence.workspace_git import CaptureControl


class TaskReadView:
    """A private input tree with an optional exclusive live-file overlay.

    The workspace remains the mutation target. Reads, enumeration, search and diffs
    operate on this tree so sibling writes cannot leak through filesystem discovery.
    Snapshot commands use a separate instance with no live overlay and dispose of
    it after execution; only their checked publication path can update the workspace.
    """

    def __init__(
        self,
        workspace: ReadOnlyFiles,
        store: SnapshotContentStore,
        baseline: FileManifest,
        owned_paths: list[str],
        control: CaptureControl,
    ) -> None:
        self.workspace, self.store, self.baseline = workspace, store, baseline
        self.owned_paths = tuple(owned_paths)
        self.temporary = tempfile.TemporaryDirectory(prefix="zeek-task-read-")
        root = Path(self.temporary.name)
        self.files = ReadOnlyFiles(
            root,
            max_file_bytes=workspace.max_file_bytes,
            max_output_bytes=workspace.max_output_bytes,
            max_entries=workspace.max_entries,
        )
        try:
            paths = [entry.path for entry in baseline.files] + list(baseline.directories)
            if len({os.path.normcase(path) for path in paths}) != len(paths):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The snapshot contains aliases unsupported by the task read filesystem.",
                    403,
                )
            for directory in baseline.directories:
                control.check()
                self.files.target(directory).mkdir(parents=True, exist_ok=True)
            for entry in baseline.files:
                control.check()
                target = self.files.target(entry.path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(store.blobs.read(entry.digest, entry.byte_length))
            self.refresh(control)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self.temporary.cleanup()

    def refresh(self, control: CaptureControl) -> None:
        """Refresh exclusive files under the same lock that guards mutations."""
        for path in self.owned_paths:
            control.check()
            exact_path(self.workspace.root, path)
            live = self.workspace.target(path)
            target = self.files.target(path)
            if live.exists():
                data = self.workspace.bytes(path, control)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            elif target.exists():
                target.unlink()

    def manifest(self, control: CaptureControl) -> FileManifest:
        """Capture exactly the private view, including ignored owned source files."""
        original = {entry.path: entry for entry in self.baseline.files}
        files = []
        directories = set(self.baseline.directories)
        for path in sorted(original.keys() | set(self.owned_paths)):
            control.check()
            if not self.files.target(path).exists():
                continue
            files.append(
                self.store.put_file(
                    path,
                    self.files.bytes(path, control),
                    executable=original[path].executable if path in original else False,
                )
            )
            parts = path.split("/")
            directories.update("/".join(parts[:index]) for index in range(1, len(parts)))
        return FileManifest(files=tuple(files), directories=tuple(sorted(directories)))

    def git_read(
        self, name: str, arguments: dict[str, Any], control: CaptureControl
    ) -> dict[str, Any]:
        """Report task-local changes without consulting the mutable Git index."""
        if name == "git_log" or arguments.get("comparison", "head") == "staged":
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Live Git history and index reads are unavailable in an isolated task view.",
                403,
            )
        selected = arguments.get("path", ".")
        self.files.target(selected)
        baseline = {entry.path: entry for entry in self.baseline.files}
        changes: list[dict[str, str]] = []
        patches: list[str] = []
        used = 0
        truncated = False
        for path in self.owned_paths:
            if selected != "." and path != selected and not path.startswith(selected + "/"):
                continue
            control.check()
            entry = baseline.get(path)
            before = self.store.blobs.read(entry.digest, entry.byte_length) if entry else b""
            target = self.files.target(path)
            after = self.files.bytes(path, control) if target.exists() else b""
            if before == after and (entry is not None) == target.exists():
                continue
            changes.append(
                {
                    "path": path,
                    "status": "added"
                    if entry is None
                    else "deleted"
                    if not target.exists()
                    else "modified",
                }
            )
            if name == "git_diff":
                patch = "".join(
                    difflib.unified_diff(
                        before.decode("utf-8", errors="replace").splitlines(keepends=True),
                        after.decode("utf-8", errors="replace").splitlines(keepends=True),
                        fromfile="baseline/" + path,
                        tofile="task/" + path,
                        n=arguments.get("context_lines", 3),
                    )
                )
                if used + len(patch.encode("utf-8")) > self.files.max_output_bytes:
                    truncated = True
                    break
                patches.append(patch)
                used += len(patch.encode("utf-8"))
        return {
            "comparison": "task_baseline",
            "changes": changes[: arguments.get("limit", 200)],
            "diff": "".join(patches),
            "truncated": truncated or len(changes) > arguments.get("limit", 200),
        }
