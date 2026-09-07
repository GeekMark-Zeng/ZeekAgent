"""Apply an explicitly accepted frozen selection with per-item effect reconciliation."""

import asyncio
from functools import partial
from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.application.change_diffs import advance_baseline, manifest_states, target_states
from zeekagent.application.file_snapshot_records import publish_snapshot
from zeekagent.application.jobs import JobLease, JobService, job_event, job_row
from zeekagent.application.operations import OperationService
from zeekagent.application.working_copies import WorkingCopyService, owned_thread
from zeekagent.domain.changes import ChangeFile, ChangeSetAbandon, ChangeSetApply
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.jobs import ApplyFileResult, ApplyJobResult, Job, JobResult
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.persistence.change_apply_files import (
    apply_item,
    check_item,
    check_root,
    ordered_items,
    preflight,
)
from zeekagent.persistence.change_repository import (
    read_changeset,
    read_files,
    select_files,
    store_files,
)
from zeekagent.persistence.conversation_tables import workspaces
from zeekagent.persistence.job_tables import jobs
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.transactions import Database, MutationResult, Transaction
from zeekagent.persistence.working_copy_tables import file_snapshots, working_copies


class ChangeApplyService:
    def __init__(
        self,
        database: Database,
        copies: WorkingCopyService,
        jobs: JobService,
        operations: OperationService,
    ) -> None:
        self.database, self.copies, self.jobs, self.operations = database, copies, jobs, operations

    async def accept(
        self, identifier: str, body: ChangeSetApply, version: int, key: str
    ) -> MutationResult:
        if body.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree.", 422
            )
        prepared: tuple[str, FileManifest] | None = None

        async def prepare() -> None:
            nonlocal prepared
            async with self.database.transaction() as transaction:
                resource = await read_changeset(transaction, identifier)
                copy = WorkingCopy.model_validate(
                    await transaction.connection.scalar(
                        select(working_copies.c.snapshot_json).where(
                            working_copies.c.id == resource.working_copy_id
                        )
                    )
                )
                value = await transaction.connection.scalar(
                    select(file_snapshots.c.snapshot_json).where(
                        file_snapshots.c.id == copy.base_snapshot_id
                    )
                )
            assert isinstance(value, dict)
            manifest = await asyncio.to_thread(
                self.copies.store.verify, SnapshotBlob.model_validate(value["manifest"])
            )
            prepared = copy.base_snapshot_id, manifest

        async def accept(transaction: Transaction) -> MutationResult:
            assert prepared is not None
            resource = await read_changeset(transaction, identifier)
            if resource.version != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The ChangeSet version changed.", 412
                )
            if resource.digest != body.changeset_digest or resource.active_job_id is not None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The proposal changed or is being applied.", 409
                )
            files = await read_files(transaction, identifier)
            selected = select_files(files, body.selection)
            if not selected or any(
                item.decision != "accepted" or item.applied for item in selected
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "Select accepted, unapplied files.", 409
                )
            satisfied = {item.id for item in selected} | {item.id for item in files if item.applied}
            missing = {
                dependency for item in selected for dependency in item.dependency_file_ids
            } - satisfied
            if missing:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Select the required parent and child changes together.",
                    409,
                    details={"file_ids": [value for value in sorted(missing)]},
                )
            expected = target_states(selected)
            if body.expected_target_states != expected:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "Supply all reviewed old and new path states exactly.",
                    422,
                )
            copy = WorkingCopy.model_validate(
                await transaction.connection.scalar(
                    select(working_copies.c.snapshot_json).where(
                        working_copies.c.id == resource.working_copy_id
                    )
                )
            )
            current = manifest_states(prepared[1])
            if copy.base_snapshot_id != prepared[0] or any(
                current.get(path) != state for path, state in expected.items()
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The selected paths have a newer applied baseline.",
                    409,
                )
            return await self.jobs.enqueue_in_transaction(
                transaction,
                "apply",
                {
                    "working_copy_id": copy.id,
                    "changeset_id": identifier,
                    "changeset_digest": resource.digest,
                    "base_snapshot_id": copy.base_snapshot_id,
                    "next_snapshot_id": new_id("snapshot"),
                    "files": [item.model_dump(mode="json") for item in ordered_items(selected)],
                },
                recovery_policy="reconcile",
            )

        return await self.database.mutate(
            "POST",
            f"/api/v1/changesets/{identifier}/apply",
            key,
            body.model_dump(mode="json"),
            accept,
            prepare=prepare,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def abandon(
        self, identifier: str, body: ChangeSetAbandon, version: int, key: str
    ) -> MutationResult:
        if body.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree.", 422
            )

        async def accept(transaction: Transaction) -> MutationResult:
            resource = await read_changeset(transaction, identifier)
            if resource.version != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The ChangeSet version changed.", 412
                )
            if resource.digest != body.changeset_digest or resource.active_job_id is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "There is no matching interrupted apply to abandon.",
                    409,
                )
            row = await job_row(transaction, resource.active_job_id)
            job = Job.model_validate(row["snapshot_json"])
            if job.status not in {"failed", "recovery_required"}:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Only an interrupted apply can be abandoned.",
                    409,
                )
            values = (
                (
                    await transaction.connection.execute(
                        select(operations.c.snapshot_json).where(operations.c.job_id == job.id)
                    )
                )
                .scalars()
                .all()
            )
            completed: list[JsonValue] = []
            for value in values:
                if value["status"] in {"running", "unknown"}:
                    raise ServiceError(
                        ErrorCode.OPERATION_RESULT_UNKNOWN,
                        "Reconcile every unknown effect before abandoning apply.",
                        409,
                    )
                if value["status"] == "succeeded":
                    item = ChangeFile.model_validate(value["normalized_action"]["file"])
                    if value["result"] != {
                        "file_id": item.id,
                        "status": "applied",
                        "after_state": item.after_state.model_dump(mode="json")
                        if item.after_state
                        else None,
                    }:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "The file receipt does not match its proposal.",
                            409,
                        )
                    completed.append(item.id)
            cancelled = job.model_copy(
                update={"version": job.version + 1, "updated_at": utc_now(), "status": "cancelled"}
            )
            await transaction.update_versioned(
                jobs,
                job.id,
                job.version,
                {
                    "status": "cancelled",
                    "worker_token": None,
                    "updated_at": cancelled.updated_at.isoformat(),
                    "snapshot_json": cancelled.model_dump(mode="json"),
                },
            )
            await job_event(transaction, cancelled)
            payload = dict(row["payload_json"])
            payload.update(
                finalize_only=True, completed_file_ids=completed, abandoned_job_id=job.id
            )
            return await self.jobs.enqueue_in_transaction(
                transaction, "apply", payload, recovery_policy="restart"
            )

        return await self.database.mutate(
            "POST",
            f"/api/v1/changesets/{identifier}/abandon",
            key,
            body.model_dump(mode="json"),
            accept,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def execute(self, lease: JobLease) -> JobResult:
        values = lease.payload["files"]
        assert isinstance(values, list)
        files = [ChangeFile.model_validate(value) for value in values]
        copy = await self.copies.get(str(lease.payload["working_copy_id"]))
        if lease.payload.get("finalize_only"):
            values = lease.payload["completed_file_ids"]
            assert isinstance(values, list)
            finalized = [item for item in files if item.id in values]
            if finalized:
                await self.advance(lease, copy, finalized)
            return ApplyJobResult(
                changeset_id=str(lease.payload["changeset_id"]),
                status="applied"
                if len(finalized) == len(files)
                else "partially_applied"
                if finalized
                else "conflict",
                files=[
                    ApplyFileResult(
                        file_id=item.id,
                        status="applied" if item in finalized else "not_applied",
                        observed_hash=item.after_hash if item in finalized else None,
                    )
                    for item in files
                ],
            )
        async with self.database.engine.connect() as connection:
            workspace = (
                (
                    await connection.execute(
                        select(workspaces).where(workspaces.c.id == copy.workspace_id)
                    )
                )
                .mappings()
                .one()
            )
        root = Path(workspace["canonical_root"])
        from zeekagent.persistence.workspace_git import CaptureControl

        control = CaptureControl(self.copies.settings.working_copies.prepare_timeout_seconds)
        journal = {}
        completed: list[ChangeFile] = []
        results: list[ApplyFileResult] = []
        for item in files:
            operation = await self.operations.register(
                item.id,
                {
                    "tool": "apply_reviewed_change",
                    "changeset_id": lease.payload["changeset_id"],
                    "changeset_digest": lease.payload["changeset_digest"],
                    "file": item.model_dump(mode="json"),
                },
                {
                    "workspace_id": copy.workspace_id,
                    "root_path": str(root),
                    "path": item.path,
                    "old_path": item.old_path,
                },
                ExecutionContext(mode="trusted_local", working_copy_id=copy.id),
                job_id=lease.job.id,
            )
            journal[item.id] = operation
            if operation.status == "succeeded":
                expected: dict[str, JsonValue] = {
                    "file_id": item.id,
                    "status": "applied",
                    "after_state": item.after_state.model_dump(mode="json")
                    if item.after_state
                    else None,
                }
                if operation.result != expected:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The reconciled file receipt does not match the proposal.",
                        409,
                    )
                completed.append(item)
                results.append(
                    ApplyFileResult(
                        file_id=item.id, status="applied", observed_hash=item.after_hash
                    )
                )
            elif operation.status != "not_started":
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile this file operation before continuing.",
                    409,
                )
        pending = [item for item in files if item not in completed]

        def inspect() -> set[str]:
            try:
                check_root(root, workspace["root_identity"])
            except (OSError, ServiceError):
                return {item.id for item in pending}
            for item in pending:
                if item.after_state and item.after_state.kind == "file":
                    assert (
                        item.after_state.digest is not None
                        and item.after_state.byte_length is not None
                    )
                    self.copies.store.blobs.read(
                        item.after_state.digest, item.after_state.byte_length
                    )
            return preflight(root, pending, self.copies.store.blobs.max_bytes)

        conflicts = await owned_thread(inspect, control) if pending else set()
        if not conflicts:
            for item in pending:
                try:
                    await owned_thread(
                        partial(check_item, root, item, self.copies.store.blobs.max_bytes),
                        control,
                    )
                except (ServiceError, OSError):
                    conflicts.add(item.id)
                    break
                operation = journal[item.id]
                effect = await self.operations.record_start(operation.id, operation.version)
                try:
                    await owned_thread(
                        partial(
                            apply_item,
                            root,
                            workspace["root_identity"],
                            item,
                            self.copies.store.blobs,
                            control,
                        ),
                        control,
                    )
                    await self.operations.record_result(
                        effect,
                        "succeeded",
                        {
                            "file_id": item.id,
                            "status": "applied",
                            "after_state": item.after_state.model_dump(mode="json")
                            if item.after_state
                            else None,
                        },
                    )
                except BaseException as error:
                    observed = await self.operations.get(operation.id)
                    if observed.status == "running":
                        await self.operations.record_result(effect, "unknown", None)
                    if isinstance(error, asyncio.CancelledError):
                        raise
                    if not isinstance(error, Exception):
                        raise
                    raise ServiceError(
                        ErrorCode.OPERATION_RESULT_UNKNOWN,
                        "The file operation may be partial; reconcile both paths before retrying.",
                        409,
                        details={"operation_id": operation.id, "file_id": item.id},
                    ) from None
                completed.append(item)
                results.append(
                    ApplyFileResult(
                        file_id=item.id, status="applied", observed_hash=item.after_hash
                    )
                )
        done_ids = {item.id for item in completed}
        results.extend(
            ApplyFileResult(
                file_id=item.id, status="conflict" if item.id in conflicts else "not_applied"
            )
            for item in files
            if item.id not in done_ids
        )
        if completed:
            await self.advance(lease, copy, completed)
        return ApplyJobResult(
            changeset_id=str(lease.payload["changeset_id"]),
            status="applied"
            if len(completed) == len(files)
            else "partially_applied"
            if completed
            else "conflict",
            files=results,
        )

    async def advance(self, lease: JobLease, copy: WorkingCopy, files: list[ChangeFile]) -> None:
        prefix = str(lease.payload["next_snapshot_id"]) + "_"
        snapshot_id = prefix + content_digest([item.id for item in files])[7:]
        async with self.database.engine.connect() as connection:
            baseline = await connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == lease.payload["base_snapshot_id"]
                )
            )

        assert isinstance(baseline, dict)

        def build() -> tuple[FileManifest, SnapshotBlob]:
            manifest = advance_baseline(
                self.copies.store.verify(SnapshotBlob.model_validate(baseline["manifest"])), files
            )
            return manifest, self.copies.store.publish(
                manifest.files, directories=manifest.directories
            )

        manifest, reference = await asyncio.to_thread(build)
        async with self.database.transaction() as transaction:
            owner = await job_row(transaction, lease.job.id)
            if owner["worker_token"] != lease.token:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The apply worker lost ownership.", 409
                )
            await publish_snapshot(
                transaction,
                identifier=snapshot_id,
                workspace_id=copy.workspace_id,
                session_id=copy.session_id,
                job_id=lease.job.id,
                reference=reference,
                manifest=manifest,
                captured_at=utc_now(),
                owner_kind="working_copy",
                owner_id=copy.id,
            )
            current = WorkingCopy.model_validate(
                await transaction.connection.scalar(
                    select(working_copies.c.snapshot_json).where(working_copies.c.id == copy.id)
                )
            )
            if current.base_snapshot_id != str(
                lease.payload["base_snapshot_id"]
            ) and not current.base_snapshot_id.startswith(prefix):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The copy baseline changed during apply.", 409
                )
            current.initial_snapshot_id = current.initial_snapshot_id or current.base_snapshot_id
            current.base_snapshot_id = snapshot_id
            current.version += 1
            current.updated_at = utc_now()
            await transaction.update_versioned(
                working_copies,
                copy.id,
                current.version - 1,
                {
                    "updated_at": current.updated_at.isoformat(),
                    "snapshot_json": current.model_dump(mode="json"),
                },
            )
            for item in files:
                item.applied = True
            await store_files(transaction, str(lease.payload["changeset_id"]), files)
