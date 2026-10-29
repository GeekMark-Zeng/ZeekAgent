"""Reconcile durable file writes before committing their associated database projections."""

import asyncio
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import insert, select, update
from sqlalchemy.engine import RowMapping

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.capabilities.files.api.atomic_file import (
    ConfigurationRevision,
    bytes_digest,
    conflict,
    read_bytes,
    replace_configuration,
    serialize_document,
)
from zeekagent.modules.capabilities.files.api.files import (
    ConfigurationDocument,
    configuration_path,
)
from zeekagent.modules.capabilities.files.api.resource_files import (
    replace_resource_file,
    resource_path,
)
from zeekagent.modules.storage.api.configuration_tables import configuration_mutations as mutations
from zeekagent.modules.storage.api.transactions import Database, MutationResult, Transaction

FinalizeMutation = Callable[[Transaction, dict[str, JsonValue]], Awaitable[MutationResult]]


class ConfigurationMutations:
    def __init__(self, database: Database, lock_directory: Path) -> None:
        self.database = database
        self.lock_directory = lock_directory

    async def get(self, operation_id: str) -> RowMapping:
        async with self.database.engine.connect() as connection:
            row = (
                (await connection.execute(select(mutations).where(mutations.c.id == operation_id)))
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "Configuration operation not found.", 404
            )
        return row

    async def pending(self) -> list[str]:
        async with self.database.engine.connect() as connection:
            return list(
                (
                    await connection.scalars(
                        select(mutations.c.id)
                        .where(mutations.c.state == "prepared")
                        .order_by(mutations.c.created_at, mutations.c.id)
                    )
                ).all()
            )

    async def prepare(
        self,
        operation_id: str,
        revision: ConfigurationRevision,
        document: ConfigurationDocument,
        payload: dict[str, JsonValue],
    ) -> None:
        await self.prepare_write(
            operation_id,
            revision.root,
            revision.workspace,
            None,
            revision.digest,
            serialize_document(document),
            payload,
        )

    async def prepare_write(
        self,
        operation_id: str,
        root: Path,
        workspace: bool,
        relative_path: str | None,
        expected_digest: str,
        content: bytes | None,
        payload: dict[str, JsonValue],
    ) -> None:
        target_digest = bytes_digest(content)
        path = (
            configuration_path(root, workspace=workspace)
            if relative_path is None
            else resource_path(root, relative_path)
        )
        identity = os.path.normcase(str(path.absolute()))
        observed_digest = bytes_digest(await asyncio.to_thread(read_bytes, path))
        async with self.database.transaction() as transaction:
            previous = (
                (
                    await transaction.connection.execute(
                        select(mutations).where(mutations.c.id == operation_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if previous is not None:
                if (
                    previous["root"] != str(root)
                    or previous["workspace"] != workspace
                    or previous["relative_path"] != relative_path
                    or previous["target_digest"] != target_digest
                    or previous["payload_json"] != payload
                ):
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "The configuration operation has different semantics.",
                        409,
                    )
                return
            pending_id = await transaction.connection.scalar(
                select(mutations.c.id).where(mutations.c.pending_path == identity)
            )
            if pending_id is not None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The previous configuration write must be reconciled first.",
                    409,
                    details={"operation_id": pending_id},
                )
            if observed_digest != expected_digest:
                raise conflict()
            now = utc_now().isoformat()
            await transaction.connection.execute(
                insert(mutations).values(
                    id=operation_id,
                    state="prepared",
                    pending_path=identity,
                    root=str(root),
                    workspace=workspace,
                    relative_path=relative_path,
                    delete_target=content is None,
                    base_digest=expected_digest,
                    target_digest=target_digest,
                    content=content or b"",
                    payload_json=payload,
                    created_at=now,
                    updated_at=now,
                )
            )

    async def apply(self, operation_id: str, finalize: FinalizeMutation) -> MutationResult:
        row = await self.get(operation_id)
        if row["state"] == "completed":
            return MutationResult.model_validate(row["result_json"])
        if row["state"] == "conflict":
            raise conflict()

        async def write_source() -> None:
            if row["relative_path"] is not None:
                await asyncio.to_thread(
                    replace_resource_file,
                    Path(row["root"]),
                    row["relative_path"],
                    row["base_digest"],
                    None if row["delete_target"] else row["content"],
                    self.lock_directory,
                )
            else:
                await asyncio.to_thread(
                    replace_configuration,
                    Path(row["root"]),
                    workspace=row["workspace"],
                    expected_digest=row["base_digest"],
                    content=row["content"],
                    lock_directory=self.lock_directory,
                )

        write = asyncio.create_task(write_source())
        try:
            try:
                await asyncio.shield(write)
            except asyncio.CancelledError:
                # The OS write cannot be cancelled. Finish it before releasing ownership.
                try:
                    await write
                finally:
                    raise
        except ServiceError as error:
            if error.code == ErrorCode.DEPENDENCY_CONFLICT:
                async with self.database.transaction() as transaction:
                    await transaction.connection.execute(
                        update(mutations)
                        .where(mutations.c.id == operation_id, mutations.c.state == "prepared")
                        .values(
                            state="conflict", pending_path=None, updated_at=utc_now().isoformat()
                        )
                    )
            raise
        async with self.database.transaction() as transaction:
            current = (
                (
                    await transaction.connection.execute(
                        select(mutations).where(mutations.c.id == operation_id)
                    )
                )
                .mappings()
                .one()
            )
            if current["state"] == "completed":
                return MutationResult.model_validate(current["result_json"])
            if current["state"] != "prepared":
                raise conflict()
            result = await finalize(transaction, current["payload_json"])
            await transaction.connection.execute(
                update(mutations)
                .where(mutations.c.id == operation_id)
                .values(
                    state="completed",
                    pending_path=None,
                    result_json=result.model_dump(mode="json"),
                    updated_at=utc_now().isoformat(),
                )
            )
            return result
