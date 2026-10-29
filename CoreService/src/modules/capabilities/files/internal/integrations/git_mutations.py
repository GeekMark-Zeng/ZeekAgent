"""Prepare bounded Git state and run explicit mutations with optimistic reference checks."""

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.git_operations import GitOperationCreate, GitTarget
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl, git
from zeekagent.modules.capabilities.files.internal.integrations.git_read_view import metadata_bytes
from zeekagent.modules.capabilities.processes.api.native_process import (
    NativeExecutor,
    StreamName,
    process_environment,
)
from zeekagent.modules.contracts.api.blob_identity import content_digest


def plain_root(root: Path) -> os.stat_result:
    if not root.is_absolute() or any(
        item.is_symlink() or item.is_junction() for item in (root, *root.parents)
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Git targets cannot traverse filesystem links.", 403
        )
    return root.stat()


def remote_url(value: str) -> str:
    if any(ord(character) < 32 for character in value) or value.startswith("-"):
        raise ServiceError(ErrorCode.INVALID_REQUEST, "The configured remote URL is invalid.", 422)
    parsed = urlsplit(value)
    if (
        parsed.scheme in {"https", "ssh", "file"}
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
    ):
        if parsed.scheme != "https" or not parsed.username:
            return value
    if Path(value).is_absolute() or re.fullmatch(r"[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+:[^\s]+", value):
        return value
    raise ServiceError(
        ErrorCode.INVALID_REQUEST,
        "Use an HTTPS, SSH, or absolute local Git remote without embedded credentials.",
        422,
    )


def inspect_target(
    root: Path,
    workspace_id: str,
    request: GitOperationCreate,
    *,
    copy_id: str | None = None,
    session_id: str | None = None,
) -> tuple[GitTarget, bytes]:
    control = CaptureControl(20)
    identity = plain_root(root)
    top = Path(os.fsdecode(git(root, ["rev-parse", "--show-toplevel"], control).strip()))
    if top.resolve() != root.resolve():
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "Register the repository root before writing its Git state.",
            403,
        )
    directory = Path(os.fsdecode(git(root, ["rev-parse", "--absolute-git-dir"], control).strip()))
    raw_common = Path(os.fsdecode(git(root, ["rev-parse", "--git-common-dir"], control).strip()))
    common = raw_common if raw_common.is_absolute() else root / raw_common
    plain_root(directory)
    plain_root(common.absolute())
    head = (
        git(root, ["rev-parse", "--verify", "HEAD"], control, required=False)
        .decode("ascii")
        .strip()
        or "unborn"
    )
    branch = (
        git(root, ["symbolic-ref", "--quiet", "--short", "HEAD"], control, required=False)
        .decode("utf-8")
        .strip()
        or None
    )
    if request.branch != "HEAD":
        git(root, ["check-ref-format", "--branch", request.branch], control)
    if request.expected_head != head or branch is not None and branch != request.branch:
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The repository HEAD or branch differs from the request.",
            412,
        )
    if branch is None and (
        copy_id is None or request.action == "commit" and request.branch != "HEAD"
    ):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Detached copy commits must explicitly select branch HEAD.",
            422,
        )
    if request.action != "commit" and request.branch == "HEAD":
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Remote synchronization requires a named destination branch.",
            422,
        )
    path = directory / "index"
    index = metadata_bytes(path, 32 * 1024 * 1024) if path.exists() else b""
    url = None
    if request.remote is not None:
        raw = (
            git(
                root,
                [
                    "remote",
                    "get-url",
                    *(["--push"] if request.action == "push" else []),
                    "--all",
                    request.remote,
                ],
                control,
                required=False,
            )
            .decode("utf-8")
            .strip()
        )
        if not raw:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "The selected Git remote is not configured.", 404
            )
        if len(raw.splitlines()) != 1:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Select a remote with exactly one target URL.", 422
            )
        url = remote_url(raw)
    return GitTarget(
        workspace_id=workspace_id,
        root=str(root),
        git_directory=str(directory),
        common_directory=str(common.resolve()),
        device=identity.st_dev,
        inode=identity.st_ino,
        head=head,
        local_branch=branch,
        working_copy_id=copy_id,
        session_id=session_id,
        remote_url=url,
        index_digest=content_digest(index),
        index_bytes=len(index),
    ), index


def verify_target(target: GitTarget, request: GitOperationCreate) -> None:
    observed, _ = inspect_target(
        Path(target.root),
        target.workspace_id,
        request,
        copy_id=target.working_copy_id,
        session_id=target.session_id,
    )
    fields: tuple[str, ...] = (
        "device",
        "inode",
        "git_directory",
        "common_directory",
        "head",
        "local_branch",
        "remote_url",
    )
    if request.action != "push":
        fields += ("index_digest",)
    if any(getattr(observed, name) != getattr(target, name) for name in fields):
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT, "The Git target changed after admission.", 412
        )


def safe_options(root: Path, control: CaptureControl) -> list[str]:
    args = [
        "-c",
        "core.hooksPath=" + os.devnull,
        "-c",
        "core.fsmonitor=false",
        "-c",
        "commit.gpgSign=false",
        "-c",
        "merge.verifySignatures=false",
        "-c",
        "push.followTags=false",
    ]
    names = (
        git(
            root,
            [
                "config",
                "--name-only",
                "--get-regexp",
                r"^filter\..*\.(clean|smudge|process|required)$",
            ],
            control,
            required=False,
        )
        .decode("utf-8")
        .splitlines()
    )
    for name in names:
        args.extend(["-c", name + ("=false" if name.endswith(".required") else "=")])
    return args


def prepare_index(
    target: GitTarget,
    index: bytes,
    directory: Path,
    *,
    copy_paths: list[str] | None = None,
    control: CaptureControl | None = None,
) -> tuple[bytes, str]:
    control = control or CaptureControl(120)
    root = Path(target.root)
    directory.mkdir(parents=True, exist_ok=True)
    private = directory / "index"
    if index:
        private.write_bytes(index)
    env = {"GIT_INDEX_FILE": str(private), "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"}
    env.update(GIT_DIR=target.git_directory, GIT_WORK_TREE=target.root)
    options = safe_options(root, control)
    if copy_paths is not None:
        git(root, [*options, "read-tree", target.head], control, extra_environment=env)
        if copy_paths:
            paths = directory / "paths"
            paths.write_bytes(b"\0".join(value.encode("utf-8") for value in copy_paths) + b"\0")
            git(
                root,
                [
                    "--literal-pathspecs",
                    *options,
                    "add",
                    "-A",
                    "--pathspec-from-file=" + str(paths),
                    "--pathspec-file-nul",
                ],
                control,
                extra_environment=env,
            )
    elif not index:
        git(root, [*options, "read-tree", "--empty"], control, extra_environment=env)
    tree = (
        git(root, [*options, "write-tree"], control, extra_environment=env).decode("ascii").strip()
    )
    original = (
        git(root, ["rev-parse", "HEAD^{tree}"], control, required=False).decode("ascii").strip()
    )
    if (
        tree == original
        or target.head == "unborn"
        and not git(root, [*options, "ls-tree", tree], control, extra_environment=env)
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "There are no selected changes to commit.", 409
        )
    return private.read_bytes(), tree


async def execute_git(
    target: GitTarget,
    args: list[str],
    *,
    env: dict[str, str] | None = None,
    timeout_seconds: float = 120,
) -> bytes:
    import asyncio
    import shutil

    executable = shutil.which("git")
    if executable is None:
        raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Git is unavailable.", 503)
    root = Path(target.root)
    options = await asyncio.to_thread(safe_options, root, CaptureControl(20))
    environment = {
        name: value
        for name, value in process_environment().items()
        if not name.upper().startswith("GIT_")
    }
    environment.update(GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")
    environment.update(GIT_DIR=target.git_directory, GIT_WORK_TREE=target.root)
    environment.update(env or {})

    async def discard(name: StreamName, data: bytes) -> None:
        pass

    result = await NativeExecutor().run(
        [executable, *options, *args],
        root,
        discard,
        timeout_seconds=timeout_seconds,
        max_output_bytes=1024 * 1024,
        env=environment,
    )
    if result.reason != "completed" or result.exit_code != 0:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The controlled Git command did not complete successfully.",
            503,
        )
    return result.stdout
