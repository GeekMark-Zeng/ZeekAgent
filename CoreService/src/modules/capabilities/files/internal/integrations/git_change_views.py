"""Scoped Git changes through private metadata, with no project or index writes."""

import hashlib
import io
import tempfile
from collections.abc import Callable
from typing import BinaryIO, cast

from zeekagent.domain.change_views import (
    ChangeSpan,
    FileChangePreview,
    GitChangeArea,
    GitChangedFile,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.capabilities.files.api.workspace_capture import identity
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.internal.integrations.git_read_view import (
    GitReadView,
    isolated_view,
    unavailable,
)
from zeekagent.modules.capabilities.files.internal.integrations.git_reads import preview

DIFF_OPTIONS = [
    "--no-ext-diff",
    "--no-textconv",
    "--no-color",
    "--no-renames",
    "--ignore-submodules=all",
]
OpenComparison = Callable[
    [FileChangePreview, BinaryIO, BinaryIO, list[ChangeSpan] | None], FileChangePreview
]


def open_patch(
    stream: BinaryIO,
    meta: FileChangePreview,
    open_text: OpenComparison,
    control: CaptureControl,
) -> FileChangePreview:
    """Full native Git context reconstructs both sides with configured repository semantics."""
    with tempfile.TemporaryFile() as left, tempfile.TemporaryFile() as right:
        hunk = False
        last = b""
        spans: list[ChangeSpan] = []
        old = new = 0
        for line in stream:
            control.check()
            if line.startswith(b"@@ "):
                hunk = True
            elif hunk:
                kind = line[:1]
                if kind == b"\\":
                    for target, signs in ((left, (b"-", b" ")), (right, (b"+", b" "))):
                        if last in signs and target.tell():
                            target.seek(-1, 1)
                            target.truncate()
                else:
                    tag = {b" ": "equal", b"-": "delete", b"+": "insert"}.get(kind)
                    if tag is None:
                        raise unavailable("Git returned an invalid full-context patch.")
                    a, c = old, new
                    if kind == last:
                        _, a, _, c, _ = spans.pop()
                    if kind in (b"-", b" "):
                        left.write(line[1:])
                        old += 1
                    if kind in (b"+", b" "):
                        right.write(line[1:])
                        new += 1
                    spans.append((tag, a, old, c, new))
                    last = kind
        if not hunk:
            return meta.model_copy(update={"omitted_reason": "metadata_only"})
        left.seek(0)
        right.seek(0)
        return open_text(meta, cast(BinaryIO, left), cast(BinaryIO, right), spans)


def changed() -> ServiceError:
    return ServiceError(
        ErrorCode.VERSION_CONFLICT, "Git changes were updated. Refresh the change list.", 409
    )


class GitChangeReader:
    def __init__(
        self, files: ReadOnlyFiles, render: Callable[[str, bytes, bytes], FileChangePreview]
    ) -> None:
        self.files = files
        self.render = render
        self.repository = next(
            (root for root in (files.root, *files.root.parents) if (root / ".git").exists()),
            None,
        )
        self.prefix = (
            files.root.relative_to(self.repository).as_posix()
            if self.repository and files.root != self.repository
            else ""
        )

    def local_path(self, value: bytes) -> str:
        try:
            path = value.decode("utf-8")
        except UnicodeError as error:
            raise unavailable("Git change paths must be UTF-8.") from error
        if self.prefix:
            if not path.startswith(self.prefix + "/"):
                raise unavailable("Git returned a path outside the workspace.")
            path = path[len(self.prefix) + 1 :]
        return path

    def scope(self, path: str | None = None) -> list[str]:
        selected = "/".join(part for part in (self.prefix, path) if part)
        return ["--", "./" + selected if selected else "."]

    def stats(
        self, view: GitReadView, control: CaptureControl, *, staged: bool
    ) -> dict[str, dict[str, int | bool | None]]:
        comparison = ["--cached", *([view.head] if view.head else [])] if staged else []
        raw = view.run(
            ["diff", *DIFF_OPTIONS, "--numstat", "-z", *comparison, *self.scope()], control
        )
        result: dict[str, dict[str, int | bool | None]] = {}
        for value in raw.split(b"\0"):
            if not value:
                continue
            fields = value.split(b"\t", 2)
            if len(fields) != 3:
                raise unavailable("Git returned invalid line counts.")
            added, deleted, path = fields
            binary = added == b"-" or deleted == b"-"
            result[self.local_path(path)] = {
                "added_lines": None if binary else int(added),
                "deleted_lines": None if binary else int(deleted),
                "binary": binary,
            }
        return result

    def listing(
        self, view: GitReadView, control: CaptureControl
    ) -> tuple[list[GitChangedFile], str]:
        raw = view.run(
            [
                "status",
                "--porcelain=v1",
                "-z",
                "--untracked-files=all",
                "--ignored=no",
                "--no-renames",
                "--ignore-submodules=dirty",
                *self.scope(),
            ],
            control,
        )
        staged = self.stats(view, control, staged=True)
        unstaged = self.stats(view, control, staged=False)
        files: list[GitChangedFile] = []
        for value in raw.split(b"\0"):
            if not value:
                continue
            if len(value) < 4 or value[2:3] != b" ":
                raise unavailable("Git returned an invalid status record.")
            status, path = value[:2].decode("ascii"), self.local_path(value[3:])
            if status == "??":
                files.append(GitChangedFile(path=path, area="untracked", status=status))
            elif "U" in status or status in {"AA", "DD"}:
                files.append(GitChangedFile(path=path, area="conflicted", status=status))
            else:
                for column, area, values in ((0, "staged", staged), (1, "unstaged", unstaged)):
                    if status[column] != " ":
                        files.append(
                            GitChangedFile.model_validate(
                                {
                                    "path": path,
                                    "area": area,
                                    "status": status[column],
                                    **values.get(path, {}),
                                }
                            )
                        )
        index = view.directory / "index"
        revision = content_digest(
            {
                "head": view.head,
                "branch": view.branch,
                "status": raw.hex(),
                "prefix": self.prefix,
                "index": hashlib.sha256(index.read_bytes() if index.exists() else b"").hexdigest(),
            }
        )
        order = {"conflicted": 0, "staged": 1, "unstaged": 2, "untracked": 3}
        return sorted(files, key=lambda item: (order[item.area], item.path)), revision

    def overview(
        self, control: CaptureControl
    ) -> tuple[list[GitChangedFile], str, str, str] | None:
        if self.repository is None:
            return None
        self.files.target(".")
        with isolated_view(
            ReadOnlyFiles(self.repository),
            control,
            workspace=True,
            allow_unborn=True,
            preserve_local_settings=True,
        ) as view:
            files, revision = self.listing(view, control)
            result = files, revision, view.head, view.branch
        self.files.target(".")
        return result

    def diff(
        self,
        path: str,
        area: GitChangeArea,
        revision: str | None,
        control: CaptureControl,
        open_text: OpenComparison | None = None,
    ) -> FileChangePreview:
        target = self.files.target(path)
        if self.repository is None:
            raise unavailable("The workspace is not a Git repository.")
        with isolated_view(
            ReadOnlyFiles(self.repository),
            control,
            workspace=True,
            allow_unborn=True,
            preserve_local_settings=True,
        ) as view:
            files, current = self.listing(view, control)
            if revision is not None and revision != current:
                raise changed()
            selected = next(
                (item for item in files if item.path == path and item.area == area), None
            )
            if selected is None:
                raise changed()
            if open_text and area == "untracked":
                with self.files.regular_file(path, control) as source:
                    result = open_text(FileChangePreview(path=path), io.BytesIO(), source, None)
            elif area == "untracked":
                try:
                    result = self.render(path, b"", self.files.bytes(path, control))
                except ServiceError as error:
                    if error.status_code != 413:
                        raise
                    result = FileChangePreview(path=path, omitted_reason="size_limit")
            elif area == "conflicted":
                result = FileChangePreview(path=path, omitted_reason="conflict")
            else:
                before = identity(target.lstat()) if target.exists() else None
                comparison = (
                    ["--cached", *([view.head] if view.head else [])] if area == "staged" else []
                )
                args = [
                    "diff",
                    *DIFF_OPTIONS,
                    "--src-prefix=a/",
                    "--dst-prefix=b/",
                    "--unified=2147483647" if open_text else "--unified=3",
                    *([f"--relative={self.prefix}"] if self.prefix else []),
                    *comparison,
                    *self.scope(path),
                ]
                if open_text:
                    meta = FileChangePreview(
                        path=path,
                        binary=selected.binary,
                        added_lines=selected.added_lines,
                        deleted_lines=selected.deleted_lines,
                    )
                    if selected.binary:
                        result = meta.model_copy(update={"omitted_reason": "binary"})
                    else:
                        with view.output(args, control, None) as output:
                            result = open_patch(output, meta, open_text, control)
                else:
                    raw = view.run(args, control)
                    content, truncated = preview(raw, 256 * 1024)
                    result = FileChangePreview(
                        path=path,
                        diff=content,
                        truncated=truncated,
                        binary=selected.binary,
                        added_lines=selected.added_lines,
                        deleted_lines=selected.deleted_lines,
                        omitted_reason="binary"
                        if selected.binary
                        else None
                        if content
                        else "metadata_only",
                    )
                after = identity(target.lstat()) if target.exists() else None
                if before != after:
                    raise changed()
        self.files.target(".")
        return result
