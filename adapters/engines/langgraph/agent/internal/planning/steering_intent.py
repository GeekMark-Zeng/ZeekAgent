"""Resolve steering in the existing intent call and publish its actual model-authored reply."""

from typing import TYPE_CHECKING, Any

from langchain_core.messages import AIMessage
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.execution import require_running
from zeekagent.adapters.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.adapters.storage.api.history import HistoryService
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.adapters.storage.api.run_tables import run_inputs
from zeekagent.adapters.storage.api.task_constraints import read_scope, save_scope, scope_id
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.pipeline import IntentDecision
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import RunInput
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.domain.steering import SteeringAssessment, SteeringState
from zeekagent.domain.task_constraints import TaskConstraintState
from zeekagent.resources.prompts.conversation import LANGUAGE_GUIDANCE

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.planning.intent import IntentStage


async def steering_inputs(stage: "IntentStage", scope: TaskConstraintState | None) -> list[str]:
    if scope is None or stage.configuration.execution_scope_id is not None:
        return []
    pending = [
        item.id
        for item in scope.inputs[scope.processed :]
        if item.kind == "input" and item.run_id == stage.run.id
    ]
    async with stage.driver.runs.database.engine.connect() as connection:
        saved = set(
            await connection.scalars(
                select(run_inputs.c.id).where(
                    run_inputs.c.id.in_(pending),
                    run_inputs.c.run_id == stage.run.id,
                    run_inputs.c.snapshot_json["kind"].as_string() == "steer",
                    run_inputs.c.status == "applied",
                )
            )
        )
    return [identifier for identifier in pending if identifier in saved]


async def task_context(stage: "IntentStage") -> list[AgentTask]:
    if stage.run.development_id is None:
        return []
    async with stage.driver.runs.database.engine.connect() as connection:
        values = await connection.scalars(
            select(agent_tasks.c.snapshot_json).where(
                agent_tasks.c.development_id == stage.run.development_id,
            )
        )
        return [
            task
            for value in values
            if (task := AgentTask.model_validate(value)).managed_by == "coordinator"
        ]


def interpretation_prompt(
    scope: TaskConstraintState,
    tasks: list[AgentTask],
    *,
    progress: dict[str, Any] | None = None,
) -> str:
    return (
        "\nYou are the main agent interpreting new in-run USER guidance before continuing. "
        "Return steering as part of this same decision, not a separate acknowledgement call. "
        "Read the latest user input together with the original goal, existing progress and "
        "assignments. Explain its concrete meaning and your next action naturally in reply. "
        "The previously admitted request is retained context, not a fresh change. Interpret "
        "only the new pending guidance. Use the recorded execution phases to distinguish "
        "completed implementation from remaining verification or delivery. Do not announce "
        "completed steps as future work or restart them for a presentation-only change. "
        "Do not use a fixed receipt, merely repeat the request, or imply work is finished. "
        "Choose response_only only for presentation or explanation changes that leave the "
        "objective and acceptance criteria unchanged. Use adjustment for changed requirements "
        "and replacement when the user overturns the objective or architecture. Preserve "
        "unaffected requirements; list superseded decisions explicitly. You may redesign, "
        "change collaboration or adjust strategy even near delivery. Identify assignments "
        "whose existing results or instructions are no longer sufficient in affected_task_ids. "
        "Their dependents are also held until revised or retired. "
        "Service-owned verification is invalidated by the acceptance revision; "
        "do not try to revise or retire its internal assignments. Do not automatically restart "
        "unaffected work. Permissions and file ownership remain independently enforced. "
        "Acceptance must remain externally verifiable; no wording can waive required checks. "
        "When the latest USER explicitly asks to end further work and deliver only existing "
        "evidence, set finish_evidence to its exact task-ending statement. This requests safe "
        "closure with unfinished checks disclosed, never a verification pass. Do not set it for "
        "a status question, quoted command, condition, or an explanation followed by continued "
        "work. Otherwise leave finish_evidence empty. "
        + LANGUAGE_GUIDANCE
        + "\nPrevious resolved guidance and current assignments (data):\n"
        + canonical_json(
            {
                "execution_progress": progress or {},
                "previous": scope.steering.assessment.model_dump(mode="json")
                if scope.steering
                and scope.inputs
                and scope.steering.run_id == scope.inputs[-1].run_id
                else None,
                "tasks": [
                    {
                        "id": task.id,
                        "status": task.status,
                        "retired": task.retired,
                        "task": task.contract.task,
                        "acceptance_criteria": [
                            value for value in task.contract.acceptance_criteria
                        ],
                        "non_goals": [value for value in task.contract.non_goals],
                        "writable_paths": [value for value in task.contract.writable_paths],
                        "depends_on": [value for value in task.contract.depends_on],
                        "summary": str(task.result.get("summary", ""))[:1500],
                    }
                    for task in tasks
                ],
            }
        )
    )


async def save_interpretation(
    stage: "IntentStage",
    transaction: Transaction,
    scope: TaskConstraintState,
    assessment: SteeringAssessment,
    intent: IntentDecision,
    input_ids: list[str],
    observed_tasks: list[AgentTask],
) -> SteeringState:
    connection = transaction.connection
    run = run_record(await run_row(connection, stage.run.id))
    require_running(run, stage.run.generation)
    if run.pending_input_ids:
        raise SteeringBoundary()
    if assessment.finish_evidence:
        value = await connection.scalar(
            select(run_inputs.c.snapshot_json).where(
                run_inputs.c.id == input_ids[-1],
                run_inputs.c.run_id == run.id,
                run_inputs.c.snapshot_json["kind"].as_string() == "steer",
                run_inputs.c.status == "applied",
            )
        )
        source = RunInput.model_validate(value) if value is not None else None
        text = (
            "\n".join(block.text for block in source.input.content_blocks if block.type == "text")
            if source is not None
            else ""
        )
        if (
            source is None
            or source.applied_generation != run.generation
            or assessment.finish_evidence not in text
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Task-ending evidence must come from the latest admitted user guidance.",
                403,
            )
    same_run = scope.steering is not None and scope.steering.run_id == run.id
    if not same_run:
        scope.acceptance_revision = 0
    if assessment.change == "response_only" and same_run:
        assert scope.steering is not None
        assessment = assessment.model_copy(
            update={
                "objective": scope.steering.assessment.objective,
                "acceptance_criteria": scope.steering.assessment.acceptance_criteria,
            }
        )
    current = (
        [
            AgentTask.model_validate(value)
            for value in await connection.scalars(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.development_id == stage.run.development_id,
                )
            )
        ]
        if stage.run.development_id
        else []
    )
    contracts = {task.id: content_digest(task.contract.model_dump(mode="json")) for task in current}
    if any(
        contracts.get(task.id) != content_digest(task.contract.model_dump(mode="json"))
        for task in observed_tasks
    ):
        raise SteeringBoundary()
    affected = set(assessment.affected_task_ids)
    while True:
        expanded = affected | {
            task.id
            for task in current
            if task.managed_by == "coordinator" and set(task.contract.depends_on) & affected
        }
        if expanded == affected:
            break
        affected = expanded
    for identifier in affected:
        scope.steering_tasks[identifier] = scope.sequence
    if assessment.change != "response_only":
        scope.acceptance_revision = scope.sequence
    invocation = await get_invocation(connection, stage.observer.invocation_id)
    message = await HistoryService(stage.driver.runs.database).record_message(
        transaction,
        run.session_id,
        "assistant",
        [ContentBlock(type="text", text=assessment.reply)],
        turn_id=run.turn_id,
        invocation_id=invocation.id,
        agent_name=invocation.agent_ref,
        source_ids=input_ids,
    )
    resolution = SteeringState(
        run_id=run.id,
        sequence=scope.sequence,
        input_ids=input_ids,
        assessment=assessment,
        intent=intent,
        message_id=message.id,
    )
    scope.steering = resolution
    await save_scope(connection, scope)
    await execution_event(
        transaction,
        run,
        invocation,
        "message.completed",
        {
            "message_id": message.id,
            "content_digest": message.content_digest,
            "message_url": f"/api/v1/messages/{message.id}",
        },
    )
    return resolution


async def current_interpretation(stage: "IntentStage") -> SteeringState | None:
    async with stage.driver.runs.database.engine.connect() as connection:
        scope = await read_scope(connection, scope_id(stage.run))
    if (
        scope is None
        or scope.pending
        or scope.steering is None
        or scope.steering.sequence != scope.processed
    ):
        return None
    return scope.steering if scope.steering.run_id == stage.run.id else None


def interpretation_result(state: dict[str, Any], value: SteeringState) -> dict[str, Any]:
    messages = list(state.get("messages", []))
    if not any(message.id == value.message_id for message in messages):
        messages.append(AIMessage(content=value.assessment.reply, id=value.message_id))
    return {"intent": value.intent.model_dump(mode="json"), "messages": messages}
