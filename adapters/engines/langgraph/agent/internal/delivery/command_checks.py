"""Run deterministic checks in the durable task queue without a model request."""

import asyncio
from typing import TYPE_CHECKING, Any, Literal

from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import AgentPolicy
from zeekagent.adapters.engines.langgraph.execution.api.agent_task_lease_gate import (
    configuration_lease,
)
from zeekagent.adapters.engines.langgraph.execution.api.event_projection import GraphEventProjection
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.engines.langgraph.verification.validation_tools import ValidationTools
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import new_id
from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.ports.api.cleanup import complete_cleanup

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_invocation import (
        ObservedAgentInvocation,
    )


async def execute_command_check(
    executor: "ObservedAgentInvocation",
    call: FileMutationCall,
    configuration: RunConfiguration,
    policy: AgentPolicy,
) -> dict[str, Any]:
    task = executor.task_record
    assert task is not None and task.command_check is not None
    check = VerificationCheck.model_validate(task.command_check)
    if check.command is None or task.baseline_snapshot_id is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "A command check needs fixed inputs.", 409
        )
    journal, run = executor.parent.journal, executor.parent.run
    executor.task_lease = configuration_lease(configuration)
    await executor.authorize_parent()
    await policy.current_limit("run_validation")
    invocation = await journal.begin_invocation(
        run.id,
        run.generation,
        executor.invocation_prefix + call.logical_key,
        kind="command_check",
        agent_ref=None,
        model_ref=None,
        parent_id=executor.parent.observer.invocation_id,
        task_id=task.id,
        title=task.contract.title,
    )
    if invocation.status == "succeeded":
        return await executor.invocation_result(invocation)
    if invocation.status != "running":
        invocation = await journal.reopen_invocation(invocation.id, run.id, run.generation)
    await executor.prepare_invocation(invocation)
    await executor.event(invocation)
    attempt = await journal.begin_attempt(invocation.id, new_id("command-check"), kind="tool")
    observer = ModelObserver(journal, invocation.id, parent_attempt_id=attempt.id)
    projection = GraphEventProjection(observer)
    tools = FileToolMiddleware(
        run,
        configuration,
        executor.parent.settings,
        observer,
        projection,
        executor.parent.processes,
        executor.driver.credentials,
        executor.driver.web_transport,
        executor.tool_connections(),
    )
    status: Literal["failed", "succeeded", "cancelled"] = "failed"
    report = None
    try:
        await tools.prepare()
        copy = await tools.copy()
        assert copy is not None and tools.files is not None
        # Stable operation identity survives queue restarts and does not include a new epoch.
        validation_call = FileMutationCall(
            "check-command:" + task.id,
            tool_call_id="check-command:" + task.id,
            attempt_id=attempt.id,
        )
        result = await ValidationTools(tools).execute(
            check.command.model_dump(mode="json"),
            copy,
            tools.files,
            validation_call,
            fixed_snapshot_id=task.baseline_snapshot_id,
        )
        passed = result.get("exit_code") == 0 and result.get("termination_reason") == "completed"
        paths = list(tools.read_view.baseline.files) if tools.read_view else []
        report = VerificationReport(
            status="passed" if passed else "failed",
            summary="The configured command completed successfully."
            if passed
            else "The configured command failed; inspect its recorded process output.",
            findings=[] if passed else ["The configured command did not complete successfully."],
            affected_paths=[],
            dependency_paths=[entry.path for entry in paths],
            process_ids=[str(result["process_id"])],
        )
        status = "succeeded"
    except ServiceError as error:
        if error.details.get("recovery_required"):
            raise
        report = VerificationReport(
            status="blocked",
            summary=error.message,
            findings=[],
            affected_paths=[],
            dependency_paths=[],
            process_ids=[],
        )
        status = "succeeded"
    except asyncio.CancelledError:
        status = "cancelled"
        raise
    finally:

        async def finish() -> Any:
            await journal.finish_attempt(attempt.id, status)
            result = await journal.finish_invocation(
                invocation.id,
                status,
                report.summary if report else None,
                structured_result=report.model_dump(mode="json") if report else None,
                task_lease=executor.task_lease,
            )
            await executor.event(result)
            return result

        invocation = await complete_cleanup(finish())
        if tools.read_view is not None:
            tools.read_view.close()
    return await executor.invocation_result(invocation)
