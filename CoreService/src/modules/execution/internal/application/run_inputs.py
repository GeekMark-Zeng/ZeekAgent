"""Persist steering and answers, then apply them at an explicit execution boundary."""

from collections.abc import Iterable
from contextlib import nullcontext
from dataclasses import dataclass
from typing import TYPE_CHECKING

from jsonschema import Draft202012Validator
from pydantic import JsonValue
from sqlalchemy import insert, select, update

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import Run, RunConfiguration, RunInput, RunInputCreate
from zeekagent.domain.serialization import canonical_json, content_digest, new_id, utc_now
from zeekagent.domain.skills import Skill
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.modules.execution.internal.application import mcp_elicitation, workflow_questions
from zeekagent.modules.execution.internal.application.mcp_elicitation import answer as mcp_answer
from zeekagent.modules.execution.internal.application.workflow_questions import (
    answer as workflow_answer,
)
from zeekagent.modules.execution.internal.configuration.agent_mentions import requested_templates
from zeekagent.modules.execution.internal.configuration.skill_selection import (
    validate_skill_selection,
)
from zeekagent.modules.storage.api import run_tables as tables
from zeekagent.modules.storage.api.approval_repository import supersede_approvals
from zeekagent.modules.storage.api.history import HistoryService
from zeekagent.modules.storage.api.restore_guard import pending_restored_runs
from zeekagent.modules.storage.api.run_repository import (
    check_identity,
    run_event,
    run_record,
    run_row,
    save_run,
)
from zeekagent.modules.storage.api.transactions import Database, MutationResult, Transaction

if TYPE_CHECKING:
    from langgraph.types import Interrupt


@dataclass(frozen=True)
class Boundary:
    run: Run
    applied_inputs: tuple[RunInput, ...]


def validate_steer(configuration: RunConfiguration, value: UserInput) -> None:
    validate_skill_selection(
        value.selected_skill_ids,
        [Skill.model_validate(value) for value in configuration.skills],
        configuration.agent_binding,
    )

    targets = requested_templates(
        value,
        configuration.agent_binding.definition.delegation.template_refs
        if configuration.agent_binding
        else [],
    )
    if targets and configuration.harness:
        configuration.harness.require_delegation()
    if targets and (
        configuration.tool_permissions is None
        or any(
            limit.allowed_tools is not None and "start_agent_task" not in limit.allowed_tools
            for limit in ToolPermissionSnapshot.model_validate(
                configuration.tool_permissions
            ).limits("frozen")
        )
    ):
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "This run does not permit delegation.", 403)


async def accept_input(transaction: Transaction, run: Run, item: RunInput) -> Run:
    await transaction.connection.execute(
        insert(tables.run_inputs).values(
            id=item.id,
            version=1,
            created_at=item.created_at.isoformat(),
            updated_at=item.created_at.isoformat(),
            run_id=run.id,
            status="pending",
            expected_generation=run.generation,
            snapshot_json=item.model_dump(mode="json"),
        )
    )
    if item.kind == "answer":
        await transaction.connection.execute(
            update(tables.run_questions)
            .where(tables.run_questions.c.id == item.question_id)
            .values(
                status="answer_received",
                input_id=item.id,
                version=tables.run_questions.c.version + 1,
                updated_at=item.created_at.isoformat(),
            )
        )
    from zeekagent.domain.task_constraints import ScopeInput
    from zeekagent.modules.storage.api.task_constraints import accept_scope_input

    await accept_scope_input(
        transaction.connection,
        run,
        ScopeInput(kind="input", id=item.id, run_id=run.id),
    )
    updated = await save_run(
        transaction,
        run.model_copy(
            update={
                "pending_input_ids": [*run.pending_input_ids, item.id],
            }
        ),
    )
    await run_event(
        transaction,
        updated,
        "input.accepted",
        {
            "input_id": item.id,
            "status": "pending",
            "applied_generation": None,
        },
        activity_subject=item.question_id if item.kind == "answer" else None,
    )
    return updated


class RunInputService:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.history = HistoryService(database)

    async def submit(
        self,
        run_id: str,
        request: RunInputCreate,
        version: int,
        key: str,
    ) -> MutationResult:
        async def submit(transaction: Transaction) -> MutationResult:
            row = await run_row(transaction.connection, run_id)
            run = run_record(row)
            check_identity(run, version=version, generation=request.expected_generation)
            restored_answer = (
                run.status == "recovery_required"
                and request.kind == "answer"
                and run.id in await pending_restored_runs(transaction.connection)
            )
            if not restored_answer and run.status not in {
                "running",
                "paused",
                "waiting_input",
                "waiting_approval",
            }:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "This run cannot accept steering or answers.",
                    409,
                )
            configuration = RunConfiguration.model_validate(
                await transaction.connection.scalar(
                    select(tables.config_snapshots.c.snapshot_json).where(
                        tables.config_snapshots.c.id == row["config_snapshot_id"]
                    )
                )
            )
            if request.kind == "steer":
                validate_steer(configuration, request.input)
            now = utc_now()
            item = RunInput(
                id=new_id("input"),
                created_at=now,
                updated_at=now,
                run_id=run_id,
                **request.model_dump(),
            )
            if request.kind == "answer":
                question = (
                    (
                        await transaction.connection.execute(
                            select(tables.run_questions).where(
                                tables.run_questions.c.id == request.question_id,
                                tables.run_questions.c.run_id == run_id,
                                tables.run_questions.c.generation == run.generation,
                            )
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                if question is None:
                    raise ServiceError(
                        ErrorCode.RESOURCE_NOT_FOUND,
                        "No matching question exists for this run generation.",
                        404,
                    )
                if question["status"] != "pending":
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "This question already has an answer or was superseded.",
                        409,
                    )
                if not Draft202012Validator(question["input_schema"]).is_valid(
                    request.input.model_dump(mode="json")
                ):
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST,
                        "The answer does not match the question input schema.",
                        422,
                    )
                if question["reason"] == "mcp_elicitation":
                    mcp_answer(question["input_schema"], request.input)
                if question["reason"] == "workflow":
                    workflow_answer(question["input_schema"], request.input)
            await accept_input(transaction, run, item)
            return MutationResult(
                status_code=202,
                body=item.model_dump(mode="json"),
                headers={"ETag": f'"{item.version}"', "Location": f"/api/v1/runs/{run_id}"},
            )

        from zeekagent.modules.storage.api.task_constraints import scope_id
        from zeekagent.modules.storage.api.task_scope_admission import scope_lock

        async with self.database.engine.connect() as connection:
            target = run_record(await run_row(connection, run_id))
        async with scope_lock(self.database, scope_id(target)):
            return await self.database.mutate(
                "POST",
                f"/api/v1/runs/{run_id}/inputs",
                key,
                request.model_dump(mode="json"),
                submit,
                semantic_headers={"If-Match": f'"{version}"'},
            )

    async def request_question(
        self,
        run_id: str,
        generation: int,
        prompt: str,
        input_schema: dict[str, JsonValue],
        reason: str,
        *,
        request_key: str | None = None,
        recovery: bool = False,
        within: Transaction | None = None,
    ) -> str:
        Draft202012Validator.check_schema(input_schema)
        async with (
            nullcontext(within) if within is not None else self.database.transaction()
        ) as transaction:
            run = run_record(await run_row(transaction.connection, run_id))
            check_identity(run, generation=generation)
            if run.status != ("recovery_required" if recovery else "running"):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Only an executing run may ask a new question.",
                    409,
                )
            question_id = (
                new_id("question")
                if request_key is None
                else "question_" + content_digest([run_id, generation, request_key])[7:39]
            )
            existing = (
                (
                    await transaction.connection.execute(
                        select(tables.run_questions).where(tables.run_questions.c.id == question_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if existing is not None:
                if (
                    existing["run_id"],
                    existing["generation"],
                    existing["prompt"],
                    existing["input_schema"],
                    existing["reason"],
                ) != (run_id, generation, prompt, input_schema, reason):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "The stable question changed.", 409
                    )
                return question_id
            now = utc_now().isoformat()
            await transaction.connection.execute(
                insert(tables.run_questions).values(
                    id=question_id,
                    version=1,
                    created_at=now,
                    updated_at=now,
                    run_id=run_id,
                    generation=generation,
                    status="pending",
                    prompt=prompt,
                    input_schema=input_schema,
                    reason=reason,
                )
            )
            updated = await save_run(transaction, run)
            await run_event(
                transaction,
                updated,
                "input.request",
                {
                    "question_id": question_id,
                    "prompt": prompt,
                    "input_schema": input_schema,
                    "reason": reason,
                },
                activity_subject=question_id,
            )
            return question_id

    async def boundary(
        self, run_id: str, generation: int, *, preserve_generation: bool = False
    ) -> Boundary:
        from zeekagent.modules.storage.api.task_scope_admission import scope_lock

        result = await self._boundary(run_id, generation, preserve_generation)
        if isinstance(result, Boundary):
            return result
        # File effects take this lock before entering the writer. Release the read transaction
        # first, then recheck the assignment, grant and control state under that same lock.
        async with scope_lock(self.database, result):
            boundary = await self._boundary(
                run_id, generation, preserve_generation, locked_scope=result
            )
        assert isinstance(boundary, Boundary)
        return boundary

    async def _boundary(
        self,
        run_id: str,
        generation: int,
        preserve_generation: bool,
        *,
        locked_scope: str | None = None,
    ) -> Boundary | str:
        async with self.database.transaction() as transaction:
            run = run_record(await run_row(transaction.connection, run_id))
            check_identity(run, generation=generation)
            if run.status != "running":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The run must stop dispatch at this boundary.",
                    409,
                    details={"status": run.status},
                )
            deliveries = {}
            if run.execution_limit is not None and run.development_id and locked_scope is None:
                from zeekagent.modules.storage.api.hyperagent_inputs import pending_input_scope

                if await pending_input_scope(transaction.connection, run_id):
                    return run.development_id
            if locked_scope is not None and locked_scope == run.development_id:
                from zeekagent.modules.contracts.api.run_model_routes import (
                    require_configuration_routes,
                )
                from zeekagent.modules.storage.api.hyperagent_inputs import (
                    hold_input,
                    pending_run_tickets,
                    resolve_input,
                )

                tickets = await pending_run_tickets(transaction.connection, run_id)
                if tickets:
                    configuration = RunConfiguration.model_validate(
                        await transaction.connection.scalar(
                            select(tables.config_snapshots.c.snapshot_json)
                            .join(
                                tables.runs,
                                tables.runs.c.config_snapshot_id == tables.config_snapshots.c.id,
                            )
                            .where(tables.runs.c.id == run_id)
                        )
                    )
                for ticket in tickets:
                    try:
                        routed = await resolve_input(transaction.connection, ticket)
                        require_configuration_routes(configuration, routed.routes)
                        value = routed.user_input()
                        validate_steer(configuration, value)
                    except ServiceError as error:
                        await hold_input(
                            transaction,
                            ticket,
                            str(error.details.get("reason") or error.code.value),
                        )
                        continue
                    now = utc_now()
                    item = RunInput(
                        id=new_id("input"),
                        created_at=now,
                        updated_at=now,
                        run_id=run_id,
                        kind="steer",
                        input=value,
                        expected_generation=generation,
                    )
                    run = await accept_input(transaction, run, item)
                    deliveries[item.id] = routed
            pending = [
                RunInput.model_validate(value)
                for value in (
                    await transaction.connection.execute(
                        select(tables.run_inputs.c.snapshot_json)
                        .where(
                            tables.run_inputs.c.run_id == run_id,
                            tables.run_inputs.c.status == "pending",
                        )
                        .order_by(tables.run_inputs.c.created_at, tables.run_inputs.c.id)
                    )
                )
                .scalars()
                .all()
            ]
            order = {input_id: index for index, input_id in enumerate(run.pending_input_ids)}
            if set(order) != {item.id for item in pending}:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Pending input records require reconciliation before execution.",
                    409,
                )
            if not pending:
                return Boundary(run, ())
            pending.sort(key=lambda item: order[item.id])
            applicable = [item for item in pending if item.expected_generation == generation]
            next_generation = generation + int(
                not preserve_generation and any(item.kind == "steer" for item in applicable)
            )
            now = utc_now()
            applied = []
            for item in pending:
                valid = item.expected_generation == generation
                updated_item = item.model_copy(
                    update={
                        "version": item.version + 1,
                        "updated_at": now,
                        "status": "applied" if valid else "superseded",
                        "applied_generation": next_generation if valid else None,
                    }
                )
                await transaction.update_versioned(
                    tables.run_inputs,
                    item.id,
                    item.version,
                    {
                        "status": updated_item.status,
                        "updated_at": now.isoformat(),
                        "snapshot_json": updated_item.model_dump(mode="json"),
                    },
                )
                if valid:
                    delivery = deliveries.get(item.id)
                    blocks = (
                        self.history.passage_blocks(delivery.passages)
                        if delivery
                        else self.history.input_blocks(item.input)
                    )
                    if item.question_id is not None:
                        question = (
                            (
                                await transaction.connection.execute(
                                    select(
                                        tables.run_questions.c.prompt,
                                        tables.run_questions.c.input_schema,
                                    ).where(tables.run_questions.c.id == item.question_id)
                                )
                            )
                            .mappings()
                            .first()
                        )
                        for block in blocks:
                            if block.type == "text":
                                block.data = {
                                    **(block.data if isinstance(block.data, dict) else {}),
                                    "kind": "question_answer",
                                    "question_id": item.question_id,
                                    "prompt": str(question["prompt"] if question else ""),
                                }
                                break
                    message = await self.history.record_message(
                        transaction,
                        run.session_id,
                        "user",
                        blocks,
                        turn_id=run.turn_id,
                        source_ids=[item.id, delivery.source] if delivery else [item.id],
                    )
                    await run_event(
                        transaction,
                        run,
                        "message.completed",
                        {
                            "message_id": message.id,
                            "content_digest": message.content_digest,
                            "message_url": f"/api/v1/messages/{message.id}",
                        },
                    )
                    if delivery:
                        from zeekagent.modules.storage.api.hyperagent_inputs import record_delivery

                        await record_delivery(transaction, delivery, run, self.history, item.id)
                    applied.append(updated_item)
                if item.question_id is not None:
                    await transaction.connection.execute(
                        update(tables.run_questions)
                        .where(tables.run_questions.c.id == item.question_id)
                        .values(
                            status="answered" if valid else "superseded",
                            version=tables.run_questions.c.version + 1,
                            updated_at=now.isoformat(),
                        )
                    )
                await run_event(
                    transaction,
                    run.model_copy(update={"generation": next_generation}),
                    "input.applied",
                    {
                        "input_id": item.id,
                        "status": updated_item.status,
                        "applied_generation": updated_item.applied_generation,
                    },
                    activity_subject=deliveries[item.id].command if item.id in deliveries else None,
                )
            if next_generation != generation:
                await supersede_approvals(transaction, run_id=run_id)
                run = run.model_copy(update={"pending_approval_ids": []})
                await transaction.connection.execute(
                    update(tables.run_questions)
                    .where(
                        tables.run_questions.c.run_id == run_id,
                        tables.run_questions.c.status == "pending",
                        tables.run_questions.c.generation == generation,
                    )
                    .values(
                        status="superseded",
                        version=tables.run_questions.c.version + 1,
                        updated_at=now.isoformat(),
                    )
                )
            updated = await save_run(
                transaction,
                run.model_copy(
                    update={
                        "generation": next_generation,
                        "pending_input_ids": [],
                    }
                ),
            )
            return Boundary(updated, tuple(applied))


async def publish_mcp_questions(
    inputs: RunInputService,
    run: Run,
    interrupts: "Iterable[Interrupt]",
    *,
    recovery: bool = False,
    within: Transaction | None = None,
) -> None:
    for item in interrupts:
        if not isinstance(item.value, dict) or item.value.get("type") != "mcp_elicitation":
            continue
        await inputs.request_question(
            run.id,
            run.generation,
            "The MCP server requests input. Reply with JSON matching "
            "x-zeek-mcp-resume-schema; use decline or cancel to refuse.\n"
            + canonical_json(item.value),
            mcp_elicitation.input_schema(item.value),
            "mcp_elicitation",
            request_key=mcp_elicitation.question_key(item.id),
            recovery=recovery,
            within=within,
        )


async def publish_workflow_questions(
    inputs: RunInputService,
    run: Run,
    interrupts: "Iterable[Interrupt]",
    *,
    recovery: bool = False,
    within: Transaction | None = None,
) -> None:
    for item in interrupts:
        if (
            not isinstance(item.value, dict)
            or item.value.get("type") not in workflow_questions.KINDS
        ):
            continue
        await inputs.request_question(
            run.id,
            run.generation,
            str(item.value.get("prompt", "The workflow requires a decision."))
            + "\n"
            + canonical_json(item.value),
            workflow_questions.input_schema(item.value),
            "workflow",
            request_key="workflow:" + item.id,
            recovery=recovery,
            within=within,
        )
