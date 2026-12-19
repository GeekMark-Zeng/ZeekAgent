"""Derive interrupt answers from durable business decisions, never unchecked client values."""

from typing import Any

from langgraph.types import Interrupt
from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api import (
    workflow_questions as workflow_questions,
)
from zeekagent.adapters.engines.langgraph.execution.api.approvals import get_approval
from zeekagent.adapters.engines.langgraph.execution.api.mcp_elicitation import (
    answer as mcp_answer,
)
from zeekagent.adapters.engines.langgraph.execution.api.mcp_elicitation import (
    question_id as mcp_question_id,
)
from zeekagent.adapters.storage.api.approval_tables import approvals
from zeekagent.adapters.storage.api.run_tables import run_inputs, run_questions
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run, RunInput


async def resolved_signals(
    transaction: Transaction, run: Run, pending_writes: Any
) -> dict[str, JsonValue]:
    values: dict[str, JsonValue] = {}
    # An error can leave a previous interrupt in pending writes. Its answer is already
    # saved by the native subgraph; submitting it again would answer the next interrupt.
    failed_tasks = {
        task
        for task, channel, _ in pending_writes or []
        if channel == "__error__" and run.status in {"recovery_required", "failed", "cancelled"}
    }
    for task, channel, payload in pending_writes or []:
        if channel != "__interrupt__":
            continue
        for item in payload:
            if not isinstance(item, Interrupt) or not isinstance(item.value, dict):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "Unsupported native interrupt.", 409
                )
            if item.value.get("kind") == "agent_tasks_wait" and run.development_id is not None:
                values[item.id] = {"task_events_available": True}
                continue
            if item.value.get("kind") == "approval":
                if task in failed_tasks:
                    continue
                approval = await get_approval(transaction, item.value.get("approval_id", ""))
                edited = False
                if approval.status == "superseded":
                    decision = await transaction.connection.scalar(
                        select(approvals.c.decision_json).where(approvals.c.id == approval.id)
                    )
                    edited = isinstance(decision, dict) and decision.get("decision") == "edit"
                if (
                    approval.run_id != run.id
                    or approval.generation != run.generation
                    or approval.status not in {"approved", "rejected"}
                    and not edited
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Resolve every pending approval before resuming.",
                        409,
                    )
                values[item.id] = {"approval_id": approval.id, "status": approval.status}
                continue
            is_mcp = item.value.get("type") == "mcp_elicitation"
            is_workflow = item.value.get("type") in workflow_questions.KINDS
            if item.value.get("kind") != "question" and not is_mcp and not is_workflow:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "This interrupt has no managed resolution.", 409
                )
            question = (
                (
                    await transaction.connection.execute(
                        select(run_questions).where(
                            run_questions.c.id
                            == (
                                mcp_question_id(run.id, run.generation, item.id)
                                if is_mcp
                                else workflow_questions.question_id(run.id, run.generation, item.id)
                                if is_workflow
                                else item.value.get("question_id")
                            ),
                            run_questions.c.run_id == run.id,
                            run_questions.c.generation == run.generation,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            if question is None or question["status"] not in {"answer_received", "answered"}:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Answer every pending question before resuming.",
                    409,
                )
            if task in failed_tasks and question["status"] == "answered":
                continue
            record = await transaction.connection.scalar(
                select(run_inputs.c.snapshot_json).where(run_inputs.c.id == question["input_id"])
            )
            answer = RunInput.model_validate(record)
            if answer.kind != "answer" or answer.expected_generation != run.generation:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The answer is not valid for this generation.",
                    409,
                )
            values[item.id] = (
                mcp_answer(question["input_schema"], answer.input)
                if is_mcp
                else workflow_questions.answer(question["input_schema"], answer.input)
                if is_workflow
                else "\n".join(
                    block.text for block in answer.input.content_blocks if block.type == "text"
                )
            )
    return values
