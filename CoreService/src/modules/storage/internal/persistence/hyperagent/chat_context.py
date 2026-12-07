"""Read a chat decision's visible history and route-authorized objective facts."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.hyper_objectives import HyperInputSubmit
from zeekagent.modules.contracts.api.coordinator_models import (
    FrozenCoordinationModel,
    FrozenModelRoute,
)
from zeekagent.modules.storage.internal.application.jobs import JobLease
from zeekagent.modules.storage.internal.persistence.hyperagent.chat_turns import (
    current_turn,
    turns,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    target_resolutions,
    transitions,
)


async def chat_context(
    conn: AsyncConnection,
    lease: JobLease,
    route: FrozenModelRoute,
    *,
    continue_discussion: bool = False,
) -> dict[str, Any]:
    current = await current_turn(conn, lease)
    goal = current.scope_goal
    body = HyperInputSubmit.model_validate(current.body)
    prior = (
        select(
            turns.body["text"].as_string().label("text"),
            turns.reply,
            turns.status,
            turns.reply_routes,
        )
        .where(
            turns.conversation_id == current.conversation_id,
            turns.position < current.position,
            turns.objective_id == goal,
            turns.context_epoch == current.context_epoch,
            turns.body["database_epoch"].as_string() == lease.payload["database_epoch"],
            turns.status.in_(("reply", "clarify", "delegated")),
        )
        .order_by(turns.position.desc())
        .limit(25)
    )
    history = []
    entries = (await conn.execute(prior)).all()
    for entry in reversed(entries[:24]):
        allowed = entry.reply_routes or {}
        if route.routes.items() <= allowed.items():
            history.append({"user": entry.text, "reply": entry.reply, "kind": entry.status})
    facts: dict[str, Any] = {}
    follows_discussion = continue_discussion and history and history[-1]["kind"] != "delegated"
    if follows_discussion:
        # Keep the discussion after the last delegated turn. Sending the task's instructions
        # again gives a bare continuation two competing topics.
        last_delegated = max(
            (i for i, entry in enumerate(history) if entry["kind"] == "delegated"), default=-1
        )
        history = history[last_delegated + 1 :]
    elif goal:
        state = (
            await conn.execute(
                select(
                    objectives.c.input_revision, objectives.c.intent, objectives.c.closure
                ).where(objectives.c.id == goal)
            )
        ).one()
        facts = {
            "intent": state.intent,
            "closure": state.closure,
            "plan_revision": state.input_revision,
        }
        origin = (
            await conn.execute(
                select(inputs.c.text, transitions.c.coordinator_binding_snapshot)
                .select_from(transitions.join(inputs, inputs.c.id == transitions.c.cause_ref))
                .where(
                    transitions.c.objective_id == goal,
                    transitions.c.database_epoch == lease.payload["database_epoch"],
                    transitions.c.action == "coordinate_input",
                    transitions.c.input_revision == state.input_revision,
                )
            )
        ).first()
        if origin and origin.coordinator_binding_snapshot:
            allowed = FrozenCoordinationModel.model_validate(
                origin.coordinator_binding_snapshot
            ).coordination_routes
            if route.routes.items() <= allowed.items():
                facts["instruction"] = origin.text
                targets = target_resolutions.c
                selected = await conn.execute(
                    select(
                        targets.outcome,
                        targets.workspace_reference,
                        targets.workspace["name"].as_string().label("workspace"),
                        targets.basis,
                        targets.state,
                    )
                    .where(
                        targets.objective_id == goal, targets.input_revision == state.input_revision
                    )
                    .order_by(targets.proposal_index)
                    .limit(20)
                )
                facts["workspace_selections"] = [dict(row) for row in selected.mappings()]
    return {
        "conversation": history,
        "earlier_messages_omitted": len(history) < len(entries),
        "objective": facts,
        "designated_files": [file.model_dump(mode="json") for file in body.file_handoffs],
        "continues_a_selected_result": body.continue_from is not None,
        **({"quoted_message": body.reply_to.excerpt} if body.reply_to is not None else {}),
    }
