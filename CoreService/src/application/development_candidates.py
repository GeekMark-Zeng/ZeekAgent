"""Retrieve historical goals locally before the existing single relationship-model call."""

import math
from collections import Counter, defaultdict

from pydantic import JsonValue
from sqlalchemy import Integer, String, column, func, literal_column, table
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.developments import Development
from zeekagent.domain.resources import Message, Session
from zeekagent.persistence import conversation_tables as history
from zeekagent.persistence import run_tables
from zeekagent.persistence.development_history import main_history
from zeekagent.persistence.development_tables import development_executions
from zeekagent.persistence.search import search_tokens


def query_terms(text: str) -> set[str]:
    return {token for token in search_tokens(text) if len(token) > 1 or token.isdigit()}


def excerpt(text: str, query: str, width: int = 1000) -> str:
    if len(text) <= width:
        return text
    words = text.split()
    if len(words) >= 16:
        for period in range(1, min(8, len(words)) + 1):
            if len(words) % period == 0 and all(
                word == words[index % period] for index, word in enumerate(words)
            ):
                return " ".join(words[:period]) + (
                    f" [Repeated {len(words) // period} times in the original text.]"
                )
    normalized = text.casefold()
    terms = sorted(query_terms(query), key=len, reverse=True)
    positions = [normalized.find(term) for term in terms if term in normalized]
    start = max(0, min(positions, default=0) - width // 4)
    return (
        ("[Earlier text omitted] " if start else "")
        + text[start : start + width]
        + (" [Later text omitted]" if start + width < len(text) else "")
    )


async def candidate_goals(
    connection: AsyncConnection,
    session: Session,
    developments: list[Development],
    query: str,
) -> tuple[list[Development], dict[str, list[dict[str, JsonValue]]]]:
    terms = sorted(query_terms(query), key=len, reverse=True)[:64]
    evidence: dict[str, list[dict[str, JsonValue]]] = defaultdict(list)
    indexed = {item.id: item for item in developments}
    if terms:
        index = table("zeek_message_search", column("rowid", Integer), column("tokens", String))
        statement = (
            main_history(session.id, session.context_epoch)
            .join(index, index.c.rowid == history.message_versions.c.search_id)
            .join(run_tables.runs, run_tables.runs.c.turn_id == history.messages.c.turn_id)
            .join(development_executions, development_executions.c.run_id == run_tables.runs.c.id)
            .where(
                history.messages.c.role == "user",
                history.message_versions.c.snapshot_json["status"].as_string() == "completed",
                index.c.tokens.match(
                    " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
                ),
            )
            .with_only_columns(
                development_executions.c.development_id, history.message_versions.c.snapshot_json
            )
            .order_by(None)
            .order_by(func.bm25(literal_column("zeek_message_search")))
            .limit(64)
        )
        seen = set()
        for identity, raw in await connection.execute(statement):
            message = Message.model_validate(raw)
            if identity not in indexed or message.id in seen or len(evidence[identity]) >= 2:
                continue
            seen.add(message.id)
            text = "\n".join(
                block.text or "" for block in message.content_blocks if block.type == "text"
            )
            evidence[identity].append(
                {
                    "message_id": message.id,
                    "version": message.version,
                    "digest": message.content_digest,
                    "text": excerpt(text, query),
                }
            )
    documents = {
        item.id: query_terms(
            item.goal + " " + " ".join(str(hit["text"]) for hit in evidence[item.id])
        )
        for item in developments
    }
    frequency = Counter(token for tokens in documents.values() for token in tokens)
    requested = query_terms(query)

    def score(item: Development) -> float:
        return sum(
            math.log1p(len(developments) / frequency[token])
            for token in requested & documents[item.id]
        )

    # Stable sorting retains recency for equally supported or unmatched goals.
    ranked = sorted(developments, key=score, reverse=True)
    return ranked[:12], {item.id: evidence[item.id] for item in ranked[:12] if evidence[item.id]}
