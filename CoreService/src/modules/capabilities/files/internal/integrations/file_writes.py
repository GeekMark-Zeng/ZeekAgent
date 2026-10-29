"""Prepare immutable file and directory changes for the guarded apply executor."""

from dataclasses import dataclass
from typing import Any

from zeekagent.domain.changes import ChangeFile, FileState
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import new_id
from zeekagent.modules.capabilities.files.api.change_apply_files import (
    apply_item,
    observe,
    preflight,
)
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.files.internal.integrations.encoded_files import (
    decode_file_content,
)
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.internal.integrations.text_edits import apply_text_edits
from zeekagent.modules.contracts.api.blob_identity import content_digest
from zeekagent.modules.contracts.api.snapshots import SnapshotWriter


@dataclass(frozen=True)
class PreparedFileWrite:
    path: str
    changes: list[ChangeFile]
    before: FileState | None
    after: FileState | None
    tree_digest: str | None = None


def change(path: str, before: FileState | None, after: FileState | None) -> ChangeFile:
    return ChangeFile(
        id=new_id("file"),
        path=path,
        kind="add" if before is None else "delete" if after is None else "modify",
        before_hash=before.digest if before else None,
        after_hash=after.digest if after else None,
        before_state=before,
        after_state=after,
    )


class FileWrites:
    def __init__(self, files: ReadOnlyFiles, store: SnapshotWriter) -> None:
        self.files, self.store = files, store

    def prepare(
        self, name: str, args: dict[str, Any], control: CaptureControl
    ) -> PreparedFileWrite:
        control.check()
        if name == "delete_directory":
            return self.prepare_directory(args, control)
        path = args["path"]
        target = self.files.target(path)
        if target == self.files.root:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Select a regular file, not the copy root.", 422
            )
        before = observe(self.files.root, path, self.files.max_file_bytes)
        if before is not None and before.kind != "file":
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "This tool only mutates regular files.", 422
            )
        if (before.digest if before else None) != args.get("expected_digest"):
            create_only = name == "write_file" and args.get("expected_digest") is None
            raise ServiceError(
                ErrorCode.MERGE_CONFLICT,
                "The file already exists; write_file without expected_digest only creates new "
                "files. Use the latest read or successful write receipt digest to overwrite it."
                if create_only
                else "The file differs from expected_digest. Read its current content and digest "
                "before retrying; do not overwrite another change blindly.",
                409,
                details={
                    "reason": "file_already_exists" if create_only else "file_digest_conflict",
                    "file_changed": False,
                },
            )
        if name in {"edit_file", "delete_file"} and before is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "The file does not exist.", 404)
        after = None
        if name != "delete_file":
            content = args.get("content", "")
            if name == "edit_file":
                try:
                    original = self.files.bytes(path, control)
                    if before is None or content_digest(original) != before.digest:
                        raise ServiceError(
                            ErrorCode.MERGE_CONFLICT,
                            "The file changed while preparing the edit.",
                            409,
                        )
                    content = original.decode("utf-8")
                except UnicodeDecodeError:
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST, "Editing requires UTF-8 text.", 422
                    ) from None
                content = apply_text_edits(content, args, self.files.max_file_bytes, control.check)
            if name == "write_file" and args.get("source_path") is not None:
                data = self.files.bytes(args["source_path"], control)
                if content_digest(data) != args.get("source_digest"):
                    raise ServiceError(
                        ErrorCode.MERGE_CONFLICT,
                        "The source differs from source_digest. Read the current source and "
                        "digest before copying; the destination was not changed.",
                        409,
                        details={"reason": "source_digest_conflict", "file_changed": False},
                    )
            else:
                data = decode_file_content(
                    content,
                    args.get("encoding", "utf-8") if name == "write_file" else "utf-8",
                    self.files.max_file_bytes,
                )
            entry = self.store.put_file(path, data, executable=bool(before and before.executable))
            after = FileState(
                kind="file",
                digest=entry.digest,
                byte_length=entry.byte_length,
                executable=entry.executable,
            )
        parents = []
        if name == "write_file":
            parts = path.split("/")
            for index in range(1, len(parts)):
                parent = "/".join(parts[:index])
                current = observe(self.files.root, parent, self.files.max_file_bytes)
                if current is None:
                    parents.append(change(parent, None, FileState(kind="directory")))
                elif current.kind != "directory":
                    raise ServiceError(
                        ErrorCode.MERGE_CONFLICT, "A parent path is not a directory.", 409
                    )
        return PreparedFileWrite(path, [*parents, change(path, before, after)], before, after)

    def check(self, prepared: PreparedFileWrite, control: CaptureControl) -> None:
        control.check()
        self.files.target(prepared.path)
        if prepared.tree_digest is not None:
            self.prepare_directory(
                {"path": prepared.path, "expected_digest": prepared.tree_digest}, control
            )
        if preflight(self.files.root, prepared.changes, self.files.max_file_bytes):
            raise ServiceError(
                ErrorCode.MERGE_CONFLICT, "The file or its parents changed before dispatch.", 409
            )

    def apply(self, prepared: PreparedFileWrite, control: CaptureControl) -> None:
        for item in prepared.changes:
            self.files.target(item.path)
            apply_item(
                self.files.root,
                {"device": self.files.root_identity[0], "inode": self.files.root_identity[1]},
                item,
                self.store.blobs,
                control,
            )

    def prepare_directory(self, args: dict[str, Any], control: CaptureControl) -> PreparedFileWrite:
        path = args["path"]
        target = self.files.target(path)
        if target == self.files.root or not target.is_dir():
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Select an existing child directory; the working copy root cannot be deleted.",
                422,
            )
        pending = [path]
        changes = []
        while pending:
            directory = pending.pop()
            control.check()
            changes.append(change(directory, FileState(kind="directory"), None))
            for child, kind in self.files.entries(directory, control, include_reserved=True):
                if kind == "directory":
                    pending.append(child)
                elif kind == "file":
                    before = observe(self.files.root, child, self.files.max_file_bytes)
                    if before is None or before.kind != "file":
                        raise ServiceError(
                            ErrorCode.MERGE_CONFLICT,
                            "The directory changed during preparation.",
                            409,
                        )
                    changes.append(change(child, before, None))
                else:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "Directory deletion cannot include links, special files, or Git metadata.",
                        403,
                    )
                if len(changes) + len(pending) > self.files.max_entries:
                    raise ServiceError(
                        ErrorCode.CAPACITY_EXCEEDED,
                        "Directory deletion exceeded the entry limit.",
                        413,
                    )
        from zeekagent.domain.serialization import content_digest as digest

        tree_digest = digest(
            [
                {"path": item.path, "state": item.before_state.model_dump(mode="json")}
                for item in sorted(changes, key=lambda item: item.path)
                if item.before_state is not None
            ]
        )
        if args.get("expected_digest") is not None and args["expected_digest"] != tree_digest:
            raise ServiceError(
                ErrorCode.MERGE_CONFLICT,
                "The directory contents changed from the expected digest.",
                409,
            )
        changes.sort(key=lambda item: (item.path.count("/"), item.path), reverse=True)
        return PreparedFileWrite(path, changes, FileState(kind="directory"), None, tree_digest)
