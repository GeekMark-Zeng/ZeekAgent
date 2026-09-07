"""Own an isolated Git configuration and index while sharing immutable objects."""

import json
import os
import re
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.integrations.process_flags import creation_flags
from zeekagent.persistence.workspace_capture import identity
from zeekagent.persistence.workspace_git import CaptureControl

MAX_OUTPUT_BYTES = 4 * 1024 * 1024


def unavailable(message: str) -> ServiceError:
    return ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, message, 503)


def metadata_bytes(path: Path, limit: int) -> bytes:
    for part in (path, *path.parents):
        if part.is_symlink() or part.is_junction():
            raise unavailable("Git metadata must not traverse links or junctions.")
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
        raise unavailable("Git metadata is not a bounded regular file.")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as source:
        if identity(os.fstat(source.fileno()))[:5] != identity(before)[:5]:
            raise unavailable("Git metadata changed before reading.")
        data = source.read(limit + 1)
        if (
            len(data) != before.st_size
            or identity(os.fstat(source.fileno()))[:5] != identity(before)[:5]
        ):
            raise unavailable("Git metadata changed during reading.")
    if identity(path.lstat()) != identity(before):
        raise unavailable("Git metadata changed during reading.")
    return data


def resolve_git(control: CaptureControl) -> Path:
    name = "git.exe" if os.name == "nt" else "git"
    for value in os.get_exec_path():
        control.check()
        directory = Path(value.strip('"') if os.name == "nt" else value)
        if not directory.is_absolute():
            continue
        candidate = directory / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.resolve()
    raise unavailable("Git is unavailable in the absolute PATH directories.")


@dataclass(frozen=True)
class GitReadView:
    root: Path
    directory: Path
    head: str
    environment: dict[str, str]
    binary: Path

    def run(self, args: list[str], control: CaptureControl) -> bytes:
        control.check()
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(
                [str(self.binary), "--no-pager", "--literal-pathspecs", *args],
                cwd=self.root,
                env=self.environment,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=errors,
                creationflags=creation_flags(),
            )
            try:
                while process.poll() is None:
                    control.check()
                    if (
                        os.fstat(output.fileno()).st_size > MAX_OUTPUT_BYTES
                        or os.fstat(errors.fileno()).st_size > 65536
                    ):
                        raise ServiceError(
                            ErrorCode.CAPACITY_EXCEEDED,
                            "Git output exceeded its limit; narrow the path.",
                            413,
                        )
                    control.stop.wait(0.02)
                control.check()
                if (
                    os.fstat(output.fileno()).st_size > MAX_OUTPUT_BYTES
                    or os.fstat(errors.fileno()).st_size > 65536
                ):
                    raise ServiceError(
                        ErrorCode.CAPACITY_EXCEEDED,
                        "Git output exceeded its limit; narrow the path.",
                        413,
                    )
                if process.returncode:
                    raise unavailable("Git could not read this local index or object history.")
                output.seek(0)
                return output.read(MAX_OUTPUT_BYTES + 1)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()


@contextmanager
def isolated_view(files: ReadOnlyFiles, control: CaptureControl) -> Iterator[GitReadView]:
    control.check()
    files.target(".")
    link = files.root / ".git"
    pointer = metadata_bytes(link, 4096)
    if not pointer.startswith(b"gitdir: "):
        raise unavailable("Git reads require a managed linked worktree.")
    directory = Path(os.fsdecode(pointer[8:].rstrip(b"\r\n")))
    if not directory.is_absolute():
        directory = files.root / directory
    directory = directory.absolute()
    backlink = metadata_bytes(directory / "gitdir", 4096)
    if Path(os.fsdecode(backlink.rstrip(b"\r\n"))).absolute() != link:
        raise unavailable("The Git worktree backlink does not match the copy.")
    common_data = metadata_bytes(directory / "commondir", 4096)
    common = (directory / os.fsdecode(common_data.rstrip(b"\r\n"))).resolve()
    head_data = metadata_bytes(directory / "HEAD", 1024)
    head = head_data.strip().decode("ascii")
    if re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", head) is None:
        raise unavailable("Managed Git reads currently require a detached HEAD.")
    index = metadata_bytes(directory / "index", 32 * 1024 * 1024)
    binary = resolve_git(control)
    with tempfile.TemporaryDirectory(prefix="zeek-git-read-") as temporary:
        private = Path(temporary)
        (private / "objects").mkdir()
        (private / "refs").mkdir()
        (private / "HEAD").write_bytes(head_data)
        (private / "index").write_bytes(index)
        config = (
            "[core]\nrepositoryFormatVersion = " + ("1" if len(head) == 64 else "0") + "\n"
            "bare = false\nfileMode = " + ("false" if os.name == "nt" else "true") + "\n"
            "fsmonitor = false\nautocrlf = false\nattributesFile = " + json.dumps(os.devnull) + "\n"
            "[diff]\nrenames = false\n[log]\nshowSignature = false\n"
            "[protocol]\nallow = never\n"
        )
        if len(head) == 64:
            config += "[extensions]\nobjectFormat = sha256\n"
        (private / "config").write_text(config, encoding="utf-8")
        if (common / "shallow").exists():
            (private / "shallow").write_bytes(metadata_bytes(common / "shallow", 1024 * 1024))
        environment = {
            key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")
        }
        environment.update(
            GIT_DIR=str(private),
            GIT_WORK_TREE=str(files.root),
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_SYSTEM=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_ALTERNATE_OBJECT_DIRECTORIES=json.dumps(
                str(common / "objects"), ensure_ascii=False
            ),
            GIT_OPTIONAL_LOCKS="0",
            GIT_NO_LAZY_FETCH="1",
            GIT_NO_REPLACE_OBJECTS="1",
            GIT_ATTR_NOSYSTEM="1",
            GIT_TERMINAL_PROMPT="0",
            GIT_ALLOW_PROTOCOL="",
        )
        yield GitReadView(files.root, private, head, environment, binary)
        files.target(".")
        if (
            metadata_bytes(link, 4096) != pointer
            or metadata_bytes(directory / "HEAD", 1024) != head_data
            or metadata_bytes(directory / "index", 32 * 1024 * 1024) != index
            or metadata_bytes(directory / "commondir", 4096) != common_data
            or metadata_bytes(directory / "gitdir", 4096) != backlink
        ):
            raise ServiceError(
                ErrorCode.MERGE_CONFLICT, "Git metadata changed during the read; retry.", 409
            )
