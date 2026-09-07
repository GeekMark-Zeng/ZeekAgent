"""Accept idle-copy captures and review immutable, versioned file proposals."""

from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import insert, select

from zeekagent.application.change_diffs import describe_changes
from zeekagent.application.change_previews import link_contents, publish_diffs
from zeekagent.application.file_mutations import mutated_paths
from zeekagent.application.file_snapshot_records import publish_snapshot
from zeekagent.application.jobs import JobLease, JobService, job_row
from zeekagent.application.working_copies import WorkingCopyService, owned_thread
from zeekagent.configuration.files import load_document
from zeekagent.domain.changes import (
    ChangeFile,
    ChangeFilePage,
    ChangeSet,
    ChangeSetCreate,
    ChangeSetDecision,
    ChangeSetPage,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.jobs import ChangeSetJobResult, JobResult
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.domain.working_copies import WorkingCopy, WorkingCopySettings
from zeekagent.persistence.change_repository import (
    read_changeset,
    read_files,
    save_changeset,
    select_files,
    store_files,
)
from zeekagent.persistence.change_tables import change_files, changesets
from zeekagent.persistence.conversation_tables import workspaces
from zeekagent.persistence.operation_tables import retention_pins
from zeekagent.persistence.pagination import Paginator
from zeekagent.persistence.transactions import Database, MutationResult, Transaction
from zeekagent.persistence.working_copy_tables import file_snapshots, working_copies
from zeekagent.persistence.workspace_capture import CapturedTree, StableCapture
from zeekagent.persistence.workspace_git import CaptureControl


class ChangeSetService:
    def __init__(self, database: Database, copies: WorkingCopyService, jobs: JobService) -> None:
        self.database, self.copies, self.jobs = database, copies, jobs
        self.paginator = Paginator(database)

    async def create(
        self, copy_id: str, body: ChangeSetCreate, version: int, key: str
    ) -> MutationResult:
        async def accept(transaction: Transaction) -> MutationResult:
            value = await transaction.connection.scalar(
                select(working_copies.c.snapshot_json).where(working_copies.c.id == copy_id)
            )
            if value is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Working copy not found.", 404)
            copy = WorkingCopy.model_validate(value)
            if copy.version != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The working copy version changed.", 412
                )
            if body.base_snapshot_id is not None and body.base_snapshot_id != copy.base_snapshot_id:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "Use the copy's current review baseline.", 409
                )
            return await self.jobs.enqueue_in_transaction(
                transaction,
                "changeset",
                {
                    "working_copy_id": copy_id,
                    "base_snapshot_id": copy.base_snapshot_id,
                    "changeset_id": new_id("changeset"),
                    "proposal_snapshot_id": new_id("snapshot"),
                    "refresh_target_base": body.refresh_target_base,
                    "refreshed_snapshot_id": new_id("snapshot")
                    if body.refresh_target_base
                    else None,
                },
                recovery_policy="restart",
            )

        return await self.database.mutate(
            "POST",
            f"/api/v1/working-copies/{copy_id}/changesets",
            key,
            body.model_dump(mode="json"),
            accept,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def execute(self, lease: JobLease) -> JobResult:
        identifier = str(lease.payload["changeset_id"])
        async with self.database.engine.connect() as connection:
            existing = await connection.scalar(
                select(changesets.c.id).where(changesets.c.id == identifier)
            )
            if existing is not None:
                return ChangeSetJobResult(changeset_id=identifier)
            copy = WorkingCopy.model_validate(
                await connection.scalar(
                    select(working_copies.c.snapshot_json).where(
                        working_copies.c.id == lease.payload["working_copy_id"]
                    )
                )
            )
            workspace = (
                (
                    await connection.execute(
                        select(workspaces).where(workspaces.c.id == copy.workspace_id)
                    )
                )
                .mappings()
                .one()
            )
            root = workspace["canonical_root"]
            baseline = await connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == lease.payload["base_snapshot_id"]
                )
            )
        if copy.capture_job_id != lease.job.id or baseline is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The capture reservation or baseline is unavailable.",
                409,
            )
        settings = self.copies.settings.working_copies
        assert isinstance(root, str)
        document = await load_document(Path(root), workspace=True)
        patch = document.settings.get("working_copies", {})
        if not isinstance(patch, dict) or set(patch) - {"exclude"}:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Projects may only add capture exclusions.", 422
            )
        project = WorkingCopySettings.model_validate(patch)
        control = CaptureControl(settings.prepare_timeout_seconds)
        store = self.copies.store
        reference = SnapshotBlob.model_validate(baseline["manifest"])
        tool_paths = await mutated_paths(self.database, copy.id)

        def capture() -> tuple[
            CapturedTree, FileManifest, list[ChangeFile], CapturedTree | None, FileManifest
        ]:
            base_tree = None
            base_reference = reference
            if lease.payload.get("refresh_target_base"):
                base_tree = StableCapture(
                    store,
                    settings,
                    control,
                    project.exclude,
                    include_empty_directories=True,
                    force_include=tool_paths,
                ).capture(
                    Path(root),
                    workspace["root_identity"],
                    expected_git=workspace["vcs_kind"] == "git",
                )
                base_reference = base_tree.manifest
            directory = Path(copy.root_path)
            info = directory.lstat()
            tree = StableCapture(
                store,
                settings,
                control,
                project.exclude,
                include_empty_directories=True,
                force_include=tool_paths,
            ).capture(
                directory,
                {"device": info.st_dev, "inode": info.st_ino},
                expected_git=copy.kind == "worktree",
            )
            base = store.verify(base_reference)
            proposal = store.verify(tree.manifest)
            files = describe_changes(base, proposal, store.blobs.read)
            control.check()
            return tree, proposal, files, base_tree, base

        tree, proposal, files, base_tree, base_manifest = await owned_thread(capture, control)
        if base_tree is not None:
            reference = base_tree.manifest
        await publish_diffs(self.copies, files, identifier, copy.session_id, lease.job.id, control)
        now = utc_now()
        resource = ChangeSet(
            id=identifier,
            created_at=now,
            updated_at=now,
            working_copy_id=copy.id,
            base_snapshot_id=str(
                lease.payload["refreshed_snapshot_id"]
                if base_tree is not None
                else lease.payload["base_snapshot_id"]
            ),
            proposal_snapshot_id=str(lease.payload["proposal_snapshot_id"]),
            digest=content_digest(
                {
                    "base": reference.model_dump(mode="json"),
                    "proposal": tree.manifest.model_dump(mode="json"),
                    "files": [item.model_dump(mode="json") for item in files],
                }
            ),
            status="ready",
            file_count=len(files),
        )
        async with self.database.transaction() as transaction:
            owner = await job_row(transaction, lease.job.id)
            if owner["worker_token"] != lease.token or owner["status"] != "running":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The capture worker lost ownership.", 409
                )
            if base_tree is not None:
                await publish_snapshot(
                    transaction,
                    identifier=resource.base_snapshot_id,
                    workspace_id=copy.workspace_id,
                    session_id=copy.session_id,
                    job_id=lease.job.id,
                    reference=reference,
                    manifest=base_manifest,
                    captured_at=base_tree.captured_at,
                    owner_kind="working_copy",
                    owner_id=copy.id,
                )
                current = WorkingCopy.model_validate(
                    await transaction.connection.scalar(
                        select(working_copies.c.snapshot_json).where(working_copies.c.id == copy.id)
                    )
                )
                if current.base_snapshot_id != str(lease.payload["base_snapshot_id"]):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The review baseline changed during capture.",
                        409,
                    )
                current.initial_snapshot_id = (
                    current.initial_snapshot_id or current.base_snapshot_id
                )
                current.base_snapshot_id = resource.base_snapshot_id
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
            await publish_snapshot(
                transaction,
                identifier=resource.proposal_snapshot_id,
                workspace_id=copy.workspace_id,
                session_id=copy.session_id,
                job_id=lease.job.id,
                reference=tree.manifest,
                manifest=proposal,
                captured_at=tree.captured_at,
                owner_kind="changeset",
                owner_id=identifier,
            )
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="snapshot",
                    target_id=resource.base_snapshot_id,
                    owner_kind="changeset",
                    owner_id=identifier,
                    reason="Immutable review baseline",
                )
            )
            await link_contents(
                transaction, resource.base_snapshot_id, resource.proposal_snapshot_id, files
            )
            await transaction.connection.execute(
                insert(changesets).values(
                    id=identifier,
                    version=1,
                    created_at=now.isoformat(),
                    updated_at=now.isoformat(),
                    working_copy_id=copy.id,
                    workspace_id=copy.workspace_id,
                    session_id=copy.session_id,
                    snapshot_json=resource.model_dump(mode="json"),
                )
            )
            for offset in range(0, len(files), 500):
                await transaction.connection.execute(
                    insert(change_files),
                    [
                        {
                            "changeset_id": identifier,
                            "file_id": item.id,
                            "ordinal": index,
                            "snapshot_json": item.model_dump(mode="json"),
                        }
                        for index, item in enumerate(files[offset : offset + 500], offset)
                    ],
                )
            await transaction.append_event(
                EventDraft(
                    type="changeset.changed",
                    session_id=copy.session_id,
                    job_id=lease.job.id,
                    payload={
                        "changeset_id": identifier,
                        "working_copy_id": copy.id,
                        "version": 1,
                        "digest": resource.digest,
                        "status": resource.status,
                        "file_count": len(files),
                    },
                )
            )
        return ChangeSetJobResult(changeset_id=identifier)

    async def get(self, identifier: str) -> ChangeSet:
        async with self.database.transaction() as transaction:
            return await read_changeset(transaction, identifier)

    async def list(
        self,
        copy_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> ChangeSetPage:
        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            if (
                await transaction.connection.scalar(
                    select(working_copies.c.id).where(working_copies.c.id == copy_id)
                )
                is None
            ):
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Working copy not found.", 404)
            return list(
                (
                    await transaction.connection.execute(
                        select(changesets.c.snapshot_json)
                        .where(changesets.c.working_copy_id == copy_id)
                        .order_by(changesets.c.created_at, changesets.c.id)
                    )
                ).scalars()
            )

        page = await self.paginator.page(
            {"resource": "changesets", "copy_id": copy_id},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return ChangeSetPage.model_validate(page.model_dump())

    async def files(
        self,
        identifier: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> ChangeFilePage:
        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            await read_changeset(transaction, identifier)
            return [
                item.model_dump(mode="json") for item in await read_files(transaction, identifier)
            ]

        page = await self.paginator.page(
            {"resource": "change_files", "changeset_id": identifier},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return ChangeFilePage.model_validate(page.model_dump())

    async def decide(
        self, identifier: str, body: ChangeSetDecision, version: int, key: str
    ) -> MutationResult:
        if body.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree.", 422
            )

        async def decide(transaction: Transaction) -> MutationResult:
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
            if any(item.applied for item in selected):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "Applied files cannot be reviewed again.", 409
                )
            for item in selected:
                item.decision = "accepted" if body.decision == "accept" else "rejected"
            await store_files(transaction, identifier, selected)
            resource.status = (
                "rejected"
                if files and all(item.decision == "rejected" for item in files)
                else "reviewed"
            )
            await save_changeset(transaction, resource)
            return MutationResult(
                status_code=200,
                body=resource.model_dump(mode="json"),
                headers={"ETag": f'"{resource.version}"'},
            )

        return await self.database.mutate(
            "POST",
            f"/api/v1/changesets/{identifier}/decisions",
            key,
            body.model_dump(mode="json"),
            decide,
            semantic_headers={"If-Match": f'"{version}"'},
        )
