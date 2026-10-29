"""Read bounded regular package files without extracting archives or following filesystem links."""

import io
import os
import re
import stat
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl


def package_path(value: str) -> str:
    path = PurePosixPath(value)
    if (
        not value
        or not path.parts
        or value != path.as_posix()
        or path.is_absolute()
        or any(
            part in {".", ".."}
            or part.casefold() == ".git"
            or part.endswith((".", " "))
            or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
            or re.fullmatch(r"(?i)(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part)
            for part in path.parts
        )
    ):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Package paths must be portable relative paths without traversal or Git metadata.",
            422,
        )
    return value


class PackageFiles:
    def __init__(self, limits: InstallationSettings) -> None:
        self.limits = limits
        self.files: dict[str, bytes] = {}
        self.identities: set[str] = set()
        self.spellings: dict[str, str] = {}
        self.total = 0

    def add(self, name: str, data: bytes) -> None:
        package_path(name)
        identity = name.casefold()
        parts = name.split("/")
        for length in range(1, len(parts) + 1):
            prefix = "/".join(parts[:length])
            if self.spellings.get(prefix.casefold(), prefix) != prefix:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "Package directory spellings collide across platforms.",
                    422,
                )
            self.spellings[prefix.casefold()] = prefix
        if identity in self.identities or any(
            identity.startswith(item + "/") or item.startswith(identity + "/")
            for item in self.identities
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Package files have colliding portable paths.", 422
            )
        if (
            len(data) > self.limits.max_file_bytes
            or self.total + len(data) > self.limits.max_package_bytes
            or len(self.files) >= self.limits.max_files
        ):
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE, "The package exceeds its file or byte limits.", 413
            )
        self.identities.add(identity)
        self.files[name] = data
        self.total += len(data)


def read_archive(
    data: bytes,
    limits: InstallationSettings,
    *,
    tar: bool = False,
    executable_paths: set[str] | None = None,
) -> dict[str, bytes]:
    if len(data) > limits.max_archive_bytes:
        raise ServiceError(
            ErrorCode.PAYLOAD_TOO_LARGE, "The source archive exceeds its byte limit.", 413
        )
    result = PackageFiles(limits)
    try:
        if tar:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
                for ordinal, entry in enumerate(archive):
                    if ordinal >= limits.max_files * 2:
                        raise ServiceError(
                            ErrorCode.PAYLOAD_TOO_LARGE, "The archive has too many entries.", 413
                        )
                    package_path(entry.name.rstrip("/"))
                    if entry.isdir():
                        continue
                    if not entry.isfile() or entry.size > limits.max_file_bytes:
                        raise ServiceError(
                            ErrorCode.INVALID_REQUEST,
                            "Only bounded regular package files are supported.",
                            422,
                        )
                    source = archive.extractfile(entry)
                    assert source is not None
                    with source:
                        result.add(entry.name, source.read(limits.max_file_bytes + 1))
                    if executable_paths is not None and entry.mode & 0o111:
                        executable_paths.add(entry.name)
        else:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if len(archive.infolist()) > limits.max_files * 2:
                    raise ServiceError(
                        ErrorCode.PAYLOAD_TOO_LARGE, "The archive has too many entries.", 413
                    )
                for member in archive.infolist():
                    package_path(member.filename.rstrip("/"))
                    mode = stat.S_IFMT(member.external_attr >> 16)
                    if mode not in {0, stat.S_IFREG, stat.S_IFDIR} or member.flag_bits & 1:
                        raise ServiceError(
                            ErrorCode.INVALID_REQUEST,
                            "Archive links, special files, and encrypted entries are unsupported.",
                            422,
                        )
                    if member.is_dir():
                        continue
                    if member.file_size > limits.max_file_bytes:
                        raise ServiceError(
                            ErrorCode.PAYLOAD_TOO_LARGE,
                            "A package file exceeds its byte limit.",
                            413,
                        )
                    with archive.open(member) as source:
                        result.add(member.filename, source.read(limits.max_file_bytes + 1))
                    if executable_paths is not None and (member.external_attr >> 16) & 0o111:
                        executable_paths.add(member.filename)
    except (zipfile.BadZipFile, tarfile.TarError, OSError, RuntimeError, ValueError) as error:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "The package archive is invalid.", 422
        ) from error
    return result.files


def read_directory(
    root: Path,
    limits: InstallationSettings,
    control: CaptureControl,
    *,
    executable_paths: set[str] | None = None,
) -> dict[str, bytes]:
    if not root.is_absolute() or not root.is_dir() or root.is_symlink() or root.is_junction():
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Use an absolute regular package directory.", 422
        )
    for parent in root.parents:
        if parent.is_symlink() or parent.is_junction():
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Package ancestors cannot be filesystem links.", 422
            )
    result = PackageFiles(limits)
    directories = [root]
    count = 0
    while directories:
        control.check()
        directory = directories.pop()
        before = directory.stat(follow_symlinks=False)
        entries = sorted(os.scandir(directory), key=lambda item: item.name)
        try:
            for entry in entries:
                control.check()
                if entry.name == ".git":
                    continue
                count += 1
                if count > limits.max_files * 2:
                    raise ServiceError(
                        ErrorCode.PAYLOAD_TOO_LARGE, "The package contains too many entries.", 413
                    )
                path = Path(entry.path)
                relative = path.relative_to(root).as_posix()
                package_path(relative)
                info = path.stat(follow_symlinks=False)
                if entry.is_symlink() or path.is_junction():
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST, "Package files cannot traverse links.", 422
                    )
                if stat.S_ISDIR(info.st_mode):
                    directories.append(path)
                elif stat.S_ISREG(info.st_mode):
                    with path.open("rb") as source:
                        opened = os.fstat(source.fileno())
                        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                            raise ServiceError(
                                ErrorCode.DEPENDENCY_CONFLICT,
                                "The package changed during capture.",
                                409,
                            )
                        data = source.read(limits.max_file_bytes + 1)
                        after = os.fstat(source.fileno())
                    if (opened.st_size, opened.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "The package changed during capture.",
                            409,
                        )
                    result.add(relative, data)
                    if executable_paths is not None and info.st_mode & 0o111:
                        executable_paths.add(relative)
                else:
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST,
                        "Packages contain only ordinary files and directories.",
                        422,
                    )
            if directory.stat(follow_symlinks=False).st_mtime_ns != before.st_mtime_ns:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The package directory changed during capture.",
                    409,
                )
        finally:
            entries.clear()
    return result.files


def archive_files(files: dict[str, bytes], executable_paths: set[str] | None = None) -> bytes:
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(package_path(name))
            info.external_attr = (
                stat.S_IFREG | (0o755 if name in (executable_paths or set()) else 0o644)
            ) << 16
            archive.writestr(info, data)
    return target.getvalue()
