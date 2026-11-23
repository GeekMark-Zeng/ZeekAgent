"""Bind host management jobs to the original user instruction and its live authority."""

import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import insert, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_workspace_registration import (
    DirectorySnapshot,
    HyperWorkspaceRegistration,
    RegistrationPayload,
    WorkspaceRegistrationJobResult,
    authorized_path,
    changed,
    directory_error,
    verify_binding,
)
from zeekagent.domain.jobs import JobAccepted, JobResult
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.resources import WorkspaceCreate
from zeekagent.domain.serialization import sha256_hex, utc_now
from zeekagent.modules.storage.api.workspace_profiles import insert_workspace
from zeekagent.modules.storage.internal.application.jobs import JobLease, JobService
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import require_activation
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    transitions,
)
from zeekagent.modules.storage.internal.persistence.transactions import Transaction, database_epoch


@dataclass(frozen=True)
class DirectoryAuthority:
    objective: str
    revision: int
    control_epoch: int
    activation_epoch: int
    path: str


async def authorize(
    connection: AsyncConnection, request: HyperWorkspaceRegistration
) -> DirectoryAuthority:
    if await database_epoch(connection) != request.database_epoch:
        raise directory_error(
            "database_epoch_changed", "The database was restored. Reload this objective.", 409
        )
    activation = await require_activation(connection)
    row = (
        await connection.execute(
            select(
                inputs.c.objective_id,
                inputs.c.input_revision,
                inputs.c.text,
                inputs.c.request_epoch,
                inputs.c.control_epoch,
                objectives.c.intent,
                objectives.c.closure,
                objectives.c.review_required,
                objectives.c.control_epoch.label("current_control"),
                objectives.c.input_revision.label("current_input"),
            )
            .join(objectives, objectives.c.id == inputs.c.objective_id)
            .where(
                inputs.c.id == request.source_input_id,
                inputs.c.issuer_kind == "user",
                inputs.c.issuer_ref == "local_user",
            )
        )
    ).one_or_none()
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Original user input not found.", 404)
    if (
        row.request_epoch != request.database_epoch
        or row.intent != "active"
        or row.closure != "open"
        or row.review_required
        or row.current_control != row.control_epoch
        or row.current_input != row.input_revision
    ):
        raise directory_error(
            "source_changed", "The original instruction is no longer current.", 409
        )
    path = authorized_path(request, row.text)
    return DirectoryAuthority(
        row.objective_id, row.input_revision, row.control_epoch, activation, str(path)
    )


class RegistrationIdentity:
    def __init__(self, request: HyperWorkspaceRegistration, key: str) -> None:
        self.semantic = sha256_hex(request.model_dump(mode="json"))
        self.operation = "hregistration_" + self.semantic
        self.request = "hregistration_key_" + sha256_hex(key)

    async def find(
        self, connection: AsyncConnection, *, request_only: bool = False
    ) -> MutationResult | None:
        keys = (self.request,) if request_only else (self.request, self.operation)
        rows = (
            await connection.execute(
                select(transitions.c.reason, transitions.c.job_id).where(transitions.c.id.in_(keys))
            )
        ).all()
        if any(row.reason != self.semantic for row in rows):
            raise directory_error(
                "request_conflict", "The registration key has different parameters.", 409
            )
        if not rows:
            return None
        job_id = rows[0].job_id
        location = "/api/v1/jobs/" + job_id
        accepted = JobAccepted(job_id=job_id, status="queued", links={"job": location})
        return MutationResult(
            status_code=202, body=accepted.model_dump(mode="json"), headers={"Location": location}
        )

    async def bind(
        self,
        tx: Transaction,
        request: HyperWorkspaceRegistration,
        scope: DirectoryAuthority,
        job_id: str,
        *,
        new_operation: bool,
    ) -> None:
        from sqlalchemy.dialects.sqlite import insert as insert_once

        now = utc_now().isoformat()
        fields = dict(
            objective_id=scope.objective,
            cause_ref=request.source_input_id,
            expected_version=scope.control_epoch,
            input_revision=scope.revision,
            database_epoch=request.database_epoch,
            reason=self.semantic,
            job_id=job_id,
            status="accepted",
            version=1,
            created_at=now,
            updated_at=now,
        )
        if new_operation:
            await tx.connection.execute(
                insert(transitions).values(
                    id=self.operation,
                    scope_kind="workspace_registration",
                    scope_id=self.operation,
                    action="ensure_workspace",
                    **fields,
                )
            )
        await tx.connection.execute(
            insert_once(transitions)
            .values(
                id=self.request,
                scope_kind="workspace_registration_request",
                scope_id=self.request,
                action="registration_receipt",
                **fields,
            )
            .on_conflict_do_nothing(index_elements=["id"])
        )


ROUTE = "/api/v1/hyperagent/workspace-registrations"
InspectDirectory = Callable[[HyperWorkspaceRegistration, str], Awaitable[DirectorySnapshot]]


class WorkspaceRegistrationJournal:
    def __init__(self, jobs: JobService) -> None:
        self.jobs, self.database = jobs, jobs.database

    async def accept(
        self, request: HyperWorkspaceRegistration, key: str, inspect: InspectDirectory
    ) -> MutationResult:
        identity = RegistrationIdentity(request, key)
        binding: DirectorySnapshot | None = None
        scope: DirectoryAuthority | None = None

        async def prepare() -> None:
            nonlocal binding, scope
            async with self.database.engine.connect() as connection:
                if await identity.find(connection, request_only=True):
                    return
                scope = await authorize(connection, request)
                if await identity.find(connection):
                    return
            binding = await inspect(request, scope.path)

        async def enqueue(tx: Transaction) -> MutationResult:
            if prior := await identity.find(tx.connection, request_only=True):
                return prior
            current = await authorize(tx.connection, request)
            if current != scope:
                raise directory_error(
                    "source_changed", "The workspace instruction changed during admission.", 409
                )
            accepted = await identity.find(tx.connection)
            fresh = accepted is None
            if accepted is None:
                assert binding is not None
                payload = RegistrationPayload(
                    request=request, binding=binding, activation_epoch=current.activation_epoch
                )
                accepted = await self.jobs.enqueue_in_transaction(
                    tx,
                    "workspace_registration",
                    payload.model_dump(mode="json"),
                    recovery_policy="restart",
                )
            await identity.bind(
                tx, request, current, str(accepted.body["job_id"]), new_operation=fresh
            )
            return accepted

        return await self.database.mutate(
            "POST",
            ROUTE,
            key,
            request.model_dump(mode="json"),
            enqueue,
            prepare=prepare,
            expected_database_epoch=request.database_epoch,
        )

    async def check(self, tx: Transaction, payload: RegistrationPayload) -> None:
        current = await authorize(tx.connection, payload.request)
        if (
            current.activation_epoch != payload.activation_epoch
            or current.path != payload.binding.requested
        ):
            raise directory_error(
                "source_changed", "The original registration authority changed.", 409
            )

    async def verify_current(self, payload: RegistrationPayload) -> None:
        async with self.database.engine.connect() as connection:
            scope = await authorize(connection, payload.request)
            if scope.activation_epoch != payload.activation_epoch:
                raise directory_error(
                    "source_changed", "The original registration authority changed.", 409
                )

    async def publish(
        self, tx: Transaction, lease: JobLease, result: JobResult, *, inspect: InspectDirectory
    ) -> None:
        assert isinstance(result, WorkspaceRegistrationJobResult) and result._identity is not None
        payload = RegistrationPayload.model_validate(lease.payload)
        await self.check(tx, payload)
        current = await inspect(payload.request, payload.binding.requested)
        verify_binding(payload.binding, current)
        if current.identity != result._identity:
            raise changed()
        device, inode = current.identity
        path = Path(current.canonical)
        c = workspaces.c
        name = c.canonical_root.collate("NOCASE") if os.name == "nt" else c.canonical_root
        existing = (
            (
                await tx.connection.execute(
                    select(workspaces)
                    .where(
                        c.deleted_at.is_(None),
                        or_(
                            name == str(path),
                            c.root_identity == {"device": device, "inode": inode},
                        ),
                    )
                    .limit(2)
                )
            )
            .mappings()
            .all()
        )
        if existing:
            row = existing[0]
            if (
                len(existing) != 1
                or row["archived_at"] is not None
                or Path(row["canonical_root"]) != path
                or row["root_identity"] != {"device": device, "inode": inode}
            ):
                raise changed()
            result.workspace_id = row["id"]
            if result.outcome != "created":
                result.outcome = "reused"
        else:
            await insert_workspace(
                tx,
                WorkspaceCreate(root_path=str(path)),
                path,
                result._vcs,
                {"device": device, "inode": inode},
                identifier=result.workspace_id,
            )
