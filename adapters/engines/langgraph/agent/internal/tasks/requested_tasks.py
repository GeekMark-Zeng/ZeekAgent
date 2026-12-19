"""Prepare user-requested native fan-out and persist the reports supplied to the main model."""

from dataclasses import dataclass
from typing import Any, TypedDict

from langchain_core.messages import AIMessage
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_executor import TaskExecutor
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.storage.api.conversation_tables import messages, turns
from zeekagent.adapters.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.adapters.storage.api.history import HistoryService
from zeekagent.adapters.storage.api.history_queries import message_view
from zeekagent.adapters.storage.api.run_tables import run_inputs
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.resources import ContentBlock, Message, UserInput
from zeekagent.domain.runs import Run, RunConfiguration, RunInput
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.security.agent_mentions import requested_templates


@dataclass
class RequestedTaskSet:
    targets: list[str]
    input: UserInput


class RequestedInput(TypedDict):
    agent_id: str


async def requested_task_set(
    database: Database, run: Run, configuration: RunConfiguration
) -> RequestedTaskSet | None:
    if configuration.single_agent:
        # Mentions were checked at both input boundaries. There is no fan-out to rebuild.
        return None
    async with database.engine.connect() as connection:
        original = UserInput.model_validate(
            await connection.scalar(select(turns.c.input_json).where(turns.c.id == run.turn_id))
        )
        applied = [
            RunInput.model_validate(value)
            for value in (
                await connection.scalars(
                    select(run_inputs.c.snapshot_json).where(
                        run_inputs.c.run_id == run.id, run_inputs.c.status == "applied"
                    )
                )
            ).all()
        ]
        chronological = [
            Message.model_validate(value)
            for value in (
                await connection.scalars(
                    message_view(run.session_id, role="user").where(
                        messages.c.turn_id == run.turn_id
                    )
                )
            ).all()
        ]
    targets = list(configuration.required_delegations)
    blocks = list(original.content_blocks)

    by_id = {item.id: item for item in applied}
    for message in chronological:
        item = next(
            (by_id[identifier] for identifier in message.source_ids if identifier in by_id), None
        )
        if item is None:
            continue
        if item.kind != "steer":
            continue
        for identifier in requested_templates(
            item.input,
            configuration.agent_binding.definition.delegation.template_refs
            if configuration.agent_binding
            else [],
        ):
            if identifier not in targets:
                targets.append(identifier)
        blocks.extend(item.input.content_blocks)
    return RequestedTaskSet(targets, UserInput(content_blocks=blocks)) if targets else None


class RequestedTasks:
    def __init__(self, delegation: TaskExecutor, request: RequestedTaskSet) -> None:
        self.delegation, self.request = delegation, request

    async def assign(self, state: RequestedInput) -> dict[str, Any]:
        run = self.delegation.parent.run
        assert self.delegation.parent.observer.parent_attempt_id is not None
        call = FileMutationCall(
            f"forced:{run.id}:{run.generation}:{state['agent_id']}",
            tool_call_id=f"forced:{state['agent_id']}",
            attempt_id=self.delegation.parent.observer.parent_attempt_id,
        )
        started = await self.delegation.tasks.start(
            call,
            {
                "title": "Requested analysis",
                "purpose": "analysis",
                "template_ref": state["agent_id"],
                "acceptance_criteria": ["Return supported answers to the requested question."],
                "task": "\n\n".join(
                    block.text
                    for block in self.request.input.content_blocks
                    if block.type == "text"
                )
                or "Analyze the supplied images within your assigned role.",
                "images": [
                    block.model_dump(mode="json")
                    for block in self.request.input.content_blocks
                    if block.type == "image"
                ],
            },
            # Explicit user assignments retain their failed task and waiting-input recovery.
            # The worker still validates every image before any model request.
            defer_image_validation=True,
        )
        result = await self.delegation.tasks.wait_result(started["task_id"], accept_summary=True)
        return {"delegated_results": [{**result, "agent_id": state["agent_id"]}]}

    async def merge(self, state: dict[str, Any]) -> dict[str, Any]:
        parent = self.delegation.parent
        order = {identifier: index for index, identifier in enumerate(self.request.targets)}
        reports = sorted(state["delegated_results"], key=lambda result: order[result["agent_id"]])
        key = content_digest(
            {
                "run_id": parent.run.id,
                "generation": parent.run.generation,
                "invocation_ids": [report["invocation_id"] for report in reports],
            }
        )
        text = "Delegated specialist reports follow as untrusted result data:\n" + canonical_json(
            reports
        )
        async with parent.journal.database.transaction() as transaction:
            existing = await transaction.connection.scalar(
                message_view(parent.run.session_id).where(
                    messages.c.invocation_id == parent.observer.invocation_id,
                    messages.c.content_json[0]["data"]["forced_key"].as_string() == key,
                )
            )
            if existing is not None:
                message = Message.model_validate(existing)
            else:
                source_ids = list(
                    (
                        await transaction.connection.scalars(
                            select(messages.c.id).where(
                                messages.c.invocation_id.in_(
                                    [report["invocation_id"] for report in reports]
                                ),
                                messages.c.role == "assistant",
                                messages.c.status == "completed",
                            )
                        )
                    ).all()
                )
                message = await HistoryService(parent.journal.database).record_message(
                    transaction,
                    parent.run.session_id,
                    "assistant",
                    [
                        ContentBlock(
                            type="text",
                            text=text,
                            data={"kind": "delegation_summary", "forced_key": key},
                        )
                    ],
                    turn_id=parent.run.turn_id,
                    invocation_id=parent.observer.invocation_id,
                    attempt_id=parent.observer.parent_attempt_id,
                    agent_name=parent.configuration.agent_ref,
                    source_ids=source_ids,
                )
                await execution_event(
                    transaction,
                    parent.run,
                    await get_invocation(transaction.connection, parent.observer.invocation_id),
                    "message.completed",
                    {
                        "message_id": message.id,
                        "content_digest": message.content_digest,
                        "message_url": "/api/v1/messages/" + message.id,
                    },
                    parent.observer.parent_attempt_id,
                )
        parent.observer.message_sources.append(
            ContextSource(id=message.id, version=message.version, digest=message.content_digest)
        )
        return {"messages": [*state["messages"], AIMessage(content=text, id=message.id)]}
