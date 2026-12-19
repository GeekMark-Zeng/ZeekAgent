"""Authorize exact filesystem read scopes before opening content outside a session copy."""

import asyncio
import os
import stat
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.approvals import ApprovalService
from zeekagent.adapters.engines.langgraph.execution.api.grants import GrantService
from zeekagent.adapters.engines.langgraph.execution.api.human_tools import review_operation
from zeekagent.adapters.engines.langgraph.execution.api.operations import OperationService
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.content_search import ContentSearch
from zeekagent.adapters.filesystem.api.encoded_files import read_encoded_file
from zeekagent.adapters.filesystem.api.file_reads import ReadOnlyFiles
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.approval_tables import approvals
from zeekagent.domain.approvals import GrantScope
from zeekagent.domain.content_search import ContentSearchInput
from zeekagent.domain.encoded_files import EncodedReadFileInput
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Limits
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.tool_permissions import AgentToolLimit
from zeekagent.ports.api.permissions import ActionFacts, HardLimit
from zeekagent.security.permissions import PermissionPolicy, resolve_target

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.api.file_tools import FileToolMiddleware

READ_NAMES = frozenset({"read_file", "list_directory", "search_files", "search_content"})


def sensitive_path(target: Path, data_root: Path, *, inside: bool = False) -> bool:
    parts = {part.casefold() for part in target.parts}
    name_lower = target.name.casefold()
    sensitive = (
        bool(
            parts
            & {
                ".ssh",
                ".aws",
                ".azure",
                ".gnupg",
                "credentials.json",
                "credentials.yaml",
                "auth.json",
                ".netrc",
                ".npmrc",
                ".pypirc",
                "shadow",
                "gshadow",
                "opasswd",
                "master.passwd",
            }
        )
        or (
            name_lower == ".env"
            or name_lower.startswith(".env.")
            and name_lower not in {".env.example", ".env.sample"}
        )
        or name_lower.startswith(("id_rsa", "id_ed25519"))
        or target.suffix.lower() in {".key", ".pem", ".p12", ".pfx"}
        or target.is_relative_to(data_root)
        and not inside
    )
    return sensitive


def read_path(arguments: dict[str, Any]) -> Path:
    raw = arguments.get("path", ".")
    if not isinstance(raw, str) or not raw or len(raw) > 4096:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "A read path must be a nonempty string of at most 4096 characters.",
            422,
        )
    requested = Path(raw)
    drive = PureWindowsPath(raw).drive
    if drive.startswith("\\\\") or raw.startswith("//"):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "Network shares and device paths are not supported by local read tools.",
            403,
        )
    if drive and not requested.is_absolute():
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Use an absolute local path, not a drive-relative path.", 422
        )
    return requested


def lexically_within(root: Path, requested: Path) -> bool:
    return Path(os.path.normpath(root / requested)).is_relative_to(root)


@dataclass(frozen=True)
class ReadScope:
    path: Path
    root: Path
    relative: str
    identity: tuple[int, int]
    inside: bool
    high_risk: bool

    def target(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "root": str(self.root),
            "root_device": self.identity[0],
            "root_inode": self.identity[1],
            "access": "read",
        }


class ExternalReads:
    def __init__(self, parent: "FileToolMiddleware") -> None:
        self.parent = parent

    def handles(self, name: str, arguments: dict[str, Any]) -> bool:
        return (name in READ_NAMES) and not str(arguments.get("path", "")).startswith("skill://")

    def action(self, name: str, scope: ReadScope) -> ActionFacts:
        return ActionFacts(
            name, "file_read", (scope.path,), read_only=True, high_risk=scope.high_risk
        )

    def resolve(self, name: str, arguments: dict[str, Any]) -> ReadScope:
        parent = self.parent
        root = parent.files.root if parent.files is not None else None
        requested = read_path(arguments)
        try:
            if requested.is_absolute():
                absolute = requested
            else:
                if root is None:
                    raise ValueError("A relative path requires a workspace")
                absolute = root / requested
            current = Path(absolute.anchor)
            for part in absolute.parts[1:]:
                current = current.parent if part == ".." else current / part
                if current.is_symlink() or current.is_junction():
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "File tools do not follow links or junctions.",
                        403,
                    )
            target = resolve_target(requested, root, unlink=False)
            value = target.stat()
        except (OSError, ValueError, RuntimeError) as error:
            if (
                isinstance(error, FileNotFoundError)
                and root is not None
                and not requested.is_absolute()
                and not any(part in {"..", ".git"} for part in requested.parts)
                and lexically_within(root, requested)
            ):
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND,
                    "The relative path does not exist in the current workspace view. "
                    "Use its parent inventory; write_file creates missing parents for new files. "
                    "Do not switch to an absolute host path.",
                    404,
                    details={"reason": "path_not_found", "path_mode": "workspace_relative"},
                ) from error
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Select an existing readable path; "
                "absolute paths are required without a workspace.",
                422,
            ) from error
        if any(part.casefold() == ".git" for part in target.parts):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Use the managed Git tools to inspect repository metadata.",
                403,
            )
        directory = stat.S_ISDIR(value.st_mode)
        if not directory and not stat.S_ISREG(value.st_mode):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Only regular files and directories are readable.", 403
            )
        if (
            name in {"list_directory", "search_files"}
            and not directory
            or name == "read_file"
            and directory
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "The selected path has the wrong type for this read tool.",
                422,
            )
        inside = root is not None and target.is_relative_to(root.resolve())
        boundary = root if inside else target if directory else target.parent
        assert boundary is not None
        identity = boundary.stat()
        sensitive = sensitive_path(target, parent.settings.data_dir, inside=inside)
        return ReadScope(
            target,
            boundary,
            target.relative_to(boundary).as_posix(),
            (identity.st_dev, identity.st_ino),
            inside,
            sensitive or (name == "search_content" and directory and not inside),
        )

    async def policy(
        self, name: str, arguments: dict[str, Any], agent_limit: AgentToolLimit | None = None
    ) -> tuple[ReadScope, bool, bool]:
        parent = self.parent
        await parent.check_generation()
        if parent.files is not None:
            copy = await parent.copy()
            if (
                copy is None
                or copy.id != parent.copy_id
                or Path(copy.root_path) != parent.files.root
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The execution directory binding changed.", 403
                )
        live = await current_permissions(
            parent.resolver,
            parent.run.session_id,
            parent.run.id,
        )
        live.agent = agent_limit or await parent.agent_policy.current_limit(name)
        limits = (
            HardLimit(
                "registered file tools", "full", frozenset(tool.name for tool in parent.tools)
            ),
            *parent.frozen.limits("frozen"),
            *live.limits("live"),
        )
        requested = read_path(arguments)
        root = parent.files.root if parent.files is not None else None
        lexical_inside = root is not None and lexically_within(root, requested)
        for limit in limits:
            if limit.allowed_tools is not None and name not in limit.allowed_tools:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The read tool is excluded by current permissions.",
                    403,
                )
            if not lexical_inside and limit.permission != "full":
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    f"The target exceeds the workspace bound from {limit.source}.",
                    403,
                )
        scope = await asyncio.to_thread(self.resolve, name, arguments)
        ask, high_risk = False, False
        settings_to_check = (
            *parent.frozen.automatic_settings(frozen=True),
            *live.automatic_settings(),
        )
        for settings in settings_to_check:
            decision = await asyncio.to_thread(
                PermissionPolicy().evaluate,
                self.action(name, scope),
                workspace=parent.files.root if parent.files is not None else None,
                automatic=settings.automatic_level,
                limits=limits,
            )
            if decision.disposition == "deny":
                raise ServiceError(ErrorCode.PERMISSION_DENIED, decision.reason, 403)
            if decision.disposition == "ask":
                ask, high_risk = True, high_risk or decision.high_risk
        return scope, ask, high_risk

    async def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        parent = self.parent
        scope, ask, high_risk = await self.policy(name, arguments)
        call = parent.active_call.get()
        assert call is not None
        permission = None
        reviewed = False
        reviews, grants = (
            ApprovalService(parent.journal.database),
            GrantService(parent.journal.database),
        )
        scopes: tuple[GrantScope, ...] = (
            ("session", "workspace", "user")
            if parent.configuration.workspace_id is not None
            else ("session", "user")
        )
        if ask:
            permission = await OperationService(
                parent.journal.database, parent.web.artifacts
            ).register(
                call.logical_key,
                {"kind": "file_read_permission", "tool": name, "arguments": arguments},
                scope.target(),
                ExecutionContext(
                    mode=parent.configuration.execution_mode,
                    working_copy_id=parent.copy_id if scope.inside else None,
                ),
                run_id=parent.run.id,
                generation=parent.run.generation,
                invocation_id=parent.observer.invocation_id,
            )
            call.operation = permission
            async with parent.journal.database.transaction() as transaction:
                existing = await transaction.connection.scalar(
                    select(approvals.c.id).where(approvals.c.operation_id == permission.id)
                )
                grant = None if high_risk else await grants.match(transaction, permission)
            reviewed = existing is not None or grant is None
            if reviewed:
                await review_operation(reviews, permission, high_risk, () if high_risk else scopes)
        current, needs_review, current_high_risk = await self.policy(name, arguments)
        if current != scope:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The read target changed after authorization.", 409
            )
        if needs_review:
            if permission is None:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Permissions changed before the read.", 403
                )
            if reviewed:
                approved = await reviews.request(
                    permission.id,
                    high_risk=current_high_risk,
                    grant_scopes=() if current_high_risk else scopes,
                )
                if approved.status != "approved":
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "The read approval is no longer valid.", 403
                    )
            else:
                async with parent.journal.database.transaction() as transaction:
                    if current_high_risk or await grants.match(transaction, permission) is None:
                        raise ServiceError(
                            ErrorCode.PERMISSION_DENIED, "The read grant is no longer valid.", 403
                        )
        # This operation is a permission intent, not the read-only tool attempt itself.
        call.operation = None
        control = CaptureControl(
            Limits.model_validate(parent.configuration.limits).tool_timeout_seconds
        )
        result = await owned_thread(lambda: self.read(scope, name, arguments, control), control)
        if not scope.inside:
            result["root_path"] = str(scope.root)
        if permission is not None:
            result["authorization_operation_id"] = permission.id
        return result

    def read(
        self, scope: ReadScope, name: str, arguments: dict[str, Any], control: CaptureControl
    ) -> dict[str, Any]:
        files = ReadOnlyFiles(
            scope.root,
            max_file_bytes=min(self.parent.settings.working_copies.max_file_bytes, 4 * 1024 * 1024),
            max_entries=self.parent.settings.working_copies.max_files,
        )
        if files.root_identity != scope.identity:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The read root was replaced after authorization.",
                409,
            )
        local = {**arguments, "path": scope.relative}
        if name == "read_file":
            return read_encoded_file(files, EncodedReadFileInput.model_validate(local), control)
        if name == "search_content":
            return ContentSearch(files).search(ContentSearchInput.model_validate(local), control)
        if name == "list_directory":
            return files.list_directory(scope.relative, arguments.get("limit", 200), control)
        return files.search_files(
            arguments["pattern"], arguments.get("limit", 200), control, start_path=scope.relative
        )
