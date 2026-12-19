"""Read a bounded complete session tree from one frozen database view."""

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.storage.api.conversation_tables import sessions
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.resource_records import session_record
from zeekagent.adapters.storage.api.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.forks import SessionTree


async def read_tree(database: Database, session_id: str, max_sessions: int) -> SessionTree:
    async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
        identifier = session_id
        seen: set[str] = set()
        while True:
            if identifier in seen or len(seen) >= max_sessions:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The session ancestry is cyclic or too large.",
                    409,
                )
            seen.add(identifier)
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
            root = session_record(row)
            if root.parent_session_id is None:
                break
            parent_deleted = await transaction.connection.scalar(
                select(sessions.c.deleted_at).where(sessions.c.id == root.parent_session_id)
            )
            if parent_deleted is not None:
                break
            identifier = root.parent_session_id
        result, frontier, seen = [root], [root.id], {root.id}
        while frontier:
            children = list(
                (
                    await transaction.connection.execute(
                        select(sessions)
                        .where(
                            sessions.c.parent_session_id.in_(frontier),
                            sessions.c.deleted_at.is_(None),
                        )
                        .order_by(sessions.c.id)
                    )
                )
                .mappings()
                .all()
            )
            if len(result) + len(children) > max_sessions:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "The session tree exceeds its configured limit.",
                    413,
                )
            frontier = []
            for row in children:
                child = session_record(row)
                if child.id in seen:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "The session tree contains a cycle.", 409
                    )
                seen.add(child.id)
                result.append(child)
                frontier.append(child.id)
        return [
            {
                "root_session_id": root.id,
                "sessions": [item.model_dump(mode="json") for item in result],
            }
        ]

    page = await Paginator(database).page(
        {"resource": "session_tree", "session_id": session_id}, read, limit=1
    )
    return SessionTree.model_validate({**page.items[0], "snapshot_cursor": page.snapshot_cursor})
