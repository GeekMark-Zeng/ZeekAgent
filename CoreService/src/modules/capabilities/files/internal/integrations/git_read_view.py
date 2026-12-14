"""Own an isolated Git configuration and index while sharing immutable objects."""

import json
import os
import re
import stat
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from configparser import ConfigParser
from configparser import Error as ConfigError
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, cast

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.modules.capabilities.files.api.workspace_capture import identity
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.processes.api.process_flags import creation_flags

MAX_OUTPUT_BYTES = 4 * 1024 * 1024


def safe_core_settings(configuration: ConfigParser) -> str:
    """Keep local text/stat semantics without enabling executable Git configuration."""
    options = {
        "autocrlf": {"true", "false", "input"},
        "eol": {"lf", "crlf", "native"},
        "filemode": {"true", "false"},
        "ignorecase": {"true", "false"},
    }
    lines = ["[core]"]
    for key, allowed in options.items():
        if not configuration.has_option("core", key):
            continue
        raw = configuration.get("core", key)
        value = "true" if raw is None else raw.strip().strip('"').lower()
        value = {
            "yes": "true",
            "on": "true",
            "1": "true",
            "no": "false",
            "off": "false",
            "0": "false",
        }.get(value, value)
        if value not in allowed:
            raise unavailable("A local Git text or file setting is unsupported.")
        lines.append(f"{key} = {value}")
    return "\n".join(lines) + "\n"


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
        data = source.read(before.st_size + 1)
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
    branch: str = "HEAD"

    def run(self, args: list[str], control: CaptureControl) -> bytes:
        with self.output(args, control, MAX_OUTPUT_BYTES) as output:
            size = min(MAX_OUTPUT_BYTES, os.fstat(output.fileno()).st_size)
            data = output.read(size + 1)
            if len(data) > size:
                raise unavailable("Git output grew after the command exited.")
            return data

    @contextmanager
    def output(
        self,
        args: list[str],
        control: CaptureControl,
        maximum: int | None,
    ) -> Iterator[BinaryIO]:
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
                        maximum is not None and os.fstat(output.fileno()).st_size > maximum
                    ) or os.fstat(errors.fileno()).st_size > 65536:
                        raise ServiceError(
                            ErrorCode.CAPACITY_EXCEEDED,
                            "Git output exceeded its limit; narrow the path.",
                            413,
                        )
                    control.stop.wait(0.02)
                control.check()
                if (
                    maximum is not None and os.fstat(output.fileno()).st_size > maximum
                ) or os.fstat(errors.fileno()).st_size > 65536:
                    raise ServiceError(
                        ErrorCode.CAPACITY_EXCEEDED,
                        "Git output exceeded its limit; narrow the path.",
                        413,
                    )
                if process.returncode:
                    raise unavailable("Git could not read this local index or object history.")
                output.seek(0)
                yield cast(BinaryIO, output)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()


def resolve_head(
    directory: Path,
    common: Path,
    read: Callable[[Path, int], bytes],
    *,
    workspace: bool,
    allow_unborn: bool = False,
) -> tuple[str, str]:
    value = read(directory / "HEAD", 1024).strip().decode("utf-8")
    branch = (
        value.removeprefix("ref: refs/heads/") if value.startswith("ref: refs/heads/") else "HEAD"
    )
    for _ in range(8):
        if re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", value):
            return value, branch
        if not workspace or not value.startswith("ref: refs/"):
            raise unavailable("Git HEAD must identify a local commit.")
        reference = validate_snapshot_path(value.removeprefix("ref: "))
        loose = common / reference
        if loose.exists():
            value = read(loose, 1024).strip().decode("utf-8")
            continue
        packed = common / "packed-refs"
        if not packed.exists():
            if allow_unborn and reference.startswith("refs/heads/"):
                return "", branch
            raise unavailable("The Git branch has no available local commit.")
        value = next(
            (
                line.partition(" ")[0]
                for line in read(packed, MAX_OUTPUT_BYTES).decode("utf-8").splitlines()
                if line.partition(" ")[2] == reference and not line.startswith(("#", "^"))
            ),
            "",
        )
        if not value and allow_unborn and reference.startswith("refs/heads/"):
            return "", branch
    raise unavailable("Git symbolic references could not be resolved.")


@contextmanager
def isolated_view(
    files: ReadOnlyFiles,
    control: CaptureControl,
    *,
    workspace: bool = False,
    allow_unborn: bool = False,
    preserve_local_settings: bool = False,
) -> Iterator[GitReadView]:
    control.check()
    files.target(".")
    link = files.root / ".git"
    observed: dict[Path, tuple[bytes, int]] = {}

    def observe(path: Path, limit: int) -> bytes:
        data = metadata_bytes(path, limit)
        observed[path] = data, limit
        return data

    if workspace and link.is_dir():
        directory = common = link
    else:
        pointer = observe(link, 4096)
        if not pointer.startswith(b"gitdir: "):
            raise unavailable("Git reads require a registered repository.")
        directory = Path(os.fsdecode(pointer[8:].rstrip(b"\r\n")))
        if not directory.is_absolute():
            directory = files.root / directory
        directory = directory.absolute()
        backlink = observe(directory / "gitdir", 4096)
        if Path(os.fsdecode(backlink.rstrip(b"\r\n"))).absolute() != link:
            raise unavailable("The Git worktree backlink does not match the directory.")
        common_data = observe(directory / "commondir", 4096)
        common = (directory / os.fsdecode(common_data.rstrip(b"\r\n"))).resolve()
    head, branch = resolve_head(
        directory, common, observe, workspace=workspace, allow_unborn=allow_unborn
    )
    object_format = "sha256" if len(head) == 64 else "sha1"
    configuration = ConfigParser(
        interpolation=None, strict=False, allow_no_value=True, inline_comment_prefixes=("#", ";")
    )
    if not head or preserve_local_settings:
        try:
            configuration.read_string(observe(common / "config", 1024 * 1024).decode("utf-8"))
        except (ConfigError, UnicodeError, AttributeError) as error:
            raise unavailable("Local Git configuration could not be read.") from error
    if not head:
        object_format = configuration.get("extensions", "objectformat", fallback="sha1")
        object_format = object_format.strip().strip('"').lower()
        if object_format not in {"sha1", "sha256"}:
            raise unavailable("Git object format is unsupported.")
    try:
        index = observe(directory / "index", 32 * 1024 * 1024)
    except FileNotFoundError:
        if not allow_unborn:
            raise
        index = None
    binary = resolve_git(control)
    with tempfile.TemporaryDirectory(prefix="zeek-git-read-") as temporary:
        private = Path(temporary)
        (private / "objects").mkdir()
        (private / "refs").mkdir()
        (private / "HEAD").write_text(
            head + "\n" if head else "ref: refs/heads/unborn\n", encoding="ascii"
        )
        if index is not None:
            (private / "index").write_bytes(index)
        config = (
            "[core]\nrepositoryFormatVersion = "
            + ("1" if object_format == "sha256" else "0")
            + "\n"
            "bare = false\nfileMode = " + ("false" if os.name == "nt" else "true") + "\n"
            "fsmonitor = false\nautocrlf = false\nattributesFile = " + json.dumps(os.devnull) + "\n"
            "[diff]\nrenames = false\n[log]\nshowSignature = false\n"
            "[protocol]\nallow = never\n"
        )
        if object_format == "sha256":
            config += "[extensions]\nobjectFormat = sha256\n"
        if preserve_local_settings:
            config += safe_core_settings(configuration)
            exclude = common / "info" / "exclude"
            if exclude.exists():
                (private / "info").mkdir()
                (private / "info" / "exclude").write_bytes(observe(exclude, 1024 * 1024))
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
        yield GitReadView(files.root, private, head, environment, binary, branch)
        files.target(".")
        if (
            resolve_head(
                directory, common, metadata_bytes, workspace=workspace, allow_unborn=allow_unborn
            )
            != (
                head,
                branch,
            )
            or any(metadata_bytes(path, limit) != data for path, (data, limit) in observed.items())
            or (index is None and (directory / "index").exists())
        ):
            raise ServiceError(
                ErrorCode.MERGE_CONFLICT, "Git metadata changed during the read; retry.", 409
            )
