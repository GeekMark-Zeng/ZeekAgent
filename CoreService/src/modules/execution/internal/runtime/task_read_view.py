"""Materialize fixed input and private edits without consulting live workspace contents."""

import difflib
import os
import tempfile
from pathlib import Path
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.task_constraints import ScopeTarget
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.contracts.api.blob_identity import content_digest
from zeekagent.modules.contracts.api.snapshots import SnapshotWriter
from zeekagent.modules.execution.internal.runtime.task_read_scope import scoped_manifest


class TaskReadView:
    """An independent fixed input tree used by workers and isolated commands.

    Private edits stay in this tree. Official workspace integration is a separate,
    ownership-checked operation; refreshing never imports mutable sibling contents.
    """

    def __init__(
        self,
        workspace: ReadOnlyFiles,
        store: SnapshotWriter,
        baseline: FileManifest,
        owned_paths: list[str],
        control: CaptureControl,
        *,
        private_root: Path | None = None,
        materialized_manifest: FileManifest | None = None,
        read_paths: list[ScopeTarget] | None = None,
    ) -> None:
        if read_paths is not None and any(
            not any(target.matches(path) for target in read_paths) for path in owned_paths
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Owned files exceed the task read scope.", 403
            )
        baseline = scoped_manifest(baseline, read_paths)
        self.workspace, self.store, self.baseline = workspace, store, baseline
        self.owned_paths = tuple(owned_paths)
        self._baseline_files = {entry.path: entry for entry in baseline.files}
        self._baseline_content: dict[str, bytes] = {}
        baseline_budget = min(workspace.max_output_bytes, 1024 * 1024)
        self.temporary = (
            tempfile.TemporaryDirectory(prefix="zeek-task-read-") if private_root is None else None
        )
        root = Path(self.temporary.name) if self.temporary is not None else private_root
        assert root is not None
        root.mkdir(parents=True, exist_ok=True)
        self.files = ReadOnlyFiles(
            root,
            max_file_bytes=workspace.max_file_bytes,
            max_output_bytes=workspace.max_output_bytes,
            max_entries=workspace.max_entries,
        )
        try:
            initial = scoped_manifest(materialized_manifest or baseline, read_paths)
            paths = [entry.path for entry in initial.files] + list(initial.directories)
            if len({os.path.normcase(path) for path in paths}) != len(paths):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The snapshot contains aliases unsupported by the task read filesystem.",
                    403,
                )
            for directory in initial.directories:
                control.check()
                self.files.target(directory).mkdir(parents=True, exist_ok=True)
            for entry in initial.files:
                control.check()
                target = self.files.target(entry.path)
                target.parent.mkdir(parents=True, exist_ok=True)
                data = store.blobs.read(entry.digest, entry.byte_length)
                target.write_bytes(data)
                original = self._baseline_files.get(entry.path)
                if (
                    entry.path in self.owned_paths
                    and original is not None
                    and original.digest == entry.digest
                    and len(data) <= baseline_budget
                ):
                    self._baseline_content[entry.path] = data
                    baseline_budget -= len(data)
            control.check()
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self.temporary is not None:
            self.temporary.cleanup()

    def refresh(self, control: CaptureControl) -> None:
        """Validate the private root without reading or copying mutable host files."""
        control.check()
        self.files.target(".")

    def manifest(self, control: CaptureControl) -> FileManifest:
        """Capture exactly the private view, including ignored owned source files."""
        original = self._baseline_files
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
        baseline = self._baseline_files
        changes: list[dict[str, str]] = []
        patches: list[str] = []
        used = 0
        truncated = False
        for path in self.owned_paths:
            if selected != "." and path != selected and not path.startswith(selected + "/"):
                continue
            control.check()
            entry = baseline.get(path)
            target = self.files.target(path)
            exists = target.exists()
            after = self.files.bytes(path, control) if exists else b""
            if (entry is not None) == exists and (
                entry is None or entry.digest == content_digest(after)
            ):
                continue
            changes.append(
                {
                    "path": path,
                    "status": "added" if entry is None else "deleted" if not exists else "modified",
                }
            )
            if name == "git_diff":
                before = self._baseline_content.get(path)
                if before is None:
                    before = (
                        self.store.blobs.read(entry.digest, entry.byte_length) if entry else b""
                    )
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
