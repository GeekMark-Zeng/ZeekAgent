"""Restore trusted answers as user messages and constrain explicit task completion."""

import re
from collections.abc import Awaitable, Callable
from typing import Any, NotRequired, cast

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ExtendedModelResponse
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.api.conversation_tables import messages
from zeekagent.adapters.storage.api.history_queries import message_view
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.run_tables import run_inputs, run_questions
from zeekagent.adapters.storage.api.task_constraints import read_scope, scope_id
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunInput
from zeekagent.domain.serialization import content_digest, new_id


def explicit_completion(text: str) -> bool:
    """Recognize only complete, unquoted task-ending statements, not embedded instructions."""
    value = text.strip().casefold().rstrip(".!\u3002\uff01")
    # Accept the numbered answer text emitted by the question UI, without matching
    # a stop phrase embedded in another sentence, a quotation, or a file excerpt.
    value = re.sub(r"^(?:[1-9][0-9]?[.)\u3001\uff0e\uff09]\s+)", "", value)
    if value in {
        "finish with this version",
        "finish with the recorded limitations",
        "end this task",
        "stop this task",
        "stop the current task",
    }:
        return True
    clauses = re.split(r"[\uff0c,\u3002.!\uff01\uff1b;]+", value)
    endings = {
        "\u5c31\u6b64\u7ed3\u675f",
        "\u7ed3\u675f\u5f53\u524d\u4efb\u52a1",
        "\u505c\u6b62\u5f53\u524d\u4efb\u52a1",
        "\u53ef\u4ee5\u505c\u6b62\u7ed3\u675f",
        "\u5148\u8fd9\u6837\u7ed3\u675f\u5427",
    }
    suffixes = {
        "\u5f53\u524d\u7248\u672c\u5373\u4ea4\u4ed8",
        "\u4e0d\u7528\u7ee7\u7eed",
        "\u4e0d\u8981\u7ee7\u7eed",
        "\u4fdd\u7559\u5f53\u524d\u7248\u672c",
    }
    clauses = [clause.strip() for clause in clauses if clause.strip()]
    disclosures = re.compile(
        r"(?:\u5982\u5b9e)?(?:\u8bb0\u5f55|\u62a5\u544a|\u8bf4\u660e|\u6807\u6ce8)"
        r"(?:\u672a\u5b8c\u6210|\u672a\u9a8c\u8bc1|\u5269\u4f59)(?:\u7684)?"
        r"(?:\u5e73\u53f0|\u72ec\u7acb)?(?:\u68c0\u67e5|\u9a8c\u8bc1|\u6d4b\u8bd5|\u98ce\u9669)"
    )
    return (
        bool(clauses)
        and clauses[0] in endings
        and all(clause in endings | suffixes or disclosures.fullmatch(clause) for clause in clauses)
    )


async def latest_completion(database: Database, run: Run, *, pending: bool = False) -> str | None:
    async with database.engine.connect() as connection:
        return await saved_completion(connection, run, pending=pending)


async def saved_completion(
    connection: AsyncConnection, run: Run, *, pending: bool = False
) -> str | None:
    """Read the latest trusted decision within the caller's consistent transaction."""
    rows = await connection.scalars(
        select(run_inputs.c.snapshot_json)
        .where(
            run_inputs.c.run_id == run.id,
            run_inputs.c.status.in_(["pending", "applied"] if pending else ["applied"]),
        )
        .order_by(run_inputs.c.created_at, run_inputs.c.id)
    )
    indexed = {value["id"]: RunInput.model_validate(value) for value in rows}
    if pending:
        ordered = run.pending_input_ids
    else:
        history = await connection.scalars(
            message_view(run.session_id, role="user").where(
                messages.c.turn_id == run.turn_id,
            )
        )
        ordered = [
            identifier for message in history for identifier in message.get("source_ids", [])
        ]
    inputs = [indexed[identifier] for identifier in ordered if identifier in indexed]
    if not inputs:
        return None
    latest = inputs[-1]
    if pending and latest.id not in run.pending_input_ids:
        return None
    if latest.expected_generation != run.generation and latest.applied_generation != run.generation:
        return None
    content = "\n".join(block.text for block in latest.input.content_blocks if block.type == "text")
    if explicit_completion(content):
        return latest.id
    if pending or latest.kind != "steer":
        return None
    scope = await read_scope(connection, scope_id(run))
    resolved = scope.steering if scope is not None and not scope.pending else None
    if (
        scope is not None
        and resolved is not None
        and resolved.run_id == run.id
        and resolved.sequence == scope.processed
        and latest.id in resolved.input_ids
        and resolved.assessment.finish_evidence
        and resolved.assessment.finish_evidence in content
    ):
        return latest.id
    return None


async def guard_completion_tool(database: Database, run: Run, name: str, logical_key: str) -> None:
    if not await latest_completion(database, run):
        return
    question_id = "question_" + content_digest([run.id, run.generation, logical_key])[7:39]
    async with database.engine.connect() as connection:
        answered = (
            await connection.scalar(
                select(run_questions.c.id).where(
                    run_questions.c.id == question_id,
                    run_questions.c.status.in_(["answer_received", "answered"]),
                )
            )
            if name == "ask_user"
            else None
        )
        completed = await connection.scalar(
            select(operations.c.id).where(
                operations.c.owner_key == f"run:{run.id}",
                operations.c.logical_key == logical_key,
                operations.c.status == "succeeded",
            )
        )
    if answered is None and completed is None:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The user ended this task. No new tool action may start; provide the closing response.",
            403,
        )


class DecisionState(AgentState[Any]):
    zeek_finish_input_id: NotRequired[str]
    zeek_decision_message_ids: NotRequired[list[str]]
    zeek_decision_projection_scope: NotRequired[str]


class UserDecisionMiddleware(AgentMiddleware[DecisionState, Any]):
    state_schema = DecisionState

    def __init__(self, database: Database, run: Run, settle: Callable[[], Awaitable[None]]) -> None:
        self.database, self.run, self.settle = database, run, settle
        self.projection_scope = new_id("decision-projection")

    async def abefore_model(self, state: DecisionState, runtime: Any) -> dict[str, Any] | None:
        known = {message.id for message in state["messages"]} | set(
            state.get("zeek_decision_message_ids", [])
        )
        async with self.database.engine.connect() as connection:
            rows = await connection.scalars(
                message_view(self.run.session_id, role="user").where(
                    messages.c.turn_id == self.run.turn_id,
                )
            )
            saved = [Message.model_validate(value) for value in rows]
        additions = [
            HumanMessage(
                id=message.id,
                content="\n".join(
                    block.text or "" for block in message.content_blocks if block.type == "text"
                ),
            )
            for message in saved
            if message.source_ids and message.id not in known
        ]
        finish = await latest_completion(self.database, self.run)
        if finish:
            await self.settle()
        return {
            **({"messages": additions} if additions else {}),
            "zeek_finish_input_id": finish or "",
            "zeek_decision_message_ids": [message.id for message in saved if message.source_ids],
            "zeek_decision_projection_scope": self.projection_scope,
        }

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any] | ExtendedModelResponse[Any]:
        recovered = None
        if request.state.get("zeek_decision_projection_scope") != self.projection_scope:
            # A resumed model can bypass before_model even when its old decision
            # IDs are present. Refresh accepted inputs once in this runtime scope.
            # Healthy calls already ran the hook and do not need another database read.
            recovered = await self.abefore_model(
                cast(DecisionState, request.state), request.runtime
            )
            if recovered:
                request = request.override(
                    messages=[*request.messages, *recovered.get("messages", [])],
                    state=cast(
                        DecisionState,
                        {
                            **request.state,
                            **recovered,
                            "messages": [
                                *request.state["messages"],
                                *recovered.get("messages", []),
                            ],
                        },
                    ),
                )
        if request.state.get("zeek_finish_input_id"):
            original = request.system_message
            blocks: list[Any] = list(original.content_blocks) if original else []
            blocks.append(
                {
                    "type": "text",
                    "text": (
                        "The latest trusted USER decision explicitly ends the current task "
                        "with the saved work. "
                        "Do not start more work, tools, development, delegation, or verification. "
                        "Give one brief closing response in the user's language, then end. "
                        "Preserve completed progress. Unfinished checks remain unverified; "
                        "do not claim that stopping made them pass. "
                        "Do not propose another work cycle."
                    ),
                }
            )
            request = request.override(tools=[], system_message=SystemMessage(content=blocks))
        response = await handler(request)
        if recovered:
            return ExtendedModelResponse(
                model_response=ModelResponse(
                    result=[*recovered.get("messages", []), *response.result],
                    structured_response=response.structured_response,
                ),
                command=Command(
                    update={key: value for key, value in recovered.items() if key != "messages"}
                ),
            )
        return response
