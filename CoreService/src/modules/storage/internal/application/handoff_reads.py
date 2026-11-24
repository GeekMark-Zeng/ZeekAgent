"""Read immutable files using the recipient's active execution identity."""

import base64
from typing import Any

from pydantic import JsonValue
from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_handoffs import ListHandoffsInput, ReadHandoffInput
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.modules.contracts.api.run_model_routes import require_routes
from zeekagent.modules.storage.internal.application.artifacts import ArtifactService
from zeekagent.modules.storage.internal.persistence.conversation_tables import sessions
from zeekagent.modules.storage.internal.persistence.execution_tables import invocations
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import consumptions
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_validity import (
    published_sources,
    valid_grants,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.plan_membership import (
    assignment_in_plan,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    handoffs,
    objectives,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.run_access import read_run_model_routes
from zeekagent.modules.storage.internal.persistence.run_tables import config_snapshots, runs


def unavailable() -> ServiceError:
    return ServiceError(
        ErrorCode.RESOURCE_NOT_FOUND, "This execution has no such current file handoff.", 404
    )


class HandoffReader:
    def __init__(self, artifacts: ArtifactService, run: Run, invocation_id: str):
        self.artifacts = artifacts
        self.run = run
        self.invocation_id = invocation_id

    def query(self) -> Select[tuple[Any, ...]]:
        run, limit = self.run, self.run.execution_limit
        if not limit:
            raise unavailable()
        return (
            select(valid_grants)
            .join(work_items, work_items.c.id == valid_grants.c.recipient_item_id)
            .join(assignments, assignments.c.work_item_id == work_items.c.id)
            .join(runs, runs.c.id == assignments.c.run_id)
            .join(sessions, sessions.c.id == runs.c.session_id)
            .join(invocations, invocations.c.run_id == runs.c.id)
            .where(
                work_items.c.id == limit.work_item_id,
                work_items.c.session_id == run.session_id,
                sessions.c.id == run.session_id,
                sessions.c.deleted_at.is_(None),
                sessions.c.archived_at.is_(None),
                sessions.c.workspace_id == work_items.c.workspace_id,
                runs.c.id == run.id,
                runs.c.status == "running",
                runs.c.generation == run.generation,
                assignments.c.generation == run.generation,
                assignments.c.run_limit_ref == limit.id,
                assignments.c.status == "active",
                assignment_in_plan(valid_grants.c.input_revision),
                assignments.c.config_digest == runs.c.snapshot_json["config_digest"].as_string(),
                invocations.c.id == self.invocation_id,
                invocations.c.generation == run.generation,
                invocations.c.parent_id.is_(None),
                invocations.c.snapshot_json["kind"].as_string() == "main_agent",
                invocations.c.status == "running",
            )
        )

    async def available(self) -> bool:
        async with self.artifacts.database.engine.connect() as connection:
            return bool(
                await connection.scalar(self.query().with_only_columns(valid_grants.c.id).limit(1))
            )

    async def listing(self, request: ListHandoffsInput) -> dict[str, Any]:
        async with self.artifacts.database.engine.connect() as connection:
            statement = self.query().order_by(valid_grants.c.id).limit(request.limit + 1)
            if request.after:
                statement = statement.where(valid_grants.c.id > request.after)
            rows = (await connection.execute(statement)).mappings().all()
            return {
                "items": [
                    {k: row[k] for k in ("id", "path", "purpose", "digest", "publication_version")}
                    for row in rows[: request.limit]
                ],
                "next_cursor": rows[request.limit - 1].id if len(rows) > request.limit else None,
            }

    async def authorized(self, connection: AsyncConnection, identifier: str) -> RowMapping:
        row: RowMapping | None = (
            (await connection.execute(self.query().where(valid_grants.c.id == identifier)))
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise unavailable()
        binding = await connection.scalar(
            select(config_snapshots.c.snapshot_json["model_binding"])
            .join(runs, runs.c.config_snapshot_id == config_snapshots.c.id)
            .where(
                runs.c.id == self.run.id,
                config_snapshots.c.digest == self.run.config_digest,
            )
        )
        if binding is None:
            raise unavailable()
        require_routes(
            ModelBinding.model_validate(binding),
            await read_run_model_routes(
                connection, self.run.session_id, self.run.id, handoff_id=identifier
            ),
        )
        return row

    async def adopted(
        self, identifier: str, *, include_upstream: bool = True
    ) -> dict[str, JsonValue]:
        """Return the service-owned identity of a current file already read by this Run."""
        async with self.artifacts.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            grant = await self.authorized(connection, identifier)
            receipt = await connection.scalar(
                select(consumptions.c.id).where(
                    consumptions.c.run_id == self.run.id,
                    consumptions.c.generation == self.run.generation,
                    consumptions.c.session_id == self.run.session_id,
                    consumptions.c.handoff_id == identifier,
                )
            )
            if not receipt:
                raise unavailable()
            upstream = (
                await published_sources(connection, grant.publication_id, grant.publication_version)
                if include_upstream
                else []
            )
            return {
                "receipt_id": receipt,
                "handoff_id": identifier,
                "producer_task_id": grant.producer_item_id,
                "publication_id": grant.publication_id,
                "publication_version": grant.publication_version,
                "digest": grant.digest,
                "path": grant.path,
                **(
                    {"upstream": [source.model_dump(mode="json") for source in upstream]}
                    if upstream
                    else {}
                ),
            }

    async def read(self, request: ReadHandoffInput) -> dict[str, Any]:
        async with self.artifacts.database.engine.connect() as connection:
            first = await self.authorized(connection, request.handoff_id)
        artifact, data = await self.artifacts.content(first.artifact_ref)
        if artifact.digest != first.digest:
            raise unavailable()
        end = request.offset + request.length
        if request.encoding == "utf8":
            try:
                decoded = data.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Use base64 encoding for this file.", 422
                ) from error
            part, total = {"text": decoded[request.offset : end]}, len(decoded)
        else:
            part, total = (
                {"data": base64.b64encode(data[request.offset : end]).decode("ascii")},
                len(data),
            )
        if request.offset > 0 and request.offset >= total:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "The offset is outside the file content. Start at zero or follow next_offset.",
                422,
            )
        receipt = await self.confirm_read(first)
        return {
            **part,
            "path": first.path,
            "digest": first.digest,
            "receipt_id": receipt,
            "total": total,
            "next_offset": end if end < total else None,
        }

    async def confirm_read(self, first: RowMapping) -> str:
        run = self.run
        previous = select(consumptions.c.id).where(
            consumptions.c.run_id == run.id,
            consumptions.c.generation == run.generation,
            consumptions.c.handoff_id == first.id,
        )

        async def recheck(connection: AsyncConnection) -> RowMapping:
            current = await self.authorized(connection, first.id)
            if (current.publication_version, current.digest, current.artifact_ref) != (
                first.publication_version,
                first.digest,
                first.artifact_ref,
            ):
                raise unavailable()
            return current

        if first.consumption_receipt_ref:
            async with self.artifacts.database.engine.connect() as connection:
                await connection.exec_driver_sql("BEGIN")
                await recheck(connection)
                recorded = await connection.scalar(previous)
                if recorded:
                    return str(recorded)
        async with self.artifacts.database.transaction() as tx:
            # Revocation or a new publication may commit while the blob store verifies
            # the bytes. Only a successful second check records and releases this read.
            current = await recheck(tx.connection)
            now = utc_now().isoformat()
            receipt = await tx.connection.scalar(
                insert(consumptions)
                .values(
                    id=new_id("hread"),
                    handoff_id=current.id,
                    run_id=run.id,
                    generation=run.generation,
                    session_id=run.session_id,
                    turn_id=run.turn_id,
                    created_at=now,
                )
                .on_conflict_do_nothing()
                .returning(consumptions.c.id)
            )
            if receipt:
                await tx.connection.execute(
                    update(handoffs)
                    .where(handoffs.c.id == current.id)
                    .values(
                        consumption_receipt_ref=receipt,
                        version=handoffs.c.version + 1,
                        updated_at=now,
                    )
                )
                version = await tx.connection.scalar(
                    update(objectives)
                    .where(objectives.c.id == current.objective_id)
                    .values(version=objectives.c.version + 1, updated_at=now)
                    .returning(objectives.c.version)
                )
                await tx.append_event(
                    EventDraft(
                        type="hyper.objective.changed",
                        payload={"objective_id": current.objective_id, "version": version},
                    )
                )
            else:
                receipt = (await tx.connection.execute(previous)).scalar_one()
        return str(receipt)
