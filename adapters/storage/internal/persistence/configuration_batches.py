"""Reserve every file of a recoverable configuration batch in one database transaction."""

import os
from dataclasses import dataclass

from pydantic import JsonValue
from sqlalchemy import insert, select, update
from sqlalchemy.engine import RowMapping

from zeekagent.adapters.storage.internal.persistence.configuration_tables import (
    configuration_mutations,
)
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import utc_now


@dataclass(frozen=True)
class ConfigurationBatchFile:
    root: str
    workspace: bool
    path: str
    base_digest: str
    target_digest: str
    content: bytes


class ConfigurationBatchStore:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def get(self, identifier: str) -> RowMapping | None:
        async with self.database.engine.connect() as connection:
            return (
                (
                    await connection.execute(
                        select(configuration_mutations).where(
                            configuration_mutations.c.id == identifier
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )

    async def pending(self, kind: str) -> list[str]:
        async with self.database.engine.connect() as connection:
            return list(
                (
                    await connection.scalars(
                        select(configuration_mutations.c.id)
                        .where(
                            configuration_mutations.c.state == "prepared",
                            configuration_mutations.c.payload_json["resource_kind"].as_string()
                            == kind,
                        )
                        .order_by(configuration_mutations.c.created_at)
                    )
                ).all()
            )

    async def prepare(
        self, identifier: str, files: list[ConfigurationBatchFile], payload: dict[str, JsonValue]
    ) -> None:
        members = [identifier, *(f"{identifier}:{index}" for index in range(1, len(files)))]
        content: dict[str, JsonValue] = {**payload, "members": list(members)}
        async with self.database.transaction() as transaction:
            previous = await transaction.connection.scalar(
                select(configuration_mutations.c.payload_json).where(
                    configuration_mutations.c.id == identifier
                )
            )
            if previous is not None:
                if previous != content:
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT, "Migration input changed.", 409
                    )
                return
            for member, file in zip(members, files, strict=True):
                path = os.path.normcase(file.path)
                pending = await transaction.connection.scalar(
                    select(configuration_mutations.c.id).where(
                        configuration_mutations.c.pending_path == path
                    )
                )
                if pending is not None:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "A configuration file already has an unfinished write.",
                        409,
                        details={"operation_id": pending},
                    )
                now = utc_now().isoformat()
                await transaction.connection.execute(
                    insert(configuration_mutations).values(
                        id=member,
                        state="prepared",
                        pending_path=path,
                        root=file.root,
                        workspace=file.workspace,
                        relative_path=None,
                        delete_target=False,
                        base_digest=file.base_digest,
                        target_digest=file.target_digest,
                        content=file.content,
                        payload_json=content
                        if member == identifier
                        else {
                            "resource_kind": "configuration_batch_member",
                            "parent_id": identifier,
                        },
                        created_at=now,
                        updated_at=now,
                    )
                )

    async def files(self, identifier: str) -> list[RowMapping]:
        row = await self.get(identifier)
        if row is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Migration not found.", 404)
        members = row["payload_json"]["members"]
        async with self.database.engine.connect() as connection:
            rows = (
                (
                    await connection.execute(
                        select(configuration_mutations).where(
                            configuration_mutations.c.id.in_(members)
                        )
                    )
                )
                .mappings()
                .all()
            )
        by_id = {item["id"]: item for item in rows}
        return [by_id[member] for member in members]

    async def complete(
        self, transaction: Transaction, identifier: str, result: MutationResult
    ) -> None:
        row = (
            (
                await transaction.connection.execute(
                    select(configuration_mutations).where(
                        configuration_mutations.c.id == identifier
                    )
                )
            )
            .mappings()
            .one()
        )
        await transaction.connection.execute(
            update(configuration_mutations)
            .where(configuration_mutations.c.id.in_(row["payload_json"]["members"]))
            .values(
                state="completed",
                pending_path=None,
                result_json=result.model_dump(mode="json"),
                updated_at=utc_now().isoformat(),
            )
        )
