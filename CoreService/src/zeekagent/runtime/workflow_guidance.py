"""Apply durable workflow guidance through native model hooks and proposal guards."""

from typing import Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain_core.messages import AIMessage, RemoveMessage
from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.run_inputs import RunInputService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.persistence.conversation_tables import messages
from zeekagent.persistence.execution_tables import attempts, invocations
from zeekagent.persistence.history_queries import latest_message, message_view
from zeekagent.persistence.run_tables import run_inputs
from zeekagent.persistence.transactions import Database
from zeekagent.runtime.context import ContextAssembler
from zeekagent.runtime.model_observer import ModelObserver


class WorkflowGuidanceState(AgentState[Any]):
    zeek_workflow_guidance_ids: NotRequired[list[str]]


async def workflow_in_progress(database: Database, run: Run, key: str | None = None) -> bool:
    parents = (
        select(attempts.c.parent_attempt_id)
        .where(
            attempts.c.run_id == run.id,
            attempts.c.invocation_id == invocations.c.id,
        )
        .correlate(invocations)
    )
    receipt = (
        select(messages.c.id)
        .where(
            messages.c.turn_id == run.turn_id,
            messages.c.role == "tool",
            messages.c.attempt_id.in_(parents),
        )
        .correlate(invocations)
        .exists()
    )
    statement = select(invocations.c.id).where(
        invocations.c.run_id == run.id,
        invocations.c.generation == run.generation,
        invocations.c.snapshot_json["kind"].as_string() == "workflow",
        invocations.c.parent_id.is_not(None),
        invocations.c.execution_key.startswith("workflow-tool:"),
        ~receipt,
    )
    if key is not None:
        statement = statement.where(invocations.c.execution_key == "workflow-tool:" + key)
    async with database.engine.connect() as connection:
        return await connection.scalar(statement.limit(1)) is not None


async def applied_guidance(database: Database, run: Run) -> list[Message]:
    async with database.engine.connect() as connection:
        await connection.exec_driver_sql("BEGIN")
        identifiers = set(
            (
                await connection.scalars(
                    select(run_inputs.c.id).where(
                        run_inputs.c.run_id == run.id,
                        run_inputs.c.snapshot_json["kind"].as_string() == "steer",
                        run_inputs.c.status == "applied",
                    )
                )
            ).all()
        )
        if not identifiers:
            return []
        values = (
            await connection.scalars(
                message_view(run.session_id, role="user").where(
                    messages.c.turn_id == run.turn_id,
                )
            )
        ).all()
    records = [Message.model_validate(value) for value in values]
    return [record for record in records if identifiers.intersection(record.source_ids)]


async def inline_guidance_enabled(
    database: Database, run: Run, configuration: RunConfiguration
) -> bool:
    return configuration.inline_workflow_guidance or (
        configuration.tracks_workflow_guidance and await workflow_in_progress(database, run)
    )


async def guard_proposal(
    database: Database,
    run: Run,
    source_message_id: str | None,
    *,
    apply_pending: bool = True,
) -> None:
    if apply_pending:
        await RunInputService(database).boundary(run.id, run.generation, preserve_generation=True)
    guidance = await applied_guidance(database, run)
    if not guidance:
        return
    async with database.engine.connect() as connection:
        source = await latest_message(connection, source_message_id) if source_message_id else None
    if source is None or not {record.id for record in guidance}.issubset(source.source_ids):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "New workflow guidance superseded this proposal. Reconsider the tool call first.",
            409,
        )


class WorkflowGuidanceMiddleware(AgentMiddleware[WorkflowGuidanceState, Any]):
    state_schema = WorkflowGuidanceState

    def __init__(
        self,
        artifacts: ArtifactService,
        run: Run,
        configuration: RunConfiguration,
        observer: ModelObserver,
        *,
        apply_pending: bool = True,
    ) -> None:
        self.artifacts = artifacts
        self.run = run
        self.configuration = configuration
        self.observer = observer
        self.apply_pending = apply_pending

    async def update(self, state: WorkflowGuidanceState) -> dict[str, Any] | None:
        if self.apply_pending or (
            self.configuration.tracks_workflow_guidance
            and await workflow_in_progress(self.artifacts.database, self.run)
        ):
            await RunInputService(self.artifacts.database).boundary(
                self.run.id,
                self.run.generation,
                preserve_generation=True,
            )
        records = await applied_guidance(self.artifacts.database, self.run)
        if self.configuration.replay_preview_id is not None:
            from zeekagent.runtime.replay import read_preview

            _, payload = await read_preview(
                self.artifacts.database, self.configuration.replay_preview_id
            )
            historical = [
                Message.model_validate(item) for item in payload.get("workflow_guidance", [])
            ]
            self.observer.checkpoint_message_ids.update(item.id for item in historical)
            records = historical + records
        binding = self.configuration.model_binding
        assert binding is not None
        context = await ContextAssembler(
            self.artifacts.database,
            image_loader=self.artifacts.image_input,
        ).project(records, binding.profile)
        existing = {source.id for source in self.observer.message_sources}
        self.observer.message_sources.extend(
            source for source in context.message_sources if source.id not in existing
        )
        seen = set(state.get("zeek_workflow_guidance_ids", []))
        added = [message for message in context.messages if message.id not in seen]
        if not added:
            return None
        self.observer.context_diagnostics.extend(context.diagnostics)
        return {
            "messages": added,
            "zeek_workflow_guidance_ids": [record.id for record in records],
        }

    async def abefore_model(
        self, state: WorkflowGuidanceState, runtime: Any
    ) -> dict[str, Any] | None:
        return await self.update(state)

    @hook_config(can_jump_to=["model"])
    async def aafter_model(
        self, state: WorkflowGuidanceState, runtime: Any
    ) -> dict[str, Any] | None:
        update = await self.update(state)
        if update is None:
            return None
        latest = next(
            (
                index
                for index in range(len(state["messages"]) - 1, -1, -1)
                if isinstance(state["messages"][index], AIMessage)
            ),
            None,
        )
        if latest is not None:
            update["messages"] = [
                RemoveMessage(id=message.id)
                for message in state["messages"][latest:]
                if message.id is not None
            ] + update["messages"]
        return {**update, "jump_to": "model", "structured_response": None}
