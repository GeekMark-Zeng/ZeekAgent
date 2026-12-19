"""Publish committed authoritative file effects, without changing operation execution."""

from sqlalchemy import select

from zeekagent.adapters.storage.api.conversation_tables import sessions
from zeekagent.adapters.storage.api.run_tables import runs
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.events import EventDraft
from zeekagent.domain.operations import Operation


async def notify_file_change(
    transaction: Transaction, previous: Operation, updated: Operation
) -> None:
    changes = updated.normalized_action.get("changes")
    if (
        not updated.run_id
        or updated.status not in {"succeeded", "unknown", "failed"}
        or previous.status == updated.status
        or updated.normalized_action.get("kind") == "external_file"
        or not isinstance(changes, list)
        or not any(
            isinstance(change, dict)
            and change.get("before_state") != change.get("after_state")
            and any(
                isinstance(state := change.get(side), dict) and state.get("kind") == "file"
                for side in ("before_state", "after_state")
            )
            for change in changes
        )
    ):
        return
    row = (
        await transaction.connection.execute(
            select(sessions.c.id, sessions.c.workspace_id)
            .join(runs, runs.c.session_id == sessions.c.id)
            .where(
                runs.c.id == updated.run_id,
                sessions.c.working_copy_id == updated.execution_context.working_copy_id,
                sessions.c.deleted_at.is_(None),
            )
        )
    ).first()
    if row is not None:
        await transaction.append_event(
            EventDraft(
                type="files.changed",
                session_id=row.id,
                run_id=updated.run_id,
                generation=updated.generation,
                invocation_id=updated.invocation_id,
                payload={
                    "operation_id": updated.id,
                    "workspace_id": row.workspace_id,
                    "status": updated.status,
                },
            )
        )
