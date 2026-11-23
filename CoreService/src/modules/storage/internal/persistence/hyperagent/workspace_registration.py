"""Bind host management jobs to the original user instruction and its live authority."""

import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import insert, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_objectives import HyperInputSubmit
from zeekagent.domain.hyper_workspace_registration import (
    DirectoryInspection,
    DirectoryInstruction,
    DirectorySnapshot,
    HyperWorkspaceRegistration,
    HyperWorkspaceRegistrationState,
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
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now
from zeekagent.modules.storage.api.workspace_profiles import insert_workspace
from zeekagent.modules.storage.internal.application.jobs import JobLease, JobService
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.inquiries import record_local_input
from zeekagent.modules.storage.internal.persistence.hyperagent.registration_history import (
    registration_progress,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import require_activation
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    target_resolutions,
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


async def require_source_epoch(connection: AsyncConnection, expected: str) -> None:
    if await database_epoch(connection) != expected:
        raise directory_error(
            "database_epoch_changed", "The database was restored. Reload this objective.", 409
        )


async def authorize(
    connection: AsyncConnection, request: HyperWorkspaceRegistration
) -> DirectoryAuthority:
    await require_source_epoch(connection, request.database_epoch)
    activation = await require_activation(connection)
    row = (
        await connection.execute(
            select(
                inputs.c.objective_id,
                inputs.c.input_revision,
                inputs.c.text,
                inputs.c.request_epoch,
                inputs.c.delivery_state,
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
        and not (
            row.delivery_state == "workspace_registration"
            and row.current_input < row.input_revision
        )
    ):
        raise directory_error(
            "source_changed", "The original instruction is no longer current.", 409
        )
    path = authorized_path(request, row.text)
    return DirectoryAuthority(
        row.objective_id, row.input_revision, row.control_epoch, activation, str(path)
    )


class RegistrationIdentity:
    def __init__(self, request: HyperWorkspaceRegistration, key: str | None = None) -> None:
        self.semantic = sha256_hex(request.model_dump(mode="json"))
        self.operation = "hregistration_" + self.semantic
        self.request = "hregistration_key_" + sha256_hex(key) if key is not None else None

    async def find(
        self, connection: AsyncConnection, *, request_only: bool = False
    ) -> MutationResult | None:
        keys = [self.operation]
        if self.request is not None:
            keys = [self.request] if request_only else [self.request, self.operation]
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
        if self.request is None:
            return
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
RegisteredDirectory = Callable[[Transaction, str, WorkspaceRegistrationJobResult], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class PreparedDirectory:
    activation: int
    objective_scope: tuple[int, int] | None
    inspection: DirectoryInspection


async def active_objective_scope(connection: AsyncConnection, objective: str) -> tuple[int, int]:
    c = objectives.c
    row = (
        await connection.execute(
            select(c.control_epoch, c.input_revision, c.intent, c.closure, c.review_required).where(
                c.id == objective
            )
        )
    ).one_or_none()
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404)
    if row.intent != "active" or row.review_required or row.closure != "open":
        raise directory_error(
            "source_changed", "This objective no longer accepts directory management.", 409
        )
    return row.control_epoch, row.input_revision


class WorkspaceRegistrationJournal:
    def __init__(
        self, jobs: JobService, inspect: InspectDirectory, registered: RegisteredDirectory
    ) -> None:
        self.jobs, self.database = jobs, jobs.database
        self.inspect = inspect
        self.registered = registered

    async def already_submitted(self, objective: str | None, key: str) -> bool:
        source = select(inputs.c.id).where(
            inputs.c.issuer_kind == "user", inputs.c.client_request_id == key
        )
        if objective:
            source = source.where(inputs.c.objective_id == objective)
        else:
            source = source.join(objectives, objectives.c.id == inputs.c.objective_id).where(
                objectives.c.client_request_id == key,
                inputs.c.input_revision == 1,
            )
        async with self.database.engine.connect() as connection:
            return bool(await connection.scalar(source.limit(1)))

    async def prepare_command(
        self, objective: str | None, body: HyperInputSubmit, command: DirectoryInstruction
    ) -> PreparedDirectory:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            await require_source_epoch(connection, body.database_epoch)
            activation = await require_activation(connection)
            scope = await active_objective_scope(connection, objective) if objective else None
        if len(command.root_path) > 32767 or command.base_path and len(command.base_path) > 32767:
            raise directory_error(
                "invalid_root", "The workspace path exceeds the supported length.", 422
            )
        request = HyperWorkspaceRegistration(
            database_epoch=body.database_epoch,
            source_input_id=new_id("hinput"),
            root_path=command.root_path,
            base_path=command.base_path,
            create_directory=command.create,
        )
        return PreparedDirectory(activation, scope, await self.inspect_request(request, body.text))

    async def inspect_request(
        self, request: HyperWorkspaceRegistration, original: str
    ) -> DirectoryInspection:
        path = request.root_path
        try:
            path = str(authorized_path(request, original))
            binding = await self.inspect(request, path)
        except ServiceError as error:
            refusal = HyperWorkspaceRegistrationState(
                root_path=path,
                status="failed",
                message=error.message,
                reason=str(error.details.get("reason") or error.code),
            )
            return DirectoryInspection(request, None, refusal)
        return DirectoryInspection(request, binding, None)

    async def inspect_project(
        self,
        epoch: str,
        source: str,
        text: str,
        reference: str,
        command: DirectoryInstruction | None,
    ) -> DirectoryInspection | None:
        designation = command
        if designation:
            named = Path(designation.root_path)
            full = Path(designation.base_path) / named if designation.base_path else named
            if Path(reference) not in (named, full):
                designation = None
        if not designation:
            if not Path(reference).is_absolute():
                return None
            designation = DirectoryInstruction(reference, None, False)
        if len(designation.root_path) > 32767 or len(designation.base_path or "") > 32767:
            return None
        request = HyperWorkspaceRegistration(
            database_epoch=epoch,
            source_input_id=source,
            root_path=designation.root_path,
            base_path=designation.base_path,
            create_directory=designation.create,
        )
        # Model references alone cannot authorize a filesystem probe.
        try:
            authorized_path(request, text)
        except ServiceError:
            return None
        return await self.inspect_request(request, text)

    async def record_command(
        self,
        tx: Transaction,
        objective: str,
        body: HyperInputSubmit,
        key: str,
        capture: PreparedDirectory,
    ) -> tuple[str, int, int]:
        await require_activation(tx.connection, capture.activation)
        current = await active_objective_scope(tx.connection, objective)
        if capture.objective_scope is not None and current != capture.objective_scope:
            raise directory_error(
                "source_changed", "The objective changed while checking the directory.", 409
            )
        req = capture.inspection.request
        source, revision, version = await record_local_input(
            tx, objective, body, key, "workspace_registration", source_id=req.source_input_id
        )
        await self.record_directory(tx, objective, revision, current[0], capture.inspection)
        return source, revision, version

    async def record_directory(
        self,
        tx: Transaction,
        objective: str,
        revision: int,
        control: int,
        inspection: DirectoryInspection,
    ) -> MutationResult | None:
        req = inspection.request
        if inspection.refusal:
            from sqlalchemy.dialects.sqlite import insert as insert_once

            now = utc_now().isoformat()
            await tx.connection.execute(
                insert_once(transitions)
                .values(
                    id="hregistration_refused_" + RegistrationIdentity(req).semantic,
                    objective_id=objective,
                    scope_kind="workspace_registration",
                    scope_id=req.source_input_id,
                    cause_ref=req.source_input_id,
                    expected_version=control,
                    input_revision=revision,
                    database_epoch=req.database_epoch,
                    status="declined",
                    action="decline_workspace",
                    reason=inspection.refusal.reason,
                    coordinator_binding_snapshot=inspection.refusal.model_dump(mode="json"),
                    version=1,
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_nothing(index_elements=["id"])
            )
            return None
        scope = await authorize(tx.connection, req)
        return await self.enqueue(tx, req, RegistrationIdentity(req), scope, inspection.binding)

    async def enqueue(
        self,
        tx: Transaction,
        request: HyperWorkspaceRegistration,
        identity: RegistrationIdentity,
        scope: DirectoryAuthority,
        binding: DirectorySnapshot | None,
    ) -> MutationResult:
        accepted = await identity.find(tx.connection)
        fresh = accepted is None
        if accepted is None:
            assert binding is not None
            payload = RegistrationPayload(
                request=request, binding=binding, activation_epoch=scope.activation_epoch
            )
            accepted = await self.jobs.enqueue_in_transaction(
                tx,
                "workspace_registration",
                payload.model_dump(mode="json"),
                recovery_policy="restart",
            )
        await identity.bind(tx, request, scope, str(accepted.body["job_id"]), new_operation=fresh)
        if fresh and identity.request is not None:
            await registration_progress(tx, str(accepted.body["job_id"]))
        return accepted

    async def accept(self, request: HyperWorkspaceRegistration, key: str) -> MutationResult:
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
            binding = await self.inspect(request, scope.path)

        async def enqueue(tx: Transaction) -> MutationResult:
            if prior := await identity.find(tx.connection, request_only=True):
                return prior
            current = await authorize(tx.connection, request)
            if current != scope:
                raise directory_error(
                    "source_changed", "The workspace instruction changed during admission.", 409
                )
            return await self.enqueue(tx, request, identity, current, binding)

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
        await self.check_project_choice(tx.connection, payload)

    async def check_project_choice(
        self, connection: AsyncConnection, payload: RegistrationPayload
    ) -> None:
        # A pure directory command has no plan link. For a plan-bound job at least one original
        # target must still be waiting for this directory, even if other targets were changed.
        source = payload.request.source_input_id
        identity = RegistrationIdentity(payload.request)
        job_id = (
            select(transitions.c.job_id)
            .where(transitions.c.id == identity.operation)
            .scalar_subquery()
        )
        link = transitions.alias("project_directory_link").c
        target = target_resolutions.c
        base = select(link.id).where(
            link.action == "bind_project_directory", link.cause_ref == job_id
        )
        current = base.join(target_resolutions, target.id == link.scope_id).where(
            target.objective_id == link.objective_id,
            target.source_input_id == source,
            target.version == link.expected_version,
            target.state == "needs_reference",
        )
        if await connection.scalar(select(base.exists() & ~current.exists())):
            raise directory_error(
                "target_changed", "The project now has a different workspace selection.", 409
            )

    async def verify_current(self, payload: RegistrationPayload) -> None:
        async with self.database.engine.connect() as connection:
            scope = await authorize(connection, payload.request)
            if scope.activation_epoch != payload.activation_epoch:
                raise directory_error(
                    "source_changed", "The original registration authority changed.", 409
                )
            await self.check_project_choice(connection, payload)

    async def publish(self, tx: Transaction, lease: JobLease, result: JobResult) -> None:
        assert isinstance(result, WorkspaceRegistrationJobResult) and result._identity is not None
        payload = RegistrationPayload.model_validate(lease.payload)
        await self.check(tx, payload)
        current = await self.inspect(payload.request, payload.binding.requested)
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
        await self.registered(tx, lease.job.id, result)
