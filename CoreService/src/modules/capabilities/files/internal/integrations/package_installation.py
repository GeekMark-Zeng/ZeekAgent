"""Prepare complete package bytes and dedicated environments before publishing any components."""

import asyncio
import os
import re
import sys
from pathlib import Path

from filelock import FileLock

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings, PluginRequirements
from zeekagent.modules.capabilities.files.api.package_files import read_directory
from zeekagent.modules.capabilities.files.api.resource_files import resource_path
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.processes.api.native_process import (
    NativeExecutor,
    OutputSink,
    StreamName,
    process_environment,
)
from zeekagent.modules.contracts.api.packages import PackageDefinition


def require_plain_ancestors(path: Path) -> None:
    if any(item.is_symlink() or item.is_junction() for item in (path, *path.parents)):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Installation paths cannot traverse links.", 403
        )


def prepare_content(
    target: Path,
    plan_id: str,
    files: dict[str, bytes],
    executable: set[str],
    limits: InstallationSettings,
) -> dict[str, str]:
    require_plain_ancestors(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    resource_path(target.parent, target.name)
    stage = resource_path(target.parent, ".zeek-install-" + plan_id)
    stage.mkdir(exist_ok=True)
    content = resource_path(stage, "content")
    with FileLock(str(stage / "capture.lock"), timeout=5):
        if target.exists():
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The installation target already exists.", 409
            )
        content.mkdir(exist_ok=True)
        for relative, data in sorted(files.items()):
            path = resource_path(content, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            resource_path(content, relative)
            if path.exists():
                with path.open("rb") as current:
                    if current.read(limits.max_file_bytes + 1) != data:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT, "Prepared package bytes changed.", 409
                        )
            else:
                with path.open("xb") as destination:
                    destination.write(data)
                    destination.flush()
                    os.fsync(destination.fileno())
            path.chmod(0o755 if relative in executable else 0o644)
        observed_executable: set[str] = set()
        observed = read_directory(
            content,
            limits,
            CaptureControl(limits.source_timeout_seconds),
            executable_paths=observed_executable,
        )
        if observed != files or sys.platform != "win32" and observed_executable != executable:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The prepared package has unexpected content.", 409
            )
        identity = content.stat()
        return {
            "content": str(content),
            "target": str(target),
            "device": str(identity.st_dev),
            "inode": str(identity.st_ino),
        }


def publish_content(prepared: dict[str, str]) -> None:
    source, target = Path(prepared["content"]), Path(prepared["target"])
    resource_path(source.parent, source.name)
    resource_path(target.parent, target.name)
    expected = (int(prepared["device"]), int(prepared["inode"]))
    if target.exists():
        actual = target.stat()
        if source.exists() or (actual.st_dev, actual.st_ino) != expected:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Another directory occupies the installation target.",
                409,
            )
        return
    actual = source.stat()
    if (actual.st_dev, actual.st_ino) != expected:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The prepared package directory changed.", 409
        )
    source.rename(target)


async def prepare_environment(
    root: Path, package: PackageDefinition, limits: InstallationSettings
) -> None:
    await prepare_dependency_environment(root, package.requirements, limits)


async def prepare_dependency_environment(
    root: Path,
    requirements: PluginRequirements,
    limits: InstallationSettings,
    *,
    output: OutputSink | None = None,
    proxy: str | None = None,
    source_builds: frozenset[str] = frozenset(),
    build_requirements: PluginRequirements | None = None,
    wheelhouse: Path | None = None,
) -> None:
    if bool(source_builds) != (build_requirements is not None):
        raise ValueError("Source builds require an explicit build dependency lock.")
    if not source_builds <= {
        re.sub(r"[-_.]+", "-", item.name).lower() for item in requirements.packages
    }:
        raise ValueError("Every source build must be listed in the package lock.")

    def prepare_root() -> None:
        if wheelhouse is not None:
            require_plain_ancestors(wheelhouse)
            if not wheelhouse.is_dir() or source_builds:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "Offline installation requires a wheel directory.",
                    422,
                )
        require_plain_ancestors(root)
        root.parent.mkdir(parents=True, exist_ok=True)
        resource_path(root.parent, root.name)
        if root.exists():
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "A fresh dependency environment is required.", 409
            )

    await asyncio.to_thread(prepare_root)
    runner = NativeExecutor()
    environment = process_environment()
    environment.update(
        PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONNOUSERSITE="1"
    )
    if proxy is not None:
        environment["ALL_PROXY"] = proxy
    deadline = asyncio.get_running_loop().time() + limits.install_timeout_seconds

    async def discard(stream: StreamName, data: bytes) -> None:
        pass

    async def run(argv: list[str]) -> None:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise ServiceError(
                ErrorCode.CAPACITY_EXCEEDED, "Dependency installation exceeded its time limit.", 413
            )
        result = await runner.run(
            argv,
            root.parent,
            output or discard,
            timeout_seconds=remaining,
            max_output_bytes=1024 * 1024,
            env=environment,
        )
        if result.exit_code != 0 or result.reason != "completed":
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Dependency installation failed. Check artifact hashes, build dependencies, "
                "Python compatibility, "
                "and package index availability.",
                503,
            )

    args = [sys.executable, "-I", "-m", "venv", "--without-pip"]
    await run([*args, str(root)])
    if source_builds:
        environment["SOURCE_DATE_EPOCH"] = "315532800"
        for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEPATH"):
            environment[name] = str(root)

    async def install(
        locked: PluginRequirements, filename: str, *, build_sources: bool = False
    ) -> None:
        if not locked.packages:
            return
        lock_text = (
            "\n".join(
                f"{item.name}=={item.version} "
                + " ".join("--hash=sha256:" + digest for digest in item.sha256)
                for item in locked.packages
            )
            + "\n"
        )
        lock = root / filename
        await asyncio.to_thread(lock.write_text, lock_text, encoding="utf-8")
        await run(
            [
                sys.executable,
                "-I",
                "-m",
                "pip",
                "--python",
                str(environment_python(root)),
                "install",
                "--isolated",
                "--no-input",
                "--disable-pip-version-check",
                "--no-cache-dir",
                "--only-binary=:all:",
                *(
                    [
                        "--no-binary=" + ",".join(sorted(source_builds)),
                        "--no-build-isolation",
                        "--check-build-dependencies",
                    ]
                    if build_sources
                    else []
                ),
                "--require-hashes",
                *(
                    ["--no-index", "--find-links", str(wheelhouse)]
                    if wheelhouse is not None
                    else ["--index-url", locked.index_url]
                ),
                "-r",
                str(lock),
            ]
        )

    if build_requirements is not None:
        await install(build_requirements, "zeek-build-requirements.lock")
    await install(requirements, "zeek-requirements.lock", build_sources=bool(source_builds))


def environment_python(root: Path) -> Path:
    return root / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
