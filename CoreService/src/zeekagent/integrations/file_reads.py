"""Bounded regular-file reads and discovery inside one trusted local copy."""

import os
import stat
from pathlib import Path, PureWindowsPath
from typing import Any

from pathspec import GitIgnoreSpec

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.persistence.blobs import content_digest
from zeekagent.persistence.workspace_capture import identity
from zeekagent.persistence.workspace_git import CaptureControl


def denied(message: str) -> ServiceError:
    return ServiceError(ErrorCode.PERMISSION_DENIED, message, 403)


class ReadOnlyFiles:
    """Link rejection and identity checks are safeguards, not an OS sandbox."""

    def __init__(
        self,
        root: Path,
        *,
        max_file_bytes: int = 4 * 1024 * 1024,
        max_output_bytes: int = 64 * 1024,
        max_entries: int = 100_000,
    ) -> None:
        self.root = root.absolute()
        value = self.root.lstat()
        self.root_identity = (value.st_dev, value.st_ino)
        self.max_file_bytes = max_file_bytes
        self.max_output_bytes = max_output_bytes
        self.max_entries = max_entries
        self.target(".")

    def target(self, path: str) -> Path:
        if path != ".":
            try:
                validate_snapshot_path(path)
                if any(
                    part.endswith((".", " ")) or PureWindowsPath(part).is_reserved()
                    for part in path.split("/")
                ):
                    raise ValueError("Windows path aliases are not supported.")
            except ValueError:
                raise denied(
                    "Use a relative copy path without traversal or Git metadata."
                ) from None
        root_stat = self.root.lstat()
        if (root_stat.st_dev, root_stat.st_ino) != self.root_identity:
            raise denied("The working copy root changed during this invocation.")
        target = self.root if path == "." else self.root / path
        for current in (target, *target.parents):
            if current.is_symlink() or current.is_junction():
                raise denied("File tools do not follow symbolic links or junctions.")
            if current == self.root:
                break
        if not target.resolve().is_relative_to(self.root.resolve()):
            raise denied("The path exceeds the working copy boundary.")
        return target

    def bytes(self, path: str, control: CaptureControl) -> bytes:
        control.check()
        target = self.target(path)
        prior = target.lstat()
        if not stat.S_ISREG(prior.st_mode):
            raise denied("Only regular files can be read.")
        if prior.st_size > self.max_file_bytes:
            raise ServiceError(ErrorCode.CAPACITY_EXCEEDED, "The file exceeds the read limit.", 413)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(target, flags), "rb") as source:
            if identity(os.fstat(source.fileno()))[:5] != identity(prior)[:5]:
                raise denied("The file changed before it could be read.")
            data = source.read(self.max_file_bytes + 1)
            control.check()
            if (
                len(data) != prior.st_size
                or identity(os.fstat(source.fileno()))[:5] != identity(prior)[:5]
            ):
                raise denied("The file changed while it was being read.")
        if identity(self.target(path).lstat()) != identity(prior):
            raise denied("The file changed while it was being read.")
        return data

    def read_file(
        self, path: str, start_line: int, max_lines: int, control: CaptureControl
    ) -> dict[str, Any]:
        data = self.bytes(path, control)
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The file is not UTF-8 text.", 422
            ) from None
        if "\x00" in text:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "The file contains binary content.", 422)
        lines = text.splitlines(keepends=True)
        selected: list[str] = []
        size = 0
        for line in lines[start_line - 1 : start_line - 1 + max_lines]:
            size += len(line.encode("utf-8"))
            if size > self.max_output_bytes:
                if not selected:
                    raise ServiceError(
                        ErrorCode.CAPACITY_EXCEEDED, "One line exceeds the output limit.", 413
                    )
                break
            selected.append(line)
        next_line = start_line + len(selected)
        return {
            "path": path,
            "digest": content_digest(data),
            "text": "".join(selected),
            "start_line": start_line,
            "total_lines": len(lines),
            "next_line": next_line if next_line <= len(lines) else None,
        }

    def entries(self, path: str, control: CaptureControl) -> list[tuple[str, str]]:
        control.check()
        directory = self.target(path)
        if not directory.is_dir():
            raise ServiceError(ErrorCode.INVALID_REQUEST, "The path is not a directory.", 422)
        result: list[tuple[str, str]] = []
        with os.scandir(directory) as entries:
            for entry in entries:
                control.check()
                if entry.name.casefold() == ".git":
                    continue
                if len(result) >= self.max_entries:
                    raise ServiceError(
                        ErrorCode.CAPACITY_EXCEEDED, "Directory discovery exceeded its limit.", 413
                    )
                child = Path(entry.path)
                kind = "unsupported"
                if child.is_symlink() or child.is_junction():
                    kind = "link"
                else:
                    mode = child.lstat().st_mode
                    if stat.S_ISDIR(mode):
                        kind = "directory"
                    elif stat.S_ISREG(mode):
                        kind = "file"
                result.append((child.relative_to(self.root).as_posix(), kind))
        self.target(path)
        return sorted(result)

    def list_directory(self, path: str, limit: int, control: CaptureControl) -> dict[str, Any]:
        entries = self.entries(path, control)
        return {
            "path": path,
            "entries": [{"path": name, "kind": kind} for name, kind in entries[:limit]],
            "truncated": len(entries) > limit,
        }

    def search_files(self, pattern: str, limit: int, control: CaptureControl) -> dict[str, Any]:
        matcher = GitIgnoreSpec.from_lines([pattern])
        stack: list[tuple[str, list[tuple[str, GitIgnoreSpec]]]] = [(".", [])]
        matches: list[str] = []
        visited = 0
        ignore_bytes = 0
        while stack:
            path, inherited = stack.pop()
            prefix = "" if path == "." else path + "/"
            if len(Path(path).parts) > 64:
                raise ServiceError(ErrorCode.CAPACITY_EXCEEDED, "Directory depth exceeded.", 413)
            rules = list(inherited)
            ignore = prefix + ".gitignore"
            if (self.root / ignore).exists() or (self.root / ignore).is_symlink():
                raw = self.bytes(ignore, control)
                ignore_bytes += len(raw)
                if ignore_bytes > self.max_file_bytes:
                    raise ServiceError(ErrorCode.CAPACITY_EXCEEDED, "Ignore rules exceeded.", 413)
                rules.append(
                    (prefix, GitIgnoreSpec.from_lines(raw.decode("utf-8-sig").splitlines()))
                )
            children = []
            for name, kind in self.entries(path, control):
                visited += 1
                if visited > self.max_entries:
                    raise ServiceError(
                        ErrorCode.CAPACITY_EXCEEDED, "Search entry limit exceeded.", 413
                    )
                if kind not in {"file", "directory"}:
                    continue
                key = name + "/" if kind == "directory" else name
                ignored = False
                for base, spec in rules:
                    decision = spec.check_file(key[len(base) :]).include
                    if decision is not None:
                        ignored = decision
                if ignored:
                    continue
                if kind == "directory":
                    children.append((name, rules))
                elif matcher.match_file(name):
                    matches.append(name)
                    if len(matches) > limit:
                        return {"paths": matches[:limit], "truncated": True}
            stack.extend(reversed(children))
        return {"paths": matches, "truncated": False}
