"""Contentless message indexes with query-local search for mutable streaming heads."""

import json
import re
import unicodedata

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.resources import Message, MessageHit, MessageRole


def search_tokens(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    tokens: list[str] = []
    for part in re.findall(
        r"[\u3400-\u4dbf\u4e00-\u9fff]+|[^\W_\u3400-\u4dbf\u4e00-\u9fff]+", normalized
    ):
        if all("\u3400" <= character <= "\u9fff" for character in part):
            tokens.extend(part)
            tokens.extend(part[index : index + 2] for index in range(len(part) - 1))
        else:
            tokens.append(part)
    return list(dict.fromkeys(tokens))


def match_expression(query: str) -> str:
    tokens = search_tokens(query)
    if not tokens:
        raise ValueError("The search query contains no searchable terms.")
    return " AND ".join('"' + token.replace('"', '""') + '"' for token in tokens)


def message_text(message: Message) -> str:
    return "\n".join(block.text for block in message.content_blocks if block.text)


async def index_message_version(connection: AsyncConnection, message: Message) -> None:
    """Index a durable snapshot once without storing a second copy of its text."""
    await connection.execute(
        text(
            "INSERT INTO zeek_message_search (rowid, tokens) "
            "SELECT v.search_id, :tokens FROM zeek_message_versions v "
            "WHERE v.message_id = :id AND v.version = :version "
            "AND NOT EXISTS (SELECT 1 FROM zeek_message_search f WHERE f.rowid = v.search_id)"
        ),
        {
            "id": message.id,
            "version": message.version,
            "tokens": " ".join(search_tokens(message_text(message))),
        },
    )


async def remove_message_version_index(
    connection: AsyncConnection, message_id: str, version: int
) -> None:
    """Remove indexed terms before deleting or replacing their canonical snapshot."""
    await _remove_indexes(connection, message_id, "v.version = :version", {"version": version})


async def remove_unretained_message_indexes(
    connection: AsyncConnection, message_id: str, retained_versions: set[int]
) -> None:
    await _remove_indexes(
        connection,
        message_id,
        "v.version NOT IN (SELECT value FROM json_each(:retained))",
        {"retained": json.dumps(sorted(retained_versions))},
    )


async def _remove_indexes(
    connection: AsyncConnection,
    message_id: str,
    condition: str,
    parameters: dict[str, str | int],
) -> None:
    rows = (
        await connection.execute(
            text(
                "SELECT v.search_id, v.snapshot_json FROM zeek_message_versions v "
                "JOIN zeek_message_search f ON f.rowid = v.search_id "
                "WHERE v.message_id = :id AND " + condition
            ),
            {"id": message_id, **parameters},
        )
    ).all()
    for offset in range(0, len(rows), 1000):
        await connection.execute(
            text(
                "INSERT INTO zeek_message_search (zeek_message_search, rowid, tokens) "
                "VALUES ('delete', :rowid, :tokens)"
            ),
            [
                {
                    "rowid": rowid,
                    "tokens": " ".join(
                        search_tokens(message_text(Message.model_validate_json(raw)))
                    ),
                }
                for rowid, raw in rows[offset : offset + 1000]
            ],
        )


async def search_message_versions(
    connection: AsyncConnection,
    expression: str,
    *,
    workspace_id: str | None,
    session_id: str | None,
    role: MessageRole | None,
    agent_name: str | None,
) -> list[MessageHit]:
    """Search sealed/frozen snapshots and current streaming heads under the same view."""
    filters = ["s.deleted_at IS NULL", "v.version = coalesce(sm.frozen_version, m.version)"]
    parameters: dict[str, str] = {"match": expression}
    for column, name, value in (
        ("s.workspace_id", "workspace_id", workspace_id),
        ("sm.session_id", "session_id", session_id),
        ("m.role", "role", role),
        ("m.agent_name", "agent_name", agent_name),
    ):
        if value is not None:
            filters.append(column + " = :" + name)
            parameters[name] = value
    joins = (
        "JOIN zeek_messages m ON m.id = v.message_id "
        "JOIN zeek_session_messages sm ON sm.message_id = m.id "
        "JOIN zeek_sessions s ON s.id = sm.session_id "
    )
    condition = " AND ".join(filters)
    live = (
        await connection.execute(
            text(
                "SELECT DISTINCT v.search_id, v.snapshot_json FROM zeek_message_versions v "
                + joins
                + "WHERE "
                + condition
                + " AND m.status = 'streaming' AND sm.frozen_version IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM zeek_message_search f WHERE f.rowid = v.search_id)"
            ),
            parameters,
        )
    ).all()
    hits = await _search_index(connection, "zeek_message_search", joins, condition, parameters)
    if live:
        # This table belongs only to this connection and is never written into the main database.
        await connection.exec_driver_sql(
            "CREATE VIRTUAL TABLE temp.zeek_live_message_search USING fts5("
            "tokens, content='', tokenize='unicode61 remove_diacritics 2')"
        )
        try:
            await connection.execute(
                text("INSERT INTO zeek_live_message_search (rowid, tokens) VALUES (:id, :tokens)"),
                [
                    {
                        "id": rowid,
                        "tokens": " ".join(
                            search_tokens(message_text(Message.model_validate_json(raw)))
                        ),
                    }
                    for rowid, raw in live
                ],
            )
            hits.extend(
                await _search_index(
                    connection, "zeek_live_message_search", joins, condition, parameters
                )
            )
        finally:
            await connection.exec_driver_sql("DROP TABLE temp.zeek_live_message_search")
    hits.sort(key=lambda item: (item[0], item[1], item[2]))
    return [hit for _, _, _, hit in hits]


async def _search_index(
    connection: AsyncConnection,
    index: str,
    joins: str,
    condition: str,
    parameters: dict[str, str],
) -> list[tuple[float, str, int, MessageHit]]:
    rows = await connection.execute(
        text(
            f"SELECT v.snapshot_json, bm25({index}) AS rank, sm.session_id, sm.ordinal "
            f"FROM {index} JOIN zeek_message_versions v ON v.search_id = {index}.rowid "
            + joins
            + f"WHERE {index} MATCH :match AND "
            + condition
        ),
        parameters,
    )
    result = []
    for raw, rank, session_id, ordinal in rows:
        message = Message.model_validate(json.loads(raw))
        result.append(
            (
                float(rank),
                session_id,
                ordinal,
                MessageHit(
                    message=message, snippet=message_text(message)[:500], score=-float(rank)
                ),
            )
        )
    return result
