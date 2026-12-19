"""Load the receipts for a single page of conversation inputs in the page's read transaction."""

from collections.abc import Mapping
from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.conversation_visibility import (
    goals_in_chat,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.planning_reads import (
    input_decisions,
    planning_fields,
    planning_receipt,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.registration_history import (
    registrations_by_input,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import inputs, objectives
from zeekagent.domain.hyper_planning import HyperPlanningReceipt
from zeekagent.domain.hyper_workspace_registration import HyperWorkspaceRegistrationState


class InputReceipts(TypedDict, total=False):
    planning: HyperPlanningReceipt
    workspace_registrations: list[HyperWorkspaceRegistrationState]


async def conversation_receipts(
    conn: AsyncConnection, chat: str, owners: Mapping[str, str]
) -> dict[str, InputReceipts]:
    if not owners:
        return {}
    source = inputs.c
    rows = await conn.execute(
        select(source.id, source.objective_id, *planning_fields("summary"))
        .select_from(input_decisions().join(objectives, source.objective_id == objectives.c.id))
        .where(
            source.id.in_(tuple(owners)),
            source.objective_id.in_(goals_in_chat(chat)),
            source.issuer_kind == "user",
            ~objectives.c.review_required,
        )
    )
    result: dict[str, InputReceipts] = {}
    for row in rows.mappings():
        if row.objective_id != owners[row.id]:
            continue
        receipt = planning_receipt(row)
        result[row.id] = {"planning": receipt} if receipt else {}
    directories = await registrations_by_input(conn, {key: owners[key] for key in result})
    for key, items in directories.items():
        result[key]["workspace_registrations"] = items
    return result
