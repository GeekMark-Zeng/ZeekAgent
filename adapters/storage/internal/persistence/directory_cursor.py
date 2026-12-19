"""Authenticate seek positions for a single resource, query and database generation."""

import base64
import hmac
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import canonical_json


@dataclass(frozen=True, slots=True)
class DirectoryCursor:
    key: bytes
    scope: str
    database_epoch: str

    @classmethod
    async def for_query(
        cls, connection: AsyncConnection, resource: str, query: str | None
    ) -> "DirectoryCursor":
        metadata = dict(
            (
                await connection.execute(
                    select(service_meta.c.key, service_meta.c.value_json).where(
                        service_meta.c.key.in_(("event_epoch", "event_signing_key"))
                    )
                )
            )
            .tuples()
            .all()
        )
        epoch, key = metadata.get("event_epoch"), metadata.get("event_signing_key")
        if not isinstance(key, str) or not isinstance(epoch, str):
            raise RuntimeError("The directory cursor scope is unavailable.")
        # Keep the original domain string so already issued cursors remain valid.
        return cls(
            key.encode("utf-8"),
            canonical_json(["hyper-directory/1", epoch, resource, query]),
            epoch,
        )

    def encode(self, identifier: str) -> str:
        body = canonical_json([self.scope, identifier]).encode("utf-8")
        signature = hmac.digest(self.key, body, "sha256")
        return identifier + "." + base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")

    def after(self, cursor: str | None) -> str:
        if cursor is None:
            return ""
        identifier = cursor.rpartition(".")[0]
        try:
            if (
                not identifier
                or len(cursor) > 256
                or not hmac.compare_digest(self.encode(identifier), cursor)
            ):
                raise ValueError
        except (ValueError, TypeError) as exc:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Invalid cursor for this directory query."
            ) from exc
        return identifier
