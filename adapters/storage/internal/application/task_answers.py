"""Publish a task's readable result atomically with its durable terminal outcome."""

from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.execution_repository import execution_event
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.agent_reports import RECORDED_RESULT_TEXT, UNKNOWN_RESULT_TEXT
from zeekagent.domain.execution import Invocation
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest


async def record_task_answer(
    database: Database, transaction: Transaction, run: Run, invocation: Invocation
) -> None:
    if invocation.kind != "subagent" or not invocation.task_id or invocation.status != "succeeded":
        return
    report = invocation.structured_result or {}
    answer = report.get("user_answer")
    outcome = report.get("status")
    outcome = outcome if isinstance(outcome, str) else "unknown"
    source = "model" if isinstance(answer, str) and answer.strip() else "recorded_result"
    if source == "recorded_result":
        answer = RECORDED_RESULT_TEXT.get(outcome, UNKNOWN_RESULT_TEXT)
    assert isinstance(answer, str)
    message = await HistoryService(database).record_message(
        transaction,
        run.session_id,
        "assistant",
        [
            ContentBlock(
                type="text",
                text=answer.strip(),
                data={
                    "kind": "agent_task_answer",
                    "source": source,
                    "report_status": outcome,
                    "report_digest": content_digest(report),
                },
            )
        ],
        turn_id=run.turn_id,
        invocation_id=invocation.id,
        agent_name=invocation.title,
    )
    await execution_event(
        transaction,
        run,
        invocation,
        "message.completed",
        {
            "message_id": message.id,
            "content_digest": message.content_digest,
            "message_url": "/api/v1/messages/" + message.id,
        },
    )
