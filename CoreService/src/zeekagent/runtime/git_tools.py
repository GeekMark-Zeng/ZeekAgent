"""Execute explicitly reviewed Git mutations through the shared repository service."""

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Any

from filelock import AsyncFileLock
from langchain_core.tools import StructuredTool
from sqlalchemy import insert, select

from zeekagent.application.approvals import ApprovalService
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.application.git_operations import GitOperationService
from zeekagent.application.job_approvals import JobApprovalService
from zeekagent.application.jobs import JobService
from zeekagent.application.operations import OperationService
from zeekagent.application.working_copies import WorkingCopyService
from zeekagent.configuration.session_permissions import current_permissions
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.git_operations import GitJobPayload, GitOperationCreate, GitTarget
from zeekagent.domain.git_tools import GitCommitInput, GitPullInput, GitPushInput
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.serialization import sha256_hex, utc_now
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.integrations.git_mutations import execute_git, plain_root, verify_target
from zeekagent.integrations.git_read_view import metadata_bytes
from zeekagent.persistence.artifact_tables import artifacts
from zeekagent.persistence.change_tables import apply_owners
from zeekagent.persistence.conversation_tables import workspaces
from zeekagent.persistence.operation_tables import operations, retention_pins
from zeekagent.persistence.process_tables import processes
from zeekagent.persistence.workspace_git import CaptureControl, git
from zeekagent.runtime.cleanup import complete_cleanup
from zeekagent.runtime.human_tools import review_operation

if TYPE_CHECKING:
    from zeekagent.runtime.file_tools import FileToolMiddleware


class GitTools:
    def __init__(self, parent: "FileToolMiddleware") -> None:
        self.parent = parent
        self.database = parent.journal.database
        self.artifacts = ArtifactService(self.database, parent.settings)
        self.operations = OperationService(self.database, self.artifacts)
        self.reviews = ApprovalService(self.database)
        jobs = JobService(self.database)
        copies = WorkingCopyService(self.database, parent.settings, jobs, self.artifacts)
        self.service = GitOperationService(
            jobs, copies, self.operations, JobApprovalService(jobs, self.reviews), parent.settings
        )

    def register(self, copy: WorkingCopy) -> None:
        configuration = self.parent.configuration
        if (
            configuration.file_tool_version < 23
            or configuration.policy_mode != "build"
            or configuration.delegated_write_paths not in (None, ["."])
            or copy.kind != "worktree"
        ):
            return
        for name, schema, description in (
            (
                "git_commit",
                GitCommitInput,
                "Commit eligible files in the current working directory "
                "after explicit user review. "
                "Use the actual current branch, or HEAD only when detached.",
            ),
            (
                "git_push",
                GitPushInput,
                "Push the current repository's exact HEAD to an explicit configured remote "
                "and named branch "
                "after user review. Force uses an exact remote-head lease.",
            ),
            (
                "git_pull",
                GitPullInput,
                "Fetch and fast-forward the clean repository "
                "to an explicit configured remote branch "
                "after user review. Conflicts and dirty files stop the operation.",
            ),
        ):
            if any(
                limit.permission not in {"workspace_full", "full"}
                or limit.allowed_tools is not None
                and name not in limit.allowed_tools
                for limit in self.parent.frozen.limits("frozen")
            ):
                continue

            async def execute(
                call: FileMutationCall, args: dict[str, Any], tool: str = name
            ) -> Any:
                return await self.execute(tool, args, call)

            self.parent.external[name] = execute
            self.parent.tools.append(
                StructuredTool.from_function(
                    coroutine=self.parent.executor(name),
                    name=name,
                    description=description,
                    args_schema=schema,
                )
            )

    async def authorize(self, name: str, call: FileMutationCall) -> WorkingCopy:
        parent = self.parent
        await parent.authorize(name, {})
        live = await current_permissions(
            parent.resolver, parent.configuration, parent.run.session_id, parent.frozen
        )
        live.agent = await parent.agent_policy.current_limit(name)
        if any(
            limit.permission not in {"workspace_full", "full"}
            or limit.allowed_tools is not None
            and name not in limit.allowed_tools
            for limit in (*parent.frozen.limits("frozen"), *live.limits("live"))
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Git writes exceed current permissions.", 403
            )
        copy = await parent.copy()
        if copy is None or copy.id != parent.copy_id or copy.kind != "worktree":
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The managed Git copy changed.", 403)
        async with self.database.engine.connect() as connection:
            job = await connection.scalar(
                select(apply_owners.c.job_id).where(
                    apply_owners.c.workspace_id == copy.workspace_id
                )
            )
            process = await connection.scalar(
                select(processes.c.id)
                .where(
                    processes.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                    == copy.id,
                    processes.c.status.in_(
                        ["starting", "running", "stopping", "recovery_required"]
                    ),
                )
                .limit(1)
            )
            unknown = await connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                    == copy.id,
                    operations.c.status.in_(["running", "unknown"]),
                    operations.c.logical_key != call.logical_key,
                )
                .limit(1)
            )
        if job is not None or process is not None:
            raise ServiceError(
                ErrorCode.SESSION_BUSY,
                "A repository job or process must finish before Git writes.",
                409,
            )
        if unknown is not None:
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the copy's pending effect first.",
                409,
                details={"recovery_required": True, "operation_id": unknown},
            )
        return copy

    async def verify_owner(self, copy: WorkingCopy, target: GitTarget) -> None:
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

        def verify() -> None:
            root = Path(workspace["canonical_root"])
            identity = plain_root(root)
            if (identity.st_dev, identity.st_ino) != (
                workspace["root_identity"]["device"],
                workspace["root_identity"]["inode"],
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The workspace identity changed.", 403
                )
            import os

            raw = Path(
                os.fsdecode(
                    git(root, ["rev-parse", "--git-common-dir"], CaptureControl(20)).strip()
                )
            )
            common = (raw if raw.is_absolute() else root / raw).resolve()
            if copy.storage_mode == "workspace":
                actual = Path(
                    os.fsdecode(
                        git(root, ["rev-parse", "--absolute-git-dir"], CaptureControl(20)).strip()
                    )
                )
                if (
                    Path(copy.root_path) != root
                    or common != Path(target.common_directory)
                    or actual.resolve() != Path(target.git_directory).resolve()
                ):
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "The workspace Git metadata changed.", 403
                    )
                return
            backlink = Path(
                os.fsdecode(metadata_bytes(Path(target.git_directory) / "gitdir", 4096).strip())
            )
            if (
                common != Path(target.common_directory)
                or backlink.absolute() != Path(copy.root_path) / ".git"
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The Git metadata is outside the registered repository.",
                    403,
                )

        await asyncio.to_thread(verify)

    async def pin_inputs(self, payload: GitJobPayload, key: str) -> None:
        if payload.prepared_index_digest is None:
            return
        identifier = "artifact_git_index_" + sha256_hex({"run": self.parent.run.id, "key": key})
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
            origin={
                "kind": "git_input",
                "run_id": self.parent.run.id,
                "session_id": self.parent.run.session_id,
            },
        )
        async with self.database.transaction() as transaction:
            existing = await transaction.connection.scalar(
                select(artifacts.c.snapshot_json).where(artifacts.c.id == identifier)
            )
            if existing is not None:
                if Artifact.model_validate(existing).digest != artifact.digest:
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT, "The prepared Git input changed.", 412
                    )
                return
            await transaction.connection.execute(
                insert(artifacts).values(
                    id=identifier, snapshot_json=artifact.model_dump(mode="json")
                )
            )
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="artifact",
                    target_id=identifier,
                    owner_kind="run",
                    owner_id=self.parent.run.id,
                    reason="Reviewed Git index",
                )
            )

    async def remote_head(self, payload: GitJobPayload, call: FileMutationCall) -> None:
        request, target = payload.request, payload.target
        if request.action == "commit":
            return
        probe = await self.operations.find_run_operation(
            self.parent.run.id, call.logical_key + ":remote"
        )
        scope = {"remote_url": target.remote_url, "branch": request.branch, "root": target.root}
        if probe is not None and probe.target != scope:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The remote target changed after its review.", 403
            )
        if probe is None:
            probe = await self.operations.register(
                call.logical_key + ":remote",
                {"tool": "git_" + request.action, "phase": "read_remote_head"},
                {"remote_url": target.remote_url, "branch": request.branch, "root": target.root},
                ExecutionContext(
                    mode=self.parent.configuration.execution_mode,
                    working_copy_id=target.working_copy_id,
                ),
                run_id=self.parent.run.id,
                generation=self.parent.run.generation,
                invocation_id=self.parent.observer.invocation_id,
            )
        await review_operation(self.reviews, probe, high_risk=False)
        await self.authorize("git_" + request.action, call)
        if probe.status == "succeeded":
            observed = probe.result.get("remote_head") if isinstance(probe.result, dict) else None
            if not isinstance(observed, str):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The saved remote observation is invalid.", 409
                )
            if request.action == "pull" and observed == "absent":
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "The remote branch does not exist.", 404
                )
            target.remote_head = observed
            return
        if probe.status != "not_started":
            if probe.status == "failed":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "The remote observation failed; make a new tool call to retry it.",
                    503,
                )
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the remote observation first.",
                409,
                details={"operation_id": probe.id, "recovery_required": True},
            )
        await asyncio.to_thread(verify_target, target, request)
        lease = await self.operations.record_start(probe.id, probe.version)
        try:
            assert target.remote_url is not None
            raw = await execute_git(
                target,
                ["ls-remote", "--refs", target.remote_url, "refs/heads/" + request.branch],
                timeout_seconds=self.parent.settings.limits.tool_timeout_seconds,
            )
            target.remote_head = raw.decode("ascii").split()[0] if raw.strip() else "absent"
            await self.operations.record_result(
                lease, "succeeded", {"remote_head": target.remote_head}
            )
        except BaseException:
            await complete_cleanup(self.operations.record_result(lease, "failed", None))
            raise
        if request.action == "pull" and target.remote_head == "absent":
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "The remote branch does not exist.", 404
            )

    async def execute(
        self, name: str, args: dict[str, Any], call: FileMutationCall
    ) -> dict[str, Any]:
        async with self.parent.file_lock:
            copy = await self.authorize(name, call)
            request = GitOperationCreate.model_validate(
                {"action": name[4:], "target": copy.id, **args}
            )
            previous = await self.operations.find_run_operation(
                self.parent.run.id, call.logical_key
            )
            if previous is not None:
                payload = GitJobPayload.model_validate(previous.normalized_action["prepared"])
                if payload.request != request:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The Git proposal changed during recovery.",
                        409,
                    )
                target = payload.target
            else:
                target, index = await self.service.target(copy.workspace_id, request)
                await asyncio.to_thread(self.artifacts.blobs.put, index)
                payload = GitJobPayload(request=request, target=target)
            await self.verify_owner(copy, target)
            directory = self.parent.settings.data_dir / "git-jobs"
            await asyncio.to_thread(plain_root, self.parent.settings.data_dir)
            if directory.exists() or directory.is_symlink():
                await asyncio.to_thread(plain_root, directory)
            await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(plain_root, directory)
            async with AsyncFileLock(
                directory / (sha256_hex(target.common_directory) + ".lock"), timeout=30
            ):
                await self.remote_head(payload, call)
                if previous is None:
                    prepared = directory / (
                        "run_" + sha256_hex({"run": self.parent.run.id, "key": call.logical_key})
                    )
                    if prepared.exists() or prepared.is_symlink():
                        await asyncio.to_thread(plain_root, prepared)
                    await asyncio.to_thread(prepared.mkdir, exist_ok=True)
                    await asyncio.to_thread(plain_root, prepared)
                    await self.service.prepare_payload(payload, prepared)
                    await self.pin_inputs(payload, call.logical_key)
                    previous = await self.operations.register(
                        call.logical_key,
                        {"tool": name, "prepared": payload.model_dump(mode="json")},
                        {
                            "workspace_id": copy.workspace_id,
                            "root": target.root,
                            "branch": request.branch,
                            "expected_head": target.head,
                            "remote_url": target.remote_url,
                            "remote_head": target.remote_head,
                        },
                        ExecutionContext(
                            mode=self.parent.configuration.execution_mode, working_copy_id=copy.id
                        ),
                        run_id=self.parent.run.id,
                        generation=self.parent.run.generation,
                        invocation_id=self.parent.observer.invocation_id,
                    )
                call.operation = previous
                await review_operation(self.reviews, previous, high_risk=True)
                await self.authorize(name, call)
                await self.verify_owner(copy, target)
                from zeekagent.runtime.workflow_guidance import (
                    guard_proposal,
                    inline_guidance_enabled,
                )

                if (
                    self.parent.configuration.inline_workflow_guidance
                    or self.parent.configuration.tracks_workflow_guidance
                ):
                    await guard_proposal(
                        self.database,
                        self.parent.run,
                        call.source_message_id,
                        apply_pending=await inline_guidance_enabled(
                            self.database, self.parent.run, self.parent.configuration
                        ),
                    )
                try:
                    result = await self.service.apply(payload, previous)
                except BaseException as error:
                    await complete_cleanup(self.operations.quarantine(previous.id))
                    call.operation = await self.operations.get(previous.id)
                    if isinstance(error, Exception) and call.operation.status in {
                        "running",
                        "unknown",
                        "succeeded",
                    }:
                        raise ServiceError(
                            ErrorCode.OPERATION_RESULT_UNKNOWN,
                            "The Git effect or its result requires reconciliation "
                            "before continuing.",
                            409,
                            details={"recovery_required": True, "operation_id": previous.id},
                        ) from None
                    raise
                call.operation = await self.operations.get(previous.id)
                return result.model_dump(mode="json")
