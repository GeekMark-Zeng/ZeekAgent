"""Journal authorized external regular-file effects without mutating managed originals."""

import asyncio
import os
from pathlib import Path
from typing import Any

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.domain.approvals import GrantScope
from zeekagent.domain.encoded_files import ContentWriteFileInput
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.external_file_receipts import external_file_receipt
from zeekagent.domain.file_tools import BatchedEditFileInput, DeleteFileInput
from zeekagent.domain.models import Limits
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.tool_permissions import AgentToolLimit
from zeekagent.modules.capabilities.files.api.change_apply_files import observe
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.file_writes import FileWrites
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.contracts.api.blob_identity import content_digest
from zeekagent.modules.contracts.api.permissions import ActionFacts
from zeekagent.modules.execution.api.external_reads import (
    ExternalReads,
    ReadScope,
    lexically_within,
    read_path,
    sensitive_path,
)
from zeekagent.modules.execution.internal.application.approvals import ApprovalService
from zeekagent.modules.execution.internal.application.grants import GrantService
from zeekagent.modules.execution.internal.application.operations import OperationService
from zeekagent.modules.execution.internal.application.tool_artifacts import publish_tool_artifact
from zeekagent.modules.execution.internal.application.working_copies import owned_thread
from zeekagent.modules.execution.internal.runtime.development_locks import workspace_file_lock
from zeekagent.modules.execution.internal.runtime.human_tools import review_operation
from zeekagent.modules.execution.internal.runtime.tool_contracts import create_runtime_tool
from zeekagent.modules.storage.api.approval_tables import approvals
from zeekagent.modules.storage.api.conversation_tables import workspaces
from zeekagent.modules.storage.api.development_files import reserve_paths
from zeekagent.modules.storage.api.file_ownership import exact_path
from zeekagent.modules.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.modules.storage.api.operation_tables import operations

EXTERNAL_WRITE_NAMES = frozenset({"write_file", "edit_file", "delete_file"})


class ExternalWrites(ExternalReads):
    root_hint: Path | None = None

    def register(self) -> None:
        if any(limit.permission != "full" for limit in self.parent.frozen.limits("frozen")):
            return
        for name, schema in (
            ("write_file", ContentWriteFileInput),
            ("edit_file", BatchedEditFileInput),
            ("delete_file", DeleteFileInput),
        ):
            if all(
                limit.allowed_tools is None or name in limit.allowed_tools
                for limit in self.parent.frozen.limits("frozen")
            ):
                self.parent.tools.append(
                    create_runtime_tool(
                        coroutine=self.parent.executor(name),
                        name=name,
                        args_schema=schema,
                        external_paths=True,
                        description="Modify an absolute external file within full ceilings. "
                        "Existing files require expected_digest; "
                        "null requires an absent file. write_file supports UTF-8/base64. "
                        "edit_file requires a unique match unless replace_all is true. "
                        "Managed project originals and service data require their resource APIs. "
                        "For edit_file, use an ordered edits array and one digest, including "
                        "for a single replacement; a failed edit rejects the whole batch. "
                        "Reuse the latest successful write/edit receipt digest.",
                    )
                )

    def handles(self, name: str, arguments: dict[str, Any]) -> bool:
        if name not in EXTERNAL_WRITE_NAMES:
            return False
        requested = read_path(arguments)
        root = self.parent.files.root if self.parent.files is not None else None
        return root is None or requested.is_absolute() or not lexically_within(root, requested)

    def action(self, name: str, scope: ReadScope) -> ActionFacts:
        return ActionFacts(
            name,
            "file_delete" if name == "delete_file" else "file_write",
            (scope.path,),
            high_risk=scope.high_risk,
        )

    def resolve(self, name: str, arguments: dict[str, Any]) -> ReadScope:
        requested = read_path(arguments)
        copy_root = self.parent.files.root if self.parent.files is not None else None
        if not requested.is_absolute() and copy_root is None:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "An external write requires an absolute path.", 422
            )
        target = Path(
            os.path.normpath(
                requested if requested.is_absolute() else (copy_root or Path()) / requested
            )
        )
        if copy_root is not None and target.is_relative_to(copy_root):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Use a relative path to modify the session copy.", 422
            )
        boundary = target.parent
        while not boundary.exists() and boundary != boundary.parent:
            boundary = boundary.parent
        if self.root_hint is not None and target.is_relative_to(self.root_hint):
            boundary = self.root_hint
        checked = self.parent.external_reads.resolve("list_directory", {"path": str(boundary)})
        relative = target.relative_to(boundary).as_posix()
        files = ReadOnlyFiles(checked.path)
        files.target(relative)
        if target.exists() and not target.is_file():
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "External writes require a regular file.", 422
            )
        parts = {part.casefold() for part in target.parts}
        sensitive = (
            checked.high_risk
            or sensitive_path(target, self.parent.settings.data_dir)
            or bool(parts & {".agents", ".claude", ".zeek", ".ssh", ".aws"})
            or target.name.lower()
            in {".env", ".netrc", ".npmrc", ".pypirc", "credentials.json", "auth.json"}
            or target.name.lower().startswith((".env.", "id_rsa", "id_ed25519"))
            or target.suffix.lower() in {".key", ".pem", ".p12", ".pfx"}
            or bool(parts & {"windows", "system32", "program files", "program files (x86)"})
            or target.parts[1:2]
            in [("etc",), ("usr",), ("bin",), ("sbin",), ("boot",), ("System",), ("Library",)]
        )
        return ReadScope(target, checked.path, relative, files.root_identity, False, sensitive)

    async def policy(
        self, name: str, arguments: dict[str, Any], agent_limit: AgentToolLimit | None = None
    ) -> tuple[ReadScope, bool, bool]:
        call = self.parent.active_call.get()
        prior = (
            await OperationService(
                self.parent.journal.database, self.parent.web.artifacts
            ).find_run_operation(self.parent.run.id, call.logical_key)
            if call is not None
            else None
        )
        self.root_hint = (
            Path(str(prior.target["root"]))
            if prior is not None and prior.normalized_action.get("kind") == "external_file"
            else None
        )
        scope, ask, high_risk = await super().policy(name, arguments, agent_limit)
        if self.parent.configuration.delegated_write_paths is not None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Delegated copy write scopes do not authorize external effects.",
                403,
            )
        if scope.path.is_relative_to(self.parent.settings.data_dir):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Managed service data requires its resource API.", 403
            )
        async with self.parent.journal.database.engine.connect() as connection:
            roots = list(await connection.scalars(select(workspaces.c.canonical_root)))
        if any(scope.path.is_relative_to(Path(root)) for root in roots):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Apply managed workspace changes through review, not external file tools.",
                403,
            )
        return scope, ask, high_risk

    async def authorize_operation(
        self,
        name: str,
        args: dict[str, Any],
        scope: ReadScope,
        operation: Operation,
        *,
        review: bool = False,
    ) -> None:
        current, ask, high_risk = await self.policy(name, args)
        if current != scope:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The external write root changed.", 409
            )
        parent = self.parent
        reviews, grants = (
            ApprovalService(parent.journal.database),
            GrantService(parent.journal.database),
        )
        scopes: tuple[GrantScope, ...] = (
            ("session", "workspace", "user")
            if parent.configuration.workspace_id
            else ("session", "user")
        )
        async with parent.journal.database.transaction() as transaction:
            prior = await transaction.connection.scalar(
                select(approvals.c.id).where(approvals.c.operation_id == operation.id)
            )
            grant = (
                None if high_risk else await grants.match(transaction, operation) if ask else None
            )
        if prior is not None or ask and grant is None:
            if review:
                await review_operation(reviews, operation, high_risk, () if high_risk else scopes)
            elif prior is None or (await reviews.get(prior)).status != "approved":
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The external write authorization is no longer valid.",
                    403,
                )
        async with parent.journal.database.transaction() as transaction:
            owner = parent.configuration.development_id or "run:" + parent.run.id
            await reserve_paths(
                transaction.connection,
                owner,
                scope.root,
                [exact_path(scope.root, scope.relative)],
                "main",
            )

    async def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        parent = self.parent
        call = parent.active_call.get()
        assert call is not None
        service = OperationService(parent.journal.database, parent.web.artifacts)
        scope, _, _ = await self.policy(name, arguments)
        operation = await service.register(
            call.logical_key,
            {"kind": "external_file", "tool": name, "arguments": arguments},
            {**scope.target(), "access": "write", "path_key": os.path.normcase(str(scope.path))},
            ExecutionContext(mode=parent.configuration.execution_mode, working_copy_id=None),
            run_id=parent.run.id,
            generation=parent.run.generation,
            invocation_id=parent.observer.invocation_id,
        )
        call.operation = operation
        if operation.status == "succeeded":
            try:
                return external_file_receipt(operation.result, operation)
            except (ValueError, TypeError):
                pass
        if operation.status != "not_started":
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the external file effect first.",
                409,
                details={"recovery_required": True},
            )
        await self.authorize_operation(name, arguments, scope, operation, review=True)
        lock = workspace_file_lock(parent.journal.database, scope.root)
        async with lock:
            async with parent.journal.database.engine.connect() as connection:
                unknown = await connection.scalar(
                    select(operations.c.id)
                    .where(
                        operations.c.status.in_(["running", "unknown"]),
                        operations.c.snapshot_json["normalized_action"]["kind"].as_string()
                        == "external_file",
                        operations.c.snapshot_json["target"]["path_key"].as_string()
                        == os.path.normcase(str(scope.path)),
                    )
                    .limit(1)
                )
            if unknown is not None:
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "This external file has an unresolved effect.",
                    409,
                    details={"recovery_required": True, "operation_id": unknown},
                )
            await self.authorize_operation(name, arguments, scope, operation)
            control = CaptureControl(
                Limits.model_validate(parent.configuration.limits).tool_timeout_seconds
            )
            files = ReadOnlyFiles(
                scope.root,
                max_file_bytes=min(parent.settings.working_copies.max_file_bytes, 4 * 1024 * 1024),
            )
            if files.root_identity != scope.identity:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The external root identity changed.", 409
                )
            writes = FileWrites(files, SnapshotContentStore(parent.web.artifacts.blobs))
            prepared = await owned_thread(
                lambda: writes.prepare(name, {**arguments, "path": scope.relative}, control),
                control,
            )
            before = None
            if prepared.before is not None:
                data = await owned_thread(lambda: files.bytes(scope.relative, control), control)
                if content_digest(data) != prepared.before.digest:
                    raise ServiceError(
                        ErrorCode.MERGE_CONFLICT, "The external file changed during capture.", 409
                    )
                before = await publish_tool_artifact(
                    parent.web.artifacts,
                    operation,
                    parent.run,
                    data,
                    "application/octet-stream",
                    scope.path.name,
                    role="before",
                )
            await self.authorize_operation(name, arguments, scope, operation)
            await owned_thread(lambda: writes.check(prepared, control), control)
            try:
                lease = await service.record_start(operation.id, operation.version)
                call.operation = lease.operation
                await parent.event(
                    {"id": call.tool_call_id, "name": name, "args": arguments},
                    call.attempt_id,
                    "running",
                )
                await owned_thread(lambda: writes.apply(prepared, control), control)
                actual = await owned_thread(
                    lambda: observe(files.root, scope.relative, files.max_file_bytes), control
                )
                if actual != prepared.after:
                    raise ServiceError(
                        ErrorCode.MERGE_CONFLICT,
                        "The external file changed before result capture.",
                        409,
                    )
                after = None
                if actual is not None:
                    data = await owned_thread(lambda: files.bytes(scope.relative, control), control)
                    if content_digest(data) != actual.digest:
                        raise ServiceError(
                            ErrorCode.MERGE_CONFLICT,
                            "The external result changed during capture.",
                            409,
                        )
                    after = await publish_tool_artifact(
                        parent.web.artifacts,
                        operation,
                        parent.run,
                        data,
                        "application/octet-stream",
                        scope.path.name,
                        role="after",
                    )
                result: dict[str, JsonValue] = {
                    "status": "succeeded",
                    "path": str(scope.path),
                    "root_path": str(scope.root),
                    "operation_id": operation.id,
                    "digest": actual.digest if actual else None,
                    "before_file_artifact_id": before.id if before else None,
                    "after_file_artifact_id": after.id if after else None,
                }
                call.operation = await service.record_result(lease, "succeeded", result)
                return result
            except BaseException as error:
                await service.quarantine(operation.id)
                call.operation = await service.get(operation.id)
                if isinstance(error, asyncio.CancelledError) or not isinstance(error, Exception):
                    raise
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "The external file effect is uncertain; reconcile before continuing.",
                    409,
                    details={"recovery_required": True, "operation_id": operation.id},
                ) from error
