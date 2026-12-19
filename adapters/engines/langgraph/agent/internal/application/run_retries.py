"""Create a fresh execution for a terminal turn without copying native checkpoint state."""

from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.agent.api.runs import (
    GRAPH_VERSION,
    RunAdmission,
    RunService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.workflow_runs import (
    WorkflowRunService,
)
from zeekagent.adapters.engines.langgraph.workflows.workflow_kernel import COMPILER_VERSION
from zeekagent.adapters.storage.api.hyperagent import control_boundary, require_control_boundary
from zeekagent.adapters.storage.api.replay_eligibility import replay_guard
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import TERMINAL_STATUSES, TurnCreate, TurnRetry
from zeekagent.domain.workflow_resources import WorkflowRunCreate


class RunRetryService:
    def __init__(self, runs: RunService, workflows: WorkflowRunService) -> None:
        self.runs, self.workflows = runs, workflows

    async def retry(self, turn_id: str, request: TurnRetry, key: str) -> MutationResult:
        path = f"/api/v1/turns/{turn_id}/runs"
        semantics = request.model_dump(mode="json", exclude_unset=True)
        cached = await self.runs.database.replay("POST", path, key, semantics)
        if cached is not None:
            return cached
        source = await self.runs.get(request.retry_of_run_id)
        if source.turn_id != turn_id:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The retry source belongs to another turn.", 422
            )
        if source.status not in TERMINAL_STATUSES:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Only terminal runs can be retried.", 409
            )
        boundary = None
        if source.execution_limit:
            async with self.runs.database.engine.connect() as connection:
                await connection.exec_driver_sql("BEGIN")
                boundary = await control_boundary(connection, source)
        turn = await self.runs.history.get_turn(turn_id)
        old = await self.runs.configuration(source.id)
        parameters: dict[str, JsonValue] = {
            "input": turn.input.model_dump(mode="json"),
            "busy_action": "reject",
        }
        if old.development_id is not None and old.workflow is None:
            parameters.update(development_action="continue", development_id=old.development_id)
        if "model_ref" in request.model_fields_set:
            parameters["model_ref"] = request.model_ref
        elif old.model_ref is not None:
            parameters["model_ref"] = old.model_ref
        turn_request = TurnCreate.model_validate(parameters)
        prepare = self.runs.prepare_configuration
        if old.workflow is not None:
            binding = old.workflow
            prepare = self.workflows.preparer(
                binding.workflow_id,
                WorkflowRunCreate(
                    version_id=binding.version_id,
                    session_id=source.session_id,
                    input=binding.input,
                    debug=binding.debug,
                    busy_action="reject",
                ),
            )

        async def guard(transaction: Transaction) -> None:
            current = run_record(await run_row(transaction.connection, source.id))
            await require_control_boundary(transaction.connection, current, boundary)
            await replay_guard(transaction.connection, current)

        admission = RunAdmission(
            path=path,
            semantics=semantics,
            prepare=prepare,
            workflow_version_id=source.workflow_version_id,
            graph_version=COMPILER_VERSION if old.workflow else GRAPH_VERSION,
            existing_turn=turn,
            retry_of_run_id=source.id,
            guard=guard,
        )
        return await self.runs.create_turn(
            source.session_id, turn_request, key, admission=admission
        )
