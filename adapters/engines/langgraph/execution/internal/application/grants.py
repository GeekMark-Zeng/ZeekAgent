"""Exact grant lookup always checks current scope, execution context, and ancestor revocation."""

from pydantic import JsonValue
from sqlalchemy import insert, select

from zeekagent.adapters.storage.api.approval_tables import grants
from zeekagent.adapters.storage.api.conversation_tables import sessions
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.adapters.storage.api.tables import service_meta
from zeekagent.adapters.storage.api.transactions import Database, Transaction
from zeekagent.domain.approvals import Grant, GrantPage, GrantScope
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import new_id, utc_now


async def grant_row(transaction: Transaction, identifier: str) -> Grant:
    value = await transaction.connection.scalar(
        select(grants.c.snapshot_json).where(grants.c.id == identifier)
    )
    if value is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Grant not found.", 404)
    return Grant.model_validate(value)


async def owner_scopes(transaction: Transaction, operation: Operation) -> dict[GrantScope, str]:
    user = await transaction.connection.scalar(
        select(service_meta.c.value_json).where(service_meta.c.key == "user_id")
    )
    if not isinstance(user, str):
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The user identity is unavailable.", 503
        )
    scopes: dict[GrantScope, str] = {"user": user}
    if operation.run_id is not None:
        run = run_record(await run_row(transaction.connection, operation.run_id))
        scopes["session"] = run.session_id
        workspace = await transaction.connection.scalar(
            select(sessions.c.workspace_id).where(sessions.c.id == run.session_id)
        )
        if workspace is not None:
            scopes["workspace"] = workspace
    return scopes


async def create_grant(transaction: Transaction, operation: Operation, scope: GrantScope) -> Grant:
    scopes = await owner_scopes(transaction, operation)
    if scope not in scopes:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "The owner does not have that grant scope.", 422
        )
    now = utc_now()
    grant = Grant(
        id=new_id("grant"),
        created_at=now,
        updated_at=now,
        scope=scope,
        scope_id=scopes[scope],
        fingerprint=operation.action_digest,
        target=operation.target,
        execution_context=operation.execution_context,
    )
    await transaction.connection.execute(
        insert(grants).values(
            id=grant.id,
            version=1,
            scope=scope,
            scope_id=grant.scope_id,
            fingerprint=grant.fingerprint,
            snapshot_json=grant.model_dump(mode="json"),
        )
    )
    return grant


async def active_chain(transaction: Transaction, grant: Grant) -> bool:
    seen = set()
    now = utc_now()
    while True:
        if (
            grant.id in seen
            or grant.revoked_at is not None
            or (grant.expires_at is not None and grant.expires_at <= now)
        ):
            return False
        seen.add(grant.id)
        if grant.source_grant_id is None:
            return True
        parent = await transaction.connection.scalar(
            select(grants.c.snapshot_json).where(grants.c.id == grant.source_grant_id)
        )
        if parent is None:
            return False
        grant = Grant.model_validate(parent)


class GrantService:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.paginator = Paginator(database)

    async def get(self, identifier: str) -> Grant:
        async with self.database.transaction() as transaction:
            return await grant_row(transaction, identifier)

    async def revoke(self, identifier: str, version: int) -> None:
        async with self.database.transaction() as transaction:
            grant = await grant_row(transaction, identifier)
            if grant.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The grant version changed.", 412)
            if grant.revoked_at is not None:
                return
            now = utc_now()
            updated = grant.model_copy(
                update={"version": version + 1, "updated_at": now, "revoked_at": now}
            )
            await transaction.update_versioned(
                grants, identifier, version, {"snapshot_json": updated.model_dump(mode="json")}
            )

    async def match(self, transaction: Transaction, operation: Operation) -> Grant | None:
        scopes = await owner_scopes(transaction, operation)
        values = (
            await transaction.connection.execute(
                select(grants.c.snapshot_json)
                .where(grants.c.fingerprint == operation.action_digest)
                .order_by(grants.c.id)
            )
        ).scalars()
        for value in values:
            grant = Grant.model_validate(value)
            if (
                scopes.get(grant.scope) == grant.scope_id
                and grant.target == operation.target
                and grant.execution_context == operation.execution_context
                and await active_chain(transaction, grant)
            ):
                return grant
        return None

    async def list(
        self,
        *,
        scope: GrantScope | None = None,
        scope_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> GrantPage:
        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            query = select(grants.c.snapshot_json).order_by(grants.c.id)
            if scope is not None:
                query = query.where(grants.c.scope == scope)
            if scope_id is not None:
                query = query.where(grants.c.scope_id == scope_id)
            return list((await transaction.connection.execute(query)).scalars())

        page = await self.paginator.page(
            {"resource": "grants", "scope": scope, "scope_id": scope_id},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return GrantPage.model_validate(page.model_dump())
