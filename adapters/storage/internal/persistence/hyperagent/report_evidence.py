"""Resolve original replies for a page of verified outcomes in its current read transaction."""

from collections.abc import Sequence
from functools import cache
from typing import Any

from sqlalchemy import bindparam, select, tuple_
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Select

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    messages,
    session_messages,
    sessions,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_evidence import (
    live_evidence_query,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    source_spans,
    target_resolutions,
)
from zeekagent.domain.hyper_requirements import HyperWorkspaceEvidence

type Span = tuple[str, int]


def _bound_proof(
    stored: dict[str, Any], session: str, workspace: str, name: str
) -> HyperWorkspaceEvidence:
    return HyperWorkspaceEvidence.primary_receipt(
        {**stored, "session_id": session, "workspace_id": workspace, "workspace_name": name}
    )


@cache
def _reply_routes(joint: bool, peer: bool) -> Select[tuple[Any, ...]]:
    spans, msg, member = source_spans.c, messages.c, session_messages.c
    attached = (
        select(member.message_id)
        .where(
            member.session_id == sessions.c.id,
            member.message_id == msg.id,
            member.frozen_version.is_(None) | (member.frozen_version == msg.version),
        )
        .correlate(sessions, messages)
        .exists()
    )
    return (
        live_evidence_query(joint, peer=peer)
        .add_columns(
            target_resolutions.c.proposal_index,
            sessions.c.id.label("session_id"),
            workspaces.c.id.label("workspace_id"),
            workspaces.c.display_name.label("workspace_name"),
        )
        .where(
            tuple_(spans.source_input_id, spans.start_offset).in_(
                bindparam("span_keys", expanding=True)
            ),
            msg.owner_session_id == sessions.c.id,
            msg.role == "assistant",
            attached,
        )
    )


async def report_evidence(
    conn: AsyncConnection, objective: str, revision: int | None, rows: Sequence[RowMapping]
) -> dict[Span, list[HyperWorkspaceEvidence]]:
    page = {
        (row.source_input_id, row.start_offset): row
        for row in rows
        if row.evidence and (revision is None or row.plan_revision == revision)
    }
    if not page:
        return {}
    result: dict[Span, list[HyperWorkspaceEvidence]] = {}
    joint = any(row.joint_required for row in page.values())
    bindings = await conn.execute(
        _reply_routes(joint, peer=False), {"source_objective": objective, "span_keys": list(page)}
    )
    for source, start, _, session, space, name in bindings:
        key = (source, start)
        result[key] = [_bound_proof(page[key].evidence, session, space, name)]
    shared = [
        key
        for key in result
        if not page[key].joint_required and len(page[key].participant_indices) > 1
    ]
    if shared:
        # Join only members of fully verified spans. An unrelated work item or later generation
        # cannot supply a session or a replacement answer for a published proof.
        peers = await conn.execute(
            _reply_routes(False, peer=True).order_by(target_resolutions.c.proposal_index),
            {"source_objective": objective, "span_keys": shared},
        )
        for source, start, index, session, space, name in peers:
            key = (source, start)
            proof = page[key].evidence["independent"][str(index)]
            result[key].append(_bound_proof(proof, session, space, name))
        for key in shared:
            if len(result[key]) != len(page[key].participant_indices):
                del result[key]
    return result
