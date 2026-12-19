"""Register only the user's chosen directory; a native management job owns any host effect."""

import asyncio
from functools import partial
from pathlib import Path

from zeekagent.adapters.engines.langgraph.execution.api.operations import OperationService
from zeekagent.adapters.engines.runtime.execution.api.resources import inspect_workspace
from zeekagent.adapters.filesystem.api.workspace_registration import (
    create_empty_child,
    inspect_directory,
)
from zeekagent.adapters.storage.api.jobs import JobLease, JobService
from zeekagent.adapters.storage.api.workspace_registration import (
    RegisteredDirectory,
    WorkspaceRegistrationJournal,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_workspace_registration import (
    DirectoryIdentityUnknown,
    DirectorySnapshot,
    HyperWorkspaceRegistration,
    RegistrationPayload,
    WorkspaceRegistrationJobResult,
    changed,
    directory_error,
    verify_binding,
)
from zeekagent.domain.models import StrictModel
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.serialization import new_id


class DirectoryEffect(StrictModel):
    created: bool
    identity: tuple[int, int]


class WorkspaceRegistrationService:
    def __init__(
        self,
        jobs: JobService,
        operations: OperationService,
        private: Path,
        registered: RegisteredDirectory,
    ) -> None:
        self.operations, self.private = operations, private
        self.records = WorkspaceRegistrationJournal(jobs, self.inspect, registered)

    async def inspect(self, request: HyperWorkspaceRegistration, path: str) -> DirectorySnapshot:
        return await asyncio.to_thread(
            inspect_directory,
            Path(path),
            self.private,
            allow_missing=request.create_directory,
            base=Path(request.base_path) if request.base_path else None,
        )

    async def accept(self, request: HyperWorkspaceRegistration, key: str) -> MutationResult:
        return await self.records.accept(request, key)

    async def create(self, lease: JobLease, payload: RegistrationPayload) -> DirectoryEffect:
        binding = payload.binding
        operation = await self.operations.register(
            "create_empty_directory",
            {"kind": "create_empty_directory", "source_input_id": payload.request.source_input_id},
            binding.model_dump(mode="json"),
            ExecutionContext(mode="trusted_local"),
            job_id=lease.job.id,
        )
        if operation.status == "succeeded":
            return DirectoryEffect.model_validate(operation.result)
        if operation.status != "not_started":
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN, "Reconcile the earlier directory creation.", 409
            )
        attempt = await self.operations.record_start(
            operation.id, operation.version, authorize=partial(self.records.check, payload=payload)
        )
        try:
            created, identity = await asyncio.to_thread(create_empty_child, binding)
        except DirectoryIdentityUnknown as error:
            await self.operations.record_result(attempt, "unknown", {"message": str(error)})
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Check the directory before retrying creation.",
                409,
            ) from error
        except (ServiceError, OSError) as error:
            await self.operations.record_result(attempt, "failed", {"message": str(error)})
            if isinstance(error, ServiceError):
                raise
            raise directory_error(
                "directory_inaccessible", "The host could not create the specified directory.", 403
            ) from error
        effect = DirectoryEffect(created=created, identity=identity)
        await self.operations.record_result(attempt, "succeeded", effect.model_dump(mode="json"))
        return effect

    async def execute(self, lease: JobLease) -> WorkspaceRegistrationJobResult:
        payload = RegistrationPayload.model_validate(lease.payload)
        before = payload.binding
        await self.records.verify_current(payload)
        verify_binding(before, await self.inspect(payload.request, before.requested))
        effect = (
            await self.create(lease, payload)
            if before.identity is None
            else DirectoryEffect(created=False, identity=before.identity)
        )
        current = await self.inspect(payload.request, before.requested)
        verify_binding(before, current)
        if current.identity != effect.identity:
            raise changed()
        root, vcs, actual = await asyncio.to_thread(inspect_workspace, current.canonical)
        if str(root) != current.canonical or (actual["device"], actual["inode"]) != effect.identity:
            raise changed()
        result = WorkspaceRegistrationJobResult(
            outcome="created" if effect.created else "registered",
            root_path=current.canonical,
            workspace_id=new_id("workspace"),
            source_input_id=payload.request.source_input_id,
        )
        result._identity, result._vcs = effect.identity, vcs
        return result
