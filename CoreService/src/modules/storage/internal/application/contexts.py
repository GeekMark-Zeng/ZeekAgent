"""Read actual input provenance without triggering retrieval or constructing hypothetical input."""

from contextlib import nullcontext

from sqlalchemy import insert, select, update

from zeekagent.domain.contexts import Context, ContextHistoryPage, ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError, SteeringBoundary
from zeekagent.domain.model_budgets import OutputBudgetPolicy
from zeekagent.domain.model_capacity import input_capacity
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.runs import CheckpointRef, RunConfiguration, Usage
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.task_execution import TaskExecutionBinding
from zeekagent.modules.storage.internal.application.model_registration import (
    ModelOwner,
    ModelRegistration,
)
from zeekagent.modules.storage.internal.persistence.agent_task_tables import (
    agent_tasks,
    executing_run_id,
)
from zeekagent.modules.storage.internal.persistence.context_revisions import next_context_revision
from zeekagent.modules.storage.internal.persistence.context_tables import contexts
from zeekagent.modules.storage.internal.persistence.conversation_tables import sessions
from zeekagent.modules.storage.internal.persistence.execution_repository import (
    execution_event,
    get_attempt,
    get_invocation,
)
from zeekagent.modules.storage.internal.persistence.resource_scope import require_session
from zeekagent.modules.storage.internal.persistence.run_repository import run_record, run_row
from zeekagent.modules.storage.internal.persistence.run_tables import config_snapshots
from zeekagent.modules.storage.internal.persistence.transactions import Database, Transaction


class ContextService:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def history(
        self, session_id: str, *, after_version: int = 0, limit: int = 100
    ) -> ContextHistoryPage:
        async with self.database.engine.connect() as connection:
            await require_session(connection, session_id)
            values = list(
                await connection.scalars(
                    select(contexts.c.snapshot_json)
                    .where(
                        contexts.c.session_id == session_id,
                        contexts.c.version > after_version,
                    )
                    .order_by(contexts.c.version)
                    .limit(limit + 1)
                )
            )
        items = [Context.model_validate(value) for value in values[:limit]]
        return ContextHistoryPage(
            items=items,
            next_version=items[-1].version if items else after_version,
            has_more=len(values) > limit,
        )

    async def capture(
        self,
        attempt_id: str | ModelRegistration,
        *,
        model_ref: str | None,
        message_sources: list[ContextSource],
        memory_sources: list[ContextSource],
        input_digest: str,
        estimated_tokens: int,
        diagnostics: list[Diagnostic],
        model_profile: ModelProfile | None = None,
        output_budget_tokens: int | None = None,
        checkpoint_sources: list[CheckpointRef] | None = None,
        skill_names: list[str] | None = None,
        skill_sources: list[ContextSource] | None = None,
        instruction_sources: list[ContextSource] | None = None,
        transaction: Transaction | None = None,
    ) -> Context:
        async def store(
            transaction: Transaction, attempt_id: str, owner: ModelOwner | None
        ) -> Context:
            existing = await transaction.connection.scalar(
                select(contexts.c.snapshot_json).where(contexts.c.attempt_id == attempt_id)
            )
            if existing is not None:
                current = Context.model_validate(existing)
                if current.input_digest != input_digest:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The observed model input changed for this attempt.",
                        409,
                    )
                return current
            attempt = await get_attempt(transaction.connection, attempt_id)
            if attempt.invocation_id is None or attempt.kind != "model":
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Context must belong to a model attempt.", 422
                )
            invocation = await get_invocation(transaction.connection, attempt.invocation_id)
            row = await run_row(transaction.connection, invocation.run_id)
            run = run_record(row)
            if owner is None:
                configuration = RunConfiguration.model_validate(
                    await transaction.connection.scalar(
                        select(config_snapshots.c.snapshot_json).where(
                            config_snapshots.c.id == row["config_snapshot_id"]
                        )
                    )
                )
            else:
                owner.check(invocation, row["config_snapshot_id"])
                configuration = owner.configuration
                if (
                    run.execution_limit
                    and run.status == "running"
                    and invocation.kind == "main_agent"
                ):
                    # A review may have committed while this request waited for the writer.
                    # Do not send a model turn under obsolete ownership.
                    from ..persistence.hyperagent.input_delivery import pending_input_scope

                    if await pending_input_scope(transaction.connection, run.id):
                        raise SteeringBoundary()
            bindings = [configuration.model_binding, *configuration.fallback_bindings]
            bindings.extend([configuration.intent_binding, *configuration.intent_fallback_bindings])
            selected_agent = configuration.agent_binding if invocation.parent_id is None else None
            if invocation.parent_id is not None:
                task_value = await transaction.connection.scalar(
                    select(agent_tasks.c.snapshot_json).where(
                        agent_tasks.c.snapshot_json["invocation_id"].as_string() == invocation.id,
                        executing_run_id == run.id,
                    )
                )
                if task_value is not None and task_value.get("execution_binding") is not None:
                    task_binding = TaskExecutionBinding.model_validate(
                        task_value["execution_binding"]
                    )
                    bindings.extend([task_binding.model, *task_binding.fallbacks])
                    selected_agent = task_binding.template
            bindings.extend(
                [configuration.summary_binding, *configuration.summary_fallback_bindings]
            )
            profile = model_profile or next(
                (
                    item.profile
                    for item in bindings
                    if item is not None and item.model_ref == model_ref
                ),
                None,
            )
            now = utc_now()
            output_budget = (
                output_budget_tokens or OutputBudgetPolicy().tokens(profile)
                if profile is not None
                else None
            )
            context = Context(
                id=new_id("context"),
                version=await next_context_revision(transaction, run.session_id),
                created_at=now,
                updated_at=now,
                session_id=run.session_id,
                invocation_id=invocation.id,
                attempt_id=attempt_id,
                context_epoch=configuration.context_epoch,
                model_ref=model_ref,
                message_ids=[item.id for item in message_sources],
                memory_ids=[item.id for item in memory_sources],
                skill_names=skill_names or [],
                skill_sources=skill_sources or [],
                instruction_sources=instruction_sources or [],
                message_sources=message_sources,
                memory_sources=memory_sources,
                checkpoint_sources=checkpoint_sources or [],
                agent_sources=[
                    ContextSource.model_validate(item.model_dump())
                    for item in selected_agent.sources
                ]
                if selected_agent is not None
                else [],
                input_digest=input_digest,
                estimated_input_tokens=estimated_tokens,
                max_input_tokens=input_capacity(
                    profile.context_window_tokens, output_budget, profile.context_window_kind
                )
                if profile is not None and output_budget is not None
                else None,
                context_window_tokens=profile.context_window_tokens
                if profile is not None
                else None,
                max_output_tokens=output_budget,
                reasoning_effort=profile.reasoning_effort if profile is not None else None,
                diagnostics=diagnostics,
            )
            await transaction.connection.execute(
                insert(contexts).values(
                    id=context.id,
                    version=context.version,
                    session_id=run.session_id,
                    invocation_id=invocation.id,
                    attempt_id=attempt_id,
                    context_epoch=configuration.context_epoch,
                    snapshot_json=context.model_dump(mode="json"),
                )
            )
            await execution_event(
                transaction,
                run,
                invocation,
                "context.changed",
                {
                    "context_id": context.id,
                    "version": context.version,
                    "source_message_ids": [source.id for source in message_sources],
                    "memory_ids": [source.id for source in memory_sources],
                    "reason": "model_input_observed",
                },
                attempt_id,
            )
            return context

        if isinstance(attempt_id, ModelRegistration):
            if transaction is not None:
                raise ValueError("A new model registration owns its transaction.")
            return await attempt_id.publish(self.database, model_ref, store)
        scope = self.database.transaction() if transaction is None else nullcontext(transaction)
        async with scope as active:
            return await store(active, attempt_id, None)

    async def usage(
        self,
        attempt_id: str,
        usage: Usage,
        *,
        diagnostics: list[Diagnostic] | None = None,
        transaction: Transaction | None = None,
    ) -> None:
        scope = self.database.transaction() if transaction is None else nullcontext(transaction)
        async with scope as transaction:
            value = await transaction.connection.scalar(
                select(contexts.c.snapshot_json).where(contexts.c.attempt_id == attempt_id)
            )
            if value is None:
                return
            context = Context.model_validate(value)
            replacements = {item.code: item for item in diagnostics or []}
            merged = [item for item in context.diagnostics if item.code not in replacements]
            merged.extend(replacements.values())
            if context.usage == usage and context.diagnostics == merged:
                return
            updated = context.model_copy(
                update={
                    "usage": usage,
                    "diagnostics": merged,
                    "version": await next_context_revision(transaction, context.session_id),
                    "updated_at": utc_now(),
                }
            )
            await transaction.connection.execute(
                update(contexts)
                .where(contexts.c.id == context.id, contexts.c.version == context.version)
                .values(version=updated.version, snapshot_json=updated.model_dump(mode="json"))
            )
            assert updated.invocation_id is not None
            invocation = await get_invocation(transaction.connection, updated.invocation_id)
            run = run_record(await run_row(transaction.connection, invocation.run_id))
            await execution_event(
                transaction,
                run,
                invocation,
                "context.changed",
                {
                    "context_id": updated.id,
                    "version": updated.version,
                    "tokens_after": usage.input_tokens,
                    "reason": "usage_observed",
                },
                attempt_id,
            )

    async def get(
        self, *, session_id: str | None = None, invocation_id: str | None = None
    ) -> Context:
        if (session_id is None) == (invocation_id is None):
            raise ValueError("Select exactly one context owner.")
        async with self.database.engine.connect() as connection:
            query = select(contexts.c.snapshot_json).order_by(contexts.c.ordinal.desc()).limit(1)
            if invocation_id is not None:
                await get_invocation(connection, invocation_id)
                query = query.where(contexts.c.invocation_id == invocation_id)
            else:
                epoch = await connection.scalar(
                    select(sessions.c.context_epoch).where(sessions.c.id == session_id)
                )
                if epoch is None:
                    raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
                query = query.where(
                    contexts.c.session_id == session_id, contexts.c.context_epoch == epoch
                )
            value = await connection.scalar(query)
        if value is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND,
                "No model input context has been captured for this owner.",
                404,
            )
        return Context.model_validate(value)
