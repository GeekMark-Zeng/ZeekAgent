"""Admit explicit repository mutations and reconcile uncertain external results."""

import asyncio
from pathlib import Path

from filelock import AsyncFileLock
from sqlalchemy import insert, select, update

from zeekagent.adapters.engines.langgraph.execution.internal.application.job_approvals import (
    JobApprovalService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.working_copies import (
    WorkingCopyService,
    owned_thread,
)
from zeekagent.adapters.filesystem.api.files import load_document
from zeekagent.adapters.filesystem.api.git_index import refresh_copy_index
from zeekagent.adapters.filesystem.api.git_mutations import (
    execute_git,
    inspect_target,
    plain_root,
    prepare_index,
    verify_target,
)
from zeekagent.adapters.filesystem.api.workspace_capture import StableCapture
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.job_tables import jobs
from zeekagent.adapters.storage.api.jobs import JobLease, JobService, job_row
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots, working_copies
from zeekagent.config import AppSettings
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.git_operations import GitJobPayload, GitOperationCreate, GitTarget
from zeekagent.domain.jobs import GitJobResult
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.operation_receipts import git_receipt
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now
from zeekagent.domain.working_copies import WorkingCopy, WorkingCopySettings
from zeekagent.ports.api.cleanup import complete_cleanup


class GitOperationService:
    def __init__(
        self,
        jobs_service: JobService,
        copies: WorkingCopyService,
        operations: OperationService,
        reviews: JobApprovalService,
        settings: AppSettings,
    ) -> None:
        self.jobs, self.copies, self.operations, self.reviews, self.settings = (
            jobs_service,
            copies,
            operations,
            reviews,
            settings,
        )
        self.database = jobs_service.database
        self.artifacts: ArtifactService = copies.artifacts

    async def target(
        self, workspace_id: str, request: GitOperationCreate
    ) -> tuple[GitTarget, bytes]:
        async with self.database.engine.connect() as connection:
            workspace = (
                (
                    await connection.execute(
                        select(workspaces).where(workspaces.c.id == workspace_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if workspace is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)
            copy = None
            if request.target != workspace_id:
                raw = await connection.scalar(
                    select(working_copies.c.snapshot_json).where(
                        working_copies.c.id == request.target,
                        working_copies.c.workspace_id == workspace_id,
                    )
                )
                if raw is None:
                    raise ServiceError(
                        ErrorCode.RESOURCE_NOT_FOUND,
                        "The Git target is not in this workspace.",
                        404,
                    )
                copy = WorkingCopy.model_validate(raw)
                if copy.kind != "worktree" or copy.status != "ready":
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Git writes require a ready native worktree.",
                        409,
                    )
            root = Path(copy.root_path if copy else workspace["canonical_root"])
        result = await asyncio.to_thread(
            inspect_target,
            root,
            workspace_id,
            request,
            copy_id=copy.id if copy else None,
            session_id=copy.session_id if copy else None,
        )
        if (
            result[0].device,
            result[0].inode,
        ) != (
            workspace["root_identity"]["device"],
            workspace["root_identity"]["inode"],
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The registered workspace directory changed.", 409
            )
        return result

    async def accept(
        self, workspace_id: str, request: GitOperationCreate, key: str
    ) -> MutationResult:
        path = f"/api/v1/workspaces/{workspace_id}/git-operations"
        semantics = request.model_dump(mode="json", exclude_none=True)
        replay = await self.database.replay("POST", path, key, semantics)
        if replay is not None:
            return replay
        target, index = await self.target(workspace_id, request)
        digest = await asyncio.to_thread(self.artifacts.blobs.put, index)
        target.index_artifact_id = new_id("artifact")
        payload = GitJobPayload(request=request, target=target)

        async def admit(transaction: Transaction) -> MutationResult:
            result = await self.jobs.enqueue_in_transaction(
                transaction, "git", payload.model_dump(mode="json"), recovery_policy="reconcile"
            )
            now = utc_now()
            assert target.index_artifact_id is not None
            artifact = Artifact(
                id=target.index_artifact_id,
                created_at=now,
                updated_at=now,
                digest=digest,
                byte_length=len(index),
                media_type="application/octet-stream",
                filename="git-index",
                status="ready",
                content_url=f"/api/v1/artifacts/{target.index_artifact_id}/content",
                origin={"kind": "git_input", "job_id": result.body["job_id"]},
            )
            await transaction.connection.execute(
                insert(artifacts).values(
                    id=artifact.id, snapshot_json=artifact.model_dump(mode="json")
                )
            )
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="artifact",
                    target_id=artifact.id,
                    owner_kind="job",
                    owner_id=result.body["job_id"],
                    reason="Frozen Git index",
                )
            )
            return result

        return await self.database.mutate("POST", path, key, semantics, admit)

    async def save_payload(self, lease: JobLease, payload: GitJobPayload) -> None:
        async with self.database.transaction() as transaction:
            current = await job_row(transaction, lease.job.id)
            if current["worker_token"] != lease.token or current["status"] != "running":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The Git worker lost its lease.", 409
                )
            await transaction.connection.execute(
                update(jobs)
                .where(jobs.c.id == lease.job.id)
                .values(payload_json=payload.model_dump(mode="json"))
            )
            if payload.prepared_index_digest is not None:
                identifier = "artifact_git_index_" + lease.job.id
                if (
                    await transaction.connection.scalar(
                        select(artifacts.c.id).where(artifacts.c.id == identifier)
                    )
                    is None
                ):
                    now = utc_now()
                    artifact = Artifact(
                        id=identifier,
                        created_at=now,
                        updated_at=now,
                        digest=payload.prepared_index_digest,
                        byte_length=payload.prepared_index_bytes or 0,
                        media_type="application/octet-stream",
                        filename="prepared-git-index",
                        status="ready",
                        content_url=f"/api/v1/artifacts/{identifier}/content",
                        origin={"kind": "git_input", "job_id": lease.job.id},
                    )
                    await transaction.connection.execute(
                        insert(artifacts).values(
                            id=identifier, snapshot_json=artifact.model_dump(mode="json")
                        )
                    )
                    await transaction.connection.execute(
                        insert(retention_pins).values(
                            target_kind="artifact",
                            target_id=identifier,
                            owner_kind="job",
                            owner_id=lease.job.id,
                            reason="Prepared Git index",
                        )
                    )

    async def prepare(self, lease: JobLease, payload: GitJobPayload, directory: Path) -> None:
        await self.prepare_payload(payload, directory)
        await self.save_payload(lease, payload)

    async def prepare_payload(self, payload: GitJobPayload, directory: Path) -> None:
        target, request = payload.target, payload.request
        await asyncio.to_thread(verify_target, target, request)
        if request.action == "commit":
            if payload.commit:
                return
            index = await asyncio.to_thread(
                self.artifacts.blobs.read, target.index_digest, target.index_bytes
            )
            paths = None
            exclusions: list[str] = []
            control = CaptureControl(self.settings.working_copies.prepare_timeout_seconds)
            if target.working_copy_id:
                async with self.database.engine.connect() as connection:
                    copy = WorkingCopy.model_validate(
                        await connection.scalar(
                            select(working_copies.c.snapshot_json).where(
                                working_copies.c.id == target.working_copy_id
                            )
                        )
                    )
                    base = await connection.scalar(
                        select(file_snapshots.c.snapshot_json).where(
                            file_snapshots.c.id == copy.base_snapshot_id
                        )
                    )
                assert isinstance(base, dict)
                baseline = await asyncio.to_thread(
                    self.copies.store.verify, SnapshotBlob.model_validate(base["manifest"])
                )
                document = await load_document(Path(target.root), workspace=True)
                project = WorkingCopySettings.model_validate(
                    document.settings.get("working_copies", {})
                )
                exclusions = project.exclude
                capture = StableCapture(
                    self.copies.store, self.settings.working_copies, control, exclusions
                )
                tree = await owned_thread(
                    lambda: capture.capture(
                        Path(target.root),
                        {"device": target.device, "inode": target.inode},
                        expected_git=True,
                    ),
                    control,
                )
                manifest = await asyncio.to_thread(self.copies.store.verify, tree.manifest)
                paths = sorted(
                    {entry.path for entry in baseline.files}
                    | {entry.path for entry in manifest.files}
                )
                payload.copy_snapshot = tree.manifest
            prepared, payload.tree = await owned_thread(
                lambda: prepare_index(target, index, directory, copy_paths=paths, control=control),
                control,
            )
            if payload.copy_snapshot:
                capture = StableCapture(
                    self.copies.store, self.settings.working_copies, control, exclusions
                )
                after = await owned_thread(
                    lambda: capture.capture(
                        Path(target.root),
                        {"device": target.device, "inode": target.inode},
                        expected_git=True,
                    ),
                    control,
                )
                if after.manifest != payload.copy_snapshot:
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT,
                        "The copy changed while preparing the commit.",
                        412,
                    )
            payload.prepared_index_digest = await asyncio.to_thread(
                self.artifacts.blobs.put, prepared
            )
            payload.prepared_index_bytes = len(prepared)
            message_file = directory / "message.txt"
            await asyncio.to_thread(
                message_file.write_text, request.message or "", encoding="utf-8"
            )
            assert payload.tree is not None
            commit = await execute_git(
                target,
                [
                    "commit-tree",
                    payload.tree,
                    *(["-p", target.head] if target.head != "unborn" else []),
                    "-F",
                    str(message_file),
                ],
                timeout_seconds=self.settings.limits.tool_timeout_seconds,
            )
            payload.commit = commit.decode("ascii").strip()
        elif target.remote_head is None:
            assert target.remote_url is not None
            value = await execute_git(
                target,
                ["ls-remote", "--refs", target.remote_url, "refs/heads/" + request.branch],
                timeout_seconds=self.settings.limits.tool_timeout_seconds,
            )
            target.remote_head = value.decode("ascii").split()[0] if value.strip() else "absent"
            if request.action == "pull" and target.remote_head == "absent":
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "The selected remote branch does not exist.", 404
                )

    async def execute(self, lease: JobLease) -> GitJobResult:
        async with self.database.engine.connect() as connection:
            payload = GitJobPayload.model_validate(
                await connection.scalar(
                    select(jobs.c.payload_json).where(jobs.c.id == lease.job.id)
                )
            )
        directory = self.settings.data_dir / "git-jobs" / lease.job.id
        await asyncio.to_thread(plain_root, self.settings.data_dir)
        for existing in (directory.parent, directory):
            if existing.exists() or existing.is_symlink():
                await asyncio.to_thread(plain_root, existing)
        await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
        lock_path = (
            self.settings.data_dir
            / "git-jobs"
            / (sha256_hex(payload.target.common_directory) + ".lock")
        )
        async with AsyncFileLock(lock_path, timeout=30):
            if (
                not payload.commit
                and payload.request.action == "commit"
                or payload.request.action != "commit"
                and payload.target.remote_head is None
            ):
                await self.prepare(lease, payload, directory)
            request, target = payload.request, payload.target
            operation = await self.operations.register(
                "git-" + request.action,
                {
                    "tool": "git_" + request.action,
                    "request": request.model_dump(mode="json"),
                    "tree": payload.tree,
                    "commit": payload.commit,
                },
                {
                    "workspace_id": target.workspace_id,
                    "root": target.root,
                    "branch": request.branch,
                    "expected_head": target.head,
                    "remote_url": target.remote_url,
                    "remote_head": target.remote_head,
                },
                ExecutionContext(mode="trusted_local", working_copy_id=target.working_copy_id),
                job_id=lease.job.id,
            )
            if (
                operation.status == "not_started"
                and request.force
                and request.branch in {"main", "master"}
            ):
                await self.reviews.review(lease, operation.id, high_risk=True)
            return await self.apply(payload, operation)

    async def apply(self, payload: GitJobPayload, operation: Operation) -> GitJobResult:
        request, target = payload.request, payload.target
        if operation.status == "succeeded":
            try:
                result = git_receipt(operation.result, operation.id, payload)
            except ValueError:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The reconciled Git result has another scope.",
                    409,
                ) from None
            return await self.finish_index(payload, result)
        if operation.status != "not_started":
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the previous Git operation before continuing.",
                409,
                details={"operation_id": operation.id},
            )
        await asyncio.to_thread(verify_target, target, request)
        if request.action == "pull":
            status = await execute_git(
                target, ["status", "--porcelain=v1", "--untracked-files=all"]
            )
            if status:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Pull requires a clean index and working tree.",
                    409,
                )
        effect = await self.operations.record_start(operation.id, operation.version)
        try:
            if request.action == "commit":
                assert payload.commit is not None
                ref = "refs/heads/" + request.branch if target.local_branch else "HEAD"
                expected = target.head if target.head != "unborn" else "0" * len(payload.commit)
                await execute_git(
                    target,
                    [
                        "update-ref",
                        *(["--no-deref"] if target.local_branch is None else []),
                        "-m",
                        "ZeekAgent reviewed commit",
                        ref,
                        payload.commit,
                        expected,
                    ],
                )
                head = payload.commit
            elif request.action == "push":
                assert target.remote_url is not None
                assert target.remote_head is not None
                flags = (
                    [
                        "--force-with-lease=refs/heads/"
                        + request.branch
                        + ":"
                        + (target.remote_head if target.remote_head != "absent" else "")
                    ]
                    if request.force
                    else []
                )
                await execute_git(
                    target,
                    [
                        "push",
                        "--porcelain",
                        "--no-verify",
                        *flags,
                        target.remote_url,
                        target.head + ":refs/heads/" + request.branch,
                    ],
                    timeout_seconds=self.settings.limits.tool_timeout_seconds,
                )
                head = target.head
            else:
                assert target.remote_url is not None
                assert target.remote_head is not None and target.remote_head != "absent"
                await execute_git(
                    target,
                    [
                        "fetch",
                        "--no-tags",
                        "--no-recurse-submodules",
                        target.remote_url,
                        target.remote_head,
                    ],
                    timeout_seconds=self.settings.limits.tool_timeout_seconds,
                )
                await execute_git(
                    target,
                    ["merge", "--ff-only", "--no-edit", "--no-autostash", target.remote_head],
                    timeout_seconds=self.settings.limits.tool_timeout_seconds,
                )
                head = (await execute_git(target, ["rev-parse", "HEAD"])).decode("ascii").strip()
            result = GitJobResult(operation_id=operation.id, head=head, branch=request.branch)
        except BaseException as error:
            await complete_cleanup(self.operations.record_result(effect, "unknown", None))
            if not isinstance(error, Exception):
                raise
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "The Git outcome requires reconciliation before retrying.",
                409,
                details={"operation_id": operation.id},
            ) from None
        await self.operations.record_result(effect, "succeeded", result.model_dump(mode="json"))
        return await self.finish_index(payload, result)

    async def finish_index(self, payload: GitJobPayload, result: GitJobResult) -> GitJobResult:
        if payload.request.action != "commit" or payload.target.working_copy_id is None:
            return result
        assert (
            payload.prepared_index_digest is not None and payload.prepared_index_bytes is not None
        )
        prepared = await asyncio.to_thread(
            self.artifacts.blobs.read, payload.prepared_index_digest, payload.prepared_index_bytes
        )
        if not await asyncio.to_thread(refresh_copy_index, payload.target, prepared):
            result = result.model_copy(
                update={
                    "diagnostics": [
                        Diagnostic(
                            code="git_index_preserved",
                            severity="warning",
                            message=(
                                "The commit succeeded; an independently changed or locked "
                                "index was preserved."
                            ),
                        )
                    ]
                }
            )
        return result
