"""Project specialist summaries and managed artifact references without copying their history."""

from typing import Any, Literal

from sqlalchemy import select

from zeekagent.adapters.storage.api.history_queries import message_view
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.execution import Invocation
from zeekagent.domain.resources import Message

InvocationOutcome = Literal["succeeded", "failed", "cancelled", "waiting_input", "waiting_approval"]


def final_outcome(status: InvocationOutcome, *, owner_cancelling: bool) -> InvocationOutcome:
    return "cancelled" if status == "failed" and owner_cancelling else status


async def artifact_references(database: Database, session_id: str, invocation_id: str) -> list[str]:
    async with database.engine.connect() as connection:
        values = list(
            (await connection.scalars(message_view(session_id, invocation_id=invocation_id))).all()
        )
        owned_processes = list(
            (
                await connection.scalars(
                    select(processes.c.snapshot_json).where(
                        processes.c.snapshot_json["invocation_id"].as_string() == invocation_id
                    )
                )
            ).all()
        )
    identifiers = {
        block.artifact_id
        for value in values
        for block in Message.model_validate(value).content_blocks
        if block.artifact_id is not None
    }
    for process in owned_processes:
        identifiers.update(
            process[key] for key in ("stdout_artifact_id", "stderr_artifact_id") if process.get(key)
        )
    return sorted(identifiers)


def task_result(invocation: Invocation, session_id: str) -> dict[str, Any]:
    report = invocation.structured_result
    presentation: dict[str, Any] = {}
    if report is not None and invocation.task_id is not None:
        # Presentation stays in the durable invocation for the client. Coordination and
        # recovery consume the same factual report without duplicating the human answer.
        if report and invocation.status == "succeeded":
            answer = report.get("user_answer")
            presentation = {
                "user_output": {
                    "available": True,
                    "channel": "subagent_answer",
                    "source": "model"
                    if isinstance(answer, str) and answer.strip()
                    else "recorded_result",
                    "note": "Shown in this child task's conversation; its text is "
                    "omitted here intentionally, not missing. This is presentation, "
                    "not acceptance evidence.",
                }
            }
        report = {key: value for key, value in report.items() if key != "user_answer"}
    return {
        **presentation,
        **({"structured_result": report} if report is not None else {}),
        "invocation_id": invocation.id,
        "status": invocation.status,
        "summary": (invocation.summary or "")[:16000],
        "truncated": len(invocation.summary or "") > 16000,
        "artifact_ids": invocation.artifact_ids[:256],
        "artifact_ids_truncated": len(invocation.artifact_ids) > 256,
        "invocation_url": "/api/v1/invocations/" + invocation.id,
        "messages_url": "/api/v1/sessions/"
        + session_id
        + "/messages?invocation_id="
        + invocation.id,
    }
