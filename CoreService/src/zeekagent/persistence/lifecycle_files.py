"""Reclaim only verified service-owned copy directories and content blobs."""

import re
import shutil
from pathlib import Path
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.persistence.workspace_git import CaptureControl, git


def remove_copy(data_dir: Path, record: dict[str, Any]) -> None:
    for key, prefix in (("workspace_id", "workspace"), ("id", "copy")):
        if re.fullmatch(prefix + r"_[0-9a-f]{32}", record[key]) is None:
            raise ValueError("Invalid managed copy identity.")
    root = data_dir / "workspaces" / record["workspace_id"] / "copies" / record["id"]
    resolved = root.resolve()
    if resolved == data_dir.resolve() or not resolved.is_relative_to(data_dir.resolve()):
        raise ValueError("The cleanup target escapes managed storage.")
    for path in (root, *root.parents):
        if path.is_symlink() or path.is_junction():
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Managed cleanup cannot traverse directory links.", 403
            )
        if path == data_dir:
            break
    if not root.exists():
        return
    for attempt in root.iterdir():
        if (
            not re.fullmatch(r"attempt_[0-9a-f]{32}", attempt.name)
            or attempt.is_symlink()
            or attempt.is_junction()
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Unexpected entries in the managed copy directory.",
                409,
            )
        if (attempt / ".git").exists():
            source = Path(record["source_root"])
            observed = source.lstat()
            expected = record["source_identity"]
            if (
                source.is_symlink()
                or source.is_junction()
                or (observed.st_dev, observed.st_ino) != (expected["device"], expected["inode"])
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The original Git root identity changed; cleanup needs repair.",
                    409,
                )
            listing = git(source, ["worktree", "list", "--porcelain", "-z"], CaptureControl(30))
            targets = [
                Path(item[9:].decode("utf-8")).resolve()
                for item in listing.split(b"\0")
                if item.startswith(b"worktree ")
            ]
            if attempt.resolve() not in targets:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The managed worktree is no longer registered with its original repository.",
                    409,
                )
            git(source, ["worktree", "remove", "--force", "--", str(attempt)], CaptureControl(60))
        else:
            shutil.rmtree(attempt)
    root.rmdir()
