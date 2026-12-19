"""Fence native index writes whose metadata and vectors may be only partially committed."""

from typing import Any

from langgraph.store.base import BaseStore, PutOp
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest, new_id

PREFIX = "semantic-index-write:"


def intent_key(namespace: tuple[str, ...], key: str) -> str:
    return PREFIX + content_digest([list(namespace), key])


class SemanticWriteJournal:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def pending(self, namespace: tuple[str, ...], key: str) -> bool:
        async with self.database.engine.connect() as connection:
            return (
                await connection.scalar(
                    select(service_meta.c.key).where(
                        service_meta.c.key == intent_key(namespace, key)
                    )
                )
                is not None
            )

    async def clear(self, identifier: str, token: str) -> None:
        async with self.database.transaction() as transaction:
            await transaction.connection.execute(
                delete(service_meta).where(
                    service_meta.c.key == identifier,
                    service_meta.c.value_json["token"].as_string() == token,
                )
            )

    async def put_batch(
        self, store: BaseStore, namespace: tuple[str, ...], values: dict[str, dict[str, Any]]
    ) -> None:
        if not values:
            return
        token = new_id("index_write")
        markers = [
            {
                "key": intent_key(namespace, key),
                "value_json": {"namespace": list(namespace), "key": key, "token": token},
            }
            for key in values
        ]
        statement = insert(service_meta)
        async with self.database.transaction() as tx:
            await tx.connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[service_meta.c.key],
                    set_={
                        "value_json": statement.excluded.value_json,
                        "version": service_meta.c.version + 1,
                    },
                ),
                markers,
            )
        await store.abatch(
            PutOp(namespace, key, value, index=["content"]) for key, value in values.items()
        )
        async with self.database.transaction() as tx:
            await tx.connection.execute(
                delete(service_meta).where(
                    service_meta.c.key.in_([m["key"] for m in markers]),
                    service_meta.c.value_json["token"].as_string() == token,
                )
            )

    async def recover(self, store: BaseStore) -> None:
        async with self.database.engine.connect() as connection:
            rows = list(
                await connection.execute(
                    select(service_meta.c.key, service_meta.c.value_json).where(
                        service_meta.c.key.startswith(PREFIX)
                    )
                )
            )
        for identifier, payload in rows:
            namespace = payload.get("namespace") if isinstance(payload, dict) else None
            key = payload.get("key") if isinstance(payload, dict) else None
            token = payload.get("token") if isinstance(payload, dict) else None
            if (
                not isinstance(namespace, list)
                or len(namespace) != 4
                or not all(isinstance(item, str) and item for item in namespace)
                or namespace[0] != "zeek_memory_index"
                or not isinstance(key, str)
                or not isinstance(token, str)
                or identifier != intent_key(tuple(namespace), key)
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The pending index write identity is invalid.",
                    409,
                )
            await store.adelete(tuple(namespace), key)
            await self.clear(identifier, token)
