"""Versioned logical workspace deletion and durable physical session reclamation."""

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from sqlalchemy import select, update

from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.api.hyperagent import retire_session_bindings
from zeekagent.adapters.storage.api.jobs import JobLease, JobService
from zeekagent.adapters.storage.api.lifecycle_admission import admit_deletion
from zeekagent.adapters.storage.api.lifecycle_records import (
    invalidate_pages,
    retire_replays,
)
from zeekagent.adapters.storage.api.resource_records import (
    configuration_event,
    session_record,
    workspace_record,
)
from zeekagent.adapters.storage.api.resource_scope import require_workspace
from zeekagent.adapters.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import JobResult, SessionDeleteJobResult
from zeekagent.domain.serialization import utc_now


class ResourceLifecycle:
    def __init__(
        self,
        database: Database,
        jobs: JobService,
        artifacts: ArtifactService,
        saver: AsyncSqliteSaver,
        settings: AppSettings,
    ) -> None:
        self.database, self.jobs, self.artifacts = database, jobs, artifacts
        self.saver, self.settings = saver, settings

    async def delete_workspace(self, identifier: str, version: int, key: str) -> MutationResult:
        async def remove(transaction: Transaction) -> MutationResult:
            row = await require_workspace(transaction.connection, identifier)
            if row["version"] != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The workspace version changed.", 412
                )
            ids = list(
                (
                    await transaction.connection.execute(
                        select(sessions.c.id).where(sessions.c.workspace_id == identifier)
                    )
                ).scalars()
            )
            await admit_deletion(transaction, ids, workspace_id=identifier)
            now = utc_now().isoformat()
            await transaction.update_versioned(
                workspaces,
                identifier,
                version,
                {"deleted_at": now, "archived_at": now, "updated_at": now},
            )
            await transaction.connection.execute(
                update(sessions)
                .where(sessions.c.id.in_(ids))
                .values(
                    deleted_at=now, archived_at=now, updated_at=now, version=sessions.c.version + 1
                )
            )
            await retire_session_bindings(transaction, ids)
            await invalidate_pages(transaction)
            await retire_replays(transaction, {identifier, *ids})
            changed_row = (
                (
                    await transaction.connection.execute(
                        select(workspaces).where(workspaces.c.id == identifier)
                    )
                )
                .mappings()
                .one()
            )
            changed = workspace_record(changed_row)
            await configuration_event(transaction, "workspace", changed)
            for item in (
                await transaction.connection.execute(select(sessions).where(sessions.c.id.in_(ids)))
            ).mappings():
                await configuration_event(transaction, "session", session_record(item))
            return MutationResult(status_code=204)

        return await self.database.mutate(
            "DELETE",
            f"/api/v1/workspaces/{identifier}",
            key,
            {},
            remove,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def delete_session(self, identifier: str, version: int, key: str) -> MutationResult:
        async def remove(transaction: Transaction) -> MutationResult:
            row = (
                (
                    await transaction.connection.execute(
                        select(sessions).where(sessions.c.id == identifier)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
            if row["version"] != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The session version changed.", 412)
            if row["deletion_job_id"] is not None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Session cleanup has already been accepted. Inspect or resume its job.",
                    409,
                    details={"job_id": row["deletion_job_id"]},
                )
            await admit_deletion(transaction, [identifier])
            result = await self.jobs.enqueue_in_transaction(
                transaction, "session_delete", {"session_id": identifier}, recovery_policy="restart"
            )
            now = utc_now().isoformat()
            await transaction.update_versioned(
                sessions,
                identifier,
                version,
                {
                    "deleted_at": row["deleted_at"] or now,
                    "archived_at": now,
                    "updated_at": now,
                    "deletion_job_id": result.body["job_id"],
                },
            )
            await retire_session_bindings(transaction, [identifier])
            await invalidate_pages(transaction)
            await retire_replays(transaction, {identifier})
            saved = (
                (
                    await transaction.connection.execute(
                        select(sessions).where(sessions.c.id == identifier)
                    )
                )
                .mappings()
                .one()
            )
            await configuration_event(transaction, "session", session_record(saved))
            return result

        return await self.database.mutate(
            "DELETE",
            f"/api/v1/sessions/{identifier}",
            key,
            {},
            remove,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def execute(self, lease: JobLease) -> JobResult:
        from zeekagent.service.internal.application.session_purge import purge_session

        return await purge_session(self, lease)

    async def publish(self, transaction: Transaction, lease: JobLease, result: JobResult) -> None:
        assert isinstance(result, SessionDeleteJobResult)
        await transaction.connection.execute(
            update(sessions)
            .where(sessions.c.id == result.session_id)
            .values(
                purged_at=utc_now().isoformat(),
                updated_at=utc_now().isoformat(),
                version=sessions.c.version + 1,
            )
        )
