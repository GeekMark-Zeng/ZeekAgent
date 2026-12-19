"""Recoverable native state edits across separate business and checkpoint connections."""

import asyncio
from typing import Any

from langgraph.errors import InvalidUpdateError
from sqlalchemy import insert, select, update

from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    reject_unknown_effects,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.workflow_debug import (
    WorkflowDebugService,
)
from zeekagent.adapters.storage.api.debug_tables import workflow_edits
from zeekagent.adapters.storage.api.run_repository import (
    check_identity,
    run_event,
    run_record,
    run_row,
    save_run,
)
from zeekagent.adapters.storage.api.run_tables import run_questions
from zeekagent.adapters.storage.api.transactions import (
    MutationResult,
    Transaction,
    request_fingerprint,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.workflow_debug import DebugUpdate
from zeekagent.workflows.workflow_schemas import validate_value


async def reject_pending_edit(transaction: Transaction, run_id: str) -> None:
    pending = await transaction.connection.scalar(
        select(workflow_edits.c.id)
        .where(workflow_edits.c.run_id == run_id, workflow_edits.c.status == "prepared")
        .limit(1)
    )
    if pending is not None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "A workflow state edit is being reconciled.", 409
        )


class WorkflowStateEdits:
    def __init__(self, debug: WorkflowDebugService) -> None:
        self.debug, self.database = debug, debug.database
        self.lock = asyncio.Lock()

    async def update(
        self, run_id: str, request: DebugUpdate, version: int, key: str
    ) -> MutationResult:
        if request.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree.", 422
            )
        path = f"/api/v1/runs/{run_id}/debug/updates"
        body = request.model_dump(mode="json", exclude_unset=True)
        headers = {"If-Match": f'"{version}"'}
        async with self.lock:
            cached = await self.database.replay("POST", path, key, body, semantic_headers=headers)
            if cached is not None:
                return cached
            run, compiled, dependencies = await self.debug.binding(run_id)
            kernel = await self.debug.versions.factory.build(
                compiled.document, dependencies, compiled.id, checkpointer=self.debug.saver
            )
            reference = request.checkpoint_ref
            config: Any = {
                "configurable": {
                    "thread_id": reference.thread_id,
                    "checkpoint_ns": reference.checkpoint_ns,
                    "checkpoint_id": reference.checkpoint_id,
                }
            }
            state = await kernel.graph.aget_state(config)
            identity = request_fingerprint(body, headers)
            async with self.database.transaction() as transaction:
                existing = (
                    (
                        await transaction.connection.execute(
                            select(workflow_edits).where(
                                workflow_edits.c.run_id == run_id, workflow_edits.c.key == key
                            )
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                if existing is not None:
                    if existing["request_hash"] != identity:
                        raise ServiceError(
                            ErrorCode.IDEMPOTENCY_CONFLICT,
                            "The edit key was used for another request.",
                            409,
                        )
                    edit = dict(existing)
                    if edit["status"] == "failed":
                        raise ServiceError(
                            ErrorCode.INVALID_REQUEST,
                            "This state edit failed validation; submit a new edit.",
                            422,
                        )
                else:
                    run = run_record(await run_row(transaction.connection, run_id))
                    check_identity(run, version=version, generation=request.expected_generation)
                    if (
                        run.status not in {"paused", "waiting_input"}
                        or run.checkpoint_ref != reference
                        or run.checkpoint_sync != "confirmed"
                    ):
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "Edit the current confirmed paused workflow checkpoint.",
                            409,
                        )
                    if run.pending_input_ids or run.pending_approval_ids or reference.checkpoint_ns:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "Resolve pending inputs and approvals before a root state edit.",
                            409,
                        )
                    await reject_pending_edit(transaction, run_id)
                    await reject_unknown_effects(transaction, run_id)
                    if not state.values or (
                        state.values.get("run_id"),
                        state.values.get("generation"),
                        state.values.get("config_digest"),
                    ) != (run_id, run.generation, run.config_digest):
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT, "The checkpoint identity changed.", 409
                        )
                    values, as_node = self.prepare_values(kernel, state, request)
                    edit = {
                        "id": new_id("workflow_edit"),
                        "run_id": run_id,
                        "key": key,
                        "request_hash": identity,
                        "status": "prepared",
                        "payload": {
                            "request": body,
                            "version": version,
                            "values": values,
                            "as_node": as_node,
                            "previous_status": run.status,
                        },
                    }
                    await transaction.connection.execute(insert(workflow_edits).values(**edit))
                    await save_run(
                        transaction, run.model_copy(update={"status": "recovery_required"})
                    )
            return await self.apply(edit, kernel)

    @staticmethod
    def prepare_values(
        kernel: Any, state: Any, request: DebugUpdate
    ) -> tuple[dict[str, Any], str | None]:
        document = kernel.nodes.bindings.document
        if request.mode == "skip":
            if len(state.interrupts) > 1:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Resolve parallel questions before replacing this node through the debugger.",
                    409,
                )
            name = request.node_id
            outcome = state.values.get(kernel.nodes.outcomes.get(name, ""), {})
            if (
                outcome.get("status") != "failed"
                or kernel.completion_names.get(name) not in state.next
            ):
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "Only a failed pending node can receive a replacement.",
                    422,
                )
            validate_value(
                kernel.nodes.bindings.outputs[name],
                request.replacement_output,
                "/replacement_output",
            )
            return {
                kernel.nodes.outcomes[name]: {
                    **outcome,
                    "status": "succeeded",
                    "output": request.replacement_output,
                }
            }, kernel.node_names[name]
        values = request.values or {}
        allowed = {
            name
            for name in kernel.nodes.fields
            if name not in document.reducers or document.reducers[name].kind == "replace"
        }
        if set(values) - allowed:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Only declared State fields with replace semantics are editable.",
                422,
            )
        combined = {**kernel.nodes.project(dict(state.values))["state"], **values}
        validate_value(kernel.nodes.bindings.state, combined, "/values")
        if state.interrupts:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Answer native interrupts before editing workflow State.",
                409,
            )
        as_node = None
        if request.node_id is not None:
            completed = {
                record["node_id"] for record in state.values.get("workflow_records", {}).values()
            }
            if request.node_id not in completed:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "The branch source must be a completed node.", 422
                )
            as_node = kernel.completion_names[request.node_id]
        elif not state.values.get("workflow_records") and state.next == (
            kernel.node_names[document.entry],
        ):
            as_node = "__start__"
        return {kernel.nodes.fields[name]: value for name, value in values.items()}, as_node

    async def apply(self, edit: dict[str, Any], kernel: Any) -> MutationResult:
        payload = edit["payload"]
        request = DebugUpdate.model_validate(payload["request"])
        reference = request.checkpoint_ref
        latest_config: Any = {"configurable": {"thread_id": reference.thread_id}}
        current = await kernel.graph.aget_state(latest_config)
        if current.values.get("workflow_edit_id") != edit["id"]:
            if (
                current.config.get("configurable", {}).get("checkpoint_id")
                != reference.checkpoint_id
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The checkpoint advanced outside the prepared edit.",
                    409,
                )
            try:
                await kernel.graph.aupdate_state(
                    current.config,
                    {**payload["values"], "workflow_edit_id": edit["id"]},
                    as_node=payload["as_node"],
                )
            except InvalidUpdateError as error:
                async with self.database.transaction() as transaction:
                    run = run_record(await run_row(transaction.connection, edit["run_id"]))
                    await save_run(
                        transaction, run.model_copy(update={"status": payload["previous_status"]})
                    )
                    await transaction.connection.execute(
                        update(workflow_edits)
                        .where(workflow_edits.c.id == edit["id"])
                        .values(status="failed")
                    )
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "This parallel boundary needs a completed node_id as the branch source.",
                    422,
                ) from error
            current = await kernel.graph.aget_state(latest_config)
        run = await self.debug.runs.get(edit["run_id"])
        result = self.debug.project(run, kernel, current)

        async def finalize(transaction: Transaction) -> MutationResult:
            run = run_record(await run_row(transaction.connection, edit["run_id"]))
            check_identity(run, generation=request.expected_generation)
            if run.status not in {"recovery_required", "cancelling", "cancelled"}:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The run changed during its prepared state edit.",
                    409,
                )
            await transaction.connection.execute(
                update(run_questions)
                .where(run_questions.c.run_id == run.id, run_questions.c.status == "pending")
                .values(
                    status="superseded",
                    version=run_questions.c.version + 1,
                    updated_at=utc_now().isoformat(),
                )
            )
            run = await save_run(
                transaction,
                run.model_copy(
                    update={
                        "checkpoint_ref": result.checkpoint_ref,
                        "checkpoint_sync": "confirmed",
                        "status": "paused" if run.status == "recovery_required" else run.status,
                    }
                ),
            )
            await transaction.connection.execute(
                update(workflow_edits)
                .where(workflow_edits.c.id == edit["id"])
                .values(status="completed")
            )
            await run_event(
                transaction,
                run,
                "checkpoint.confirmed",
                {
                    "checkpoint_ref": result.checkpoint_ref.model_dump(mode="json"),
                    "superstep": result.superstep,
                },
            )
            await run_event(
                transaction,
                run,
                "run.status",
                {
                    "status": run.status,
                    "version": run.version,
                    "reason": "A typed workflow State edit created a new checkpoint.",
                },
            )
            return MutationResult(status_code=200, body=result.model_dump(mode="json"))

        return await self.database.mutate(
            "POST",
            f"/api/v1/runs/{run.id}/debug/updates",
            edit["key"],
            payload["request"],
            finalize,
            semantic_headers={"If-Match": f'"{payload["version"]}"'},
        )

    async def recover(self) -> None:
        async with self.database.engine.connect() as connection:
            pending = (
                (
                    await connection.execute(
                        select(workflow_edits).where(workflow_edits.c.status == "prepared")
                    )
                )
                .mappings()
                .all()
            )
        for edit in pending:
            try:
                _, version, dependencies = await self.debug.binding(edit["run_id"])
                kernel = await self.debug.versions.factory.build(
                    version.document, dependencies, version.id, checkpointer=self.debug.saver
                )
                await self.apply(dict(edit), kernel)
            except ServiceError:
                continue
