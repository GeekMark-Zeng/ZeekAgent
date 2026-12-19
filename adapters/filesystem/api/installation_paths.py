"""Validate installation paths without loading native process or package managers."""

from pathlib import Path


def require_plain_ancestors(path: Path) -> None:
    if any(item.is_symlink() or item.is_junction() for item in (path, *path.parents)):
        from zeekagent.domain.errors import ErrorCode, ServiceError

        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Installation paths cannot traverse links.", 403
        )
