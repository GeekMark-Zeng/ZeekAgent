"""Atomically replace one settled execution while retaining its development and evidence."""

from typing import Any

from sqlalchemy import case, insert, select, update

from zeekagent.application.resources import configuration_event, session_record
from zeekagent.application.runs import RunService
from zeekagent.application.usage import aggregate_usage
from zeekagent.domain.mode_handoffs import ModeSwitch
from zeekagent.domain.runs import Run, RunConfiguration, Usage
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.persistence import conversation_tables as history
from zeekagent.persistence import run_tables as tables
from zeekagent.persistence.agent_task_tables import agent_tasks
from zeekagent.persistence.continuation_tables import run_continuations
from zeekagent.persistence.development_repository import handoff_execution
from zeekagent.persistence.execution_tables import invocations
from zeekagent.persistence.mode_handoff_repository import save_switch
from zeekagent.persistence.operation_tables import operations, retention_pins
from zeekagent.persistence.run_repository import run_event, save_run
from zeekagent.persistence.transactions import Transaction


def merge_evidence(previous: Any, current: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    values = previous if isinstance(previous, list) else []
    return list(
        {
            item[key]: item
            for item in [*values, *current]
            if isinstance(item, dict) and item.get(key)
        }.values()
    )


async def commit_handoff(
    service: RunService,
    transaction: Transaction,
    switch: ModeSwitch,
    source: Run,
    configuration: RunConfiguration,
    checkpoint_state: dict[str, Any] | None = None,
) -> ModeSwitch:
    connection = transaction.connection
    identifier = switch.target_run_id or new_id("run")
    assert configuration.development_epoch is not None
    epoch = await handoff_execution(
        connection,
        switch.development_id,
        source.id,
        identifier,
        configuration.development_epoch,
        switch.target_mode,
    )
    now = utc_now()
    tasks = list(
        await connection.scalars(
            select(agent_tasks.c.snapshot_json).where(
                agent_tasks.c.development_id == switch.development_id
            )
        )
    )
    receipts = list(
        await connection.scalars(
            select(operations.c.snapshot_json).where(
                operations.c.run_id == source.id,
                operations.c.status.in_(["succeeded", "failed", "rejected"]),
            )
        )
    )
    forced_keys = {
        f"delegate:forced:{source.id}:{source.generation}:{agent_id}": agent_id
        for agent_id in configuration.forced_agent_ids
    }
    forced_reports = []
    if forced_keys:
        for row in (
            await connection.execute(
                select(invocations.c.execution_key, invocations.c.snapshot_json).where(
                    invocations.c.run_id == source.id,
                    invocations.c.generation == source.generation,
                    invocations.c.status == "succeeded",
                    invocations.c.execution_key.in_(forced_keys),
                )
            )
        ).all():
            recorded = row.snapshot_json
            forced_reports.append(
                {
                    "agent_id": forced_keys[row.execution_key],
                    "invocation_id": recorded["id"],
                    "status": "succeeded",
                    "summary": recorded.get("summary"),
                    "structured_result": recorded.get("structured_result"),
                    "artifact_ids": recorded.get("artifact_ids", []),
                }
            )
    prior_usage = configuration.handoff_context.get("prior_usage")
    usage = (
        Usage.model_validate(prior_usage)
        if prior_usage and not source.phases
        else aggregate_usage([Usage.model_validate(prior_usage), source.usage])
        if prior_usage
        else source.usage
    )
    prior_repairs = configuration.handoff_context.get("used_repairs", 0)
    if not isinstance(prior_repairs, int) or prior_repairs < 0:
        raise ValueError("The retained task repair budget is invalid.")
    latest_verification = next(
        (
            phase
            for phase in reversed(source.phases)
            if phase.phase == "verify" and "reports" in phase.details
        ),
        None,
    )
    active_origin = await connection.scalar(
        select(run_continuations.c.active_origin_ms).where(run_continuations.c.run_id == source.id)
    )
    context: dict[str, Any] = {
        "source_run_id": source.id,
        "development_id": switch.development_id,
        "source_checkpoint": source.checkpoint_ref.model_dump(mode="json")
        if source.checkpoint_ref
        else configuration.handoff_context.get("source_checkpoint"),
        "agent_tasks": tasks,
        "completed_specialist_reports": merge_evidence(
            configuration.handoff_context.get("completed_specialist_reports"),
            [
                result
                for result in [
                    *(checkpoint_state or {}).get("delegated_results", []),
                    *forced_reports,
                ]
                if result.get("status") == "succeeded"
            ],
            "invocation_id",
        ),
        "completed_operations": merge_evidence(
            configuration.handoff_context.get("completed_operations"),
            [
                {
                    key: receipt.get(key)
                    for key in ("id", "logical_key", "status", "action_digest", "result")
                }
                for receipt in receipts
            ],
            "id",
        ),
        "prior_usage": usage.model_dump(mode="json"),
        "used_repairs": prior_repairs
        + max((phase.iteration for phase in source.phases if phase.phase == "fix"), default=0),
        "verification_reports": latest_verification.details["reports"]
        if latest_verification
        else configuration.handoff_context.get("verification_reports", {}),
        "required_checks": latest_verification.details.get("required_checks", [])
        if latest_verification
        else configuration.handoff_context.get("required_checks", []),
        "execution_round": latest_verification.details.get("execution_round", 0)
        if latest_verification
        else configuration.handoff_context.get("execution_round", 0),
        "coordinated_requests": latest_verification.details.get("coordinated_requests", [])
        if latest_verification
        else configuration.handoff_context.get("coordinated_requests", []),
        "intent": next(
            (
                phase.intent.model_dump(mode="json")
                for phase in reversed(source.phases)
                if phase.intent is not None
            ),
            configuration.handoff_context.get("intent"),
        ),
        "plan_finished": (checkpoint_state or {}).get(
            "plan_finished", configuration.handoff_context.get("plan_finished", False)
        ),
        "verification_baseline": (checkpoint_state or {}).get(
            "verification_baseline", configuration.handoff_context.get("verification_baseline")
        ),
    }
    configuration = configuration.model_copy(
        update={
            "development_epoch": epoch,
            "prior_active_ms": max(
                0, configuration.prior_active_ms + source.elapsed_ms - int(active_origin or 0)
            ),
            "handoff_source_run_id": source.id,
            "handoff_context": context,
            "forced_agent_ids": [
                identifier
                for identifier in configuration.forced_agent_ids
                if not any(
                    result.get("agent_id") == identifier and result.get("status") == "succeeded"
                    for result in context["completed_specialist_reports"]
                )
            ],
        }
    )
    target = Run(
        id=identifier,
        created_at=now,
        updated_at=now,
        session_id=source.session_id,
        turn_id=source.turn_id,
        mode=switch.target_mode,
        development_id=switch.development_id,
        handoff_source_run_id=source.id,
        origin_run_id=source.origin_run_id or source.id,
        generation=source.generation + 1,
        status="queued",
        thread_id=new_id("thread"),
        graph_version=source.graph_version,
        config_digest="pending",
        prior_elapsed_ms=source.prior_elapsed_ms + source.elapsed_ms,
    )
    config_id = new_id("config")
    # Insert the target before moving FK-bound pending intents. The enclosing transaction
    # hides all intermediate identities and rolls every change back together on failure.
    await connection.execute(
        insert(tables.config_snapshots).values(
            id=config_id,
            digest="pending",
            snapshot_json=configuration.model_dump(mode="json"),
            created_at=now.isoformat(),
        )
    )
    await connection.execute(
        insert(tables.graph_threads).values(
            thread_id=target.thread_id,
            session_id=target.session_id,
            graph_version=target.graph_version,
            config_digest="pending",
            status="queued",
        )
    )
    await connection.execute(
        insert(tables.runs).values(
            id=target.id,
            version=1,
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
            session_id=target.session_id,
            turn_id=target.turn_id,
            thread_id=target.thread_id,
            config_snapshot_id=config_id,
            generation=target.generation,
            status="queued",
            snapshot_json=target.model_dump(mode="json"),
        )
    )
    from zeekagent.application.mode_handoff_inputs import transfer_pending

    pending = await transfer_pending(transaction, source, target)
    context["pending_intents"] = pending.get("pending_intents", [])
    context["transferred_questions"] = pending.get("transferred_questions", [])
    configuration = configuration.model_copy(update={"handoff_context": context})
    digest = content_digest(configuration.model_dump(mode="json"))
    waiting = (
        "waiting_approval"
        if pending.get("pending_approval_ids")
        else "waiting_input"
        if pending.get("pending_question_ids")
        else "queued"
    )
    target = target.model_copy(
        update={
            "config_digest": digest,
            "status": waiting,
            "pending_input_ids": pending.get("pending_input_ids", []),
            "pending_approval_ids": pending.get("pending_approval_ids", []),
        }
    )
    await connection.execute(
        update(tables.config_snapshots)
        .where(tables.config_snapshots.c.id == config_id)
        .values(digest=digest, snapshot_json=configuration.model_dump(mode="json"))
    )
    await connection.execute(
        update(tables.graph_threads)
        .where(tables.graph_threads.c.thread_id == target.thread_id)
        .values(config_digest=digest)
    )
    await connection.execute(
        update(run_continuations)
        .where(run_continuations.c.run_id == source.id)
        .values(status="consumed")
    )
    superseded = await save_run(
        transaction,
        source.model_copy(
            update={"status": "cancelled", "pending_input_ids": [], "pending_approval_ids": []}
        ),
        slot_session_id=None,
        worker_owner=None,
        clock_epoch=None,
        clock_last_ns=None,
        active_since=None,
    )
    await connection.execute(
        update(tables.runs)
        .where(tables.runs.c.id == target.id)
        .values(
            status=waiting,
            slot_session_id=target.session_id if waiting != "queued" else None,
            snapshot_json=target.model_dump(mode="json"),
        )
    )
    await connection.execute(
        update(history.sessions)
        .where(history.sessions.c.id == source.session_id)
        .values(
            default_agent=switch.target_mode,
            active_run_id=case(
                (
                    history.sessions.c.active_run_id == source.id,
                    target.id if waiting != "queued" else None,
                ),
                else_=history.sessions.c.active_run_id,
            ),
            version=history.sessions.c.version + 1,
            updated_at=now.isoformat(),
        )
    )
    session = (
        (
            await connection.execute(
                select(history.sessions).where(history.sessions.c.id == source.session_id)
            )
        )
        .mappings()
        .one()
    )
    await configuration_event(transaction, "session", session_record(session))
    await connection.execute(
        update(history.turns)
        .where(history.turns.c.id == source.turn_id)
        .values(
            effective_run_id=target.id,
            status="queued",
            version=history.turns.c.version + 1,
            updated_at=now.isoformat(),
        )
    )
    if source.checkpoint_ref is not None:
        await connection.execute(
            insert(retention_pins).values(
                target_kind="checkpoint",
                target_id=content_digest(source.checkpoint_ref.model_dump(mode="json")),
                owner_kind="mode_handoff",
                owner_id=switch.id,
                reason="Resume the same development without replaying effects.",
            )
        )
    await run_event(
        transaction,
        superseded,
        "run.status",
        {
            "status": "cancelled",
            "version": superseded.version,
            "reason": "Execution transferred to " + target.id,
        },
    )
    await run_event(transaction, target, "run.created", {"status": waiting, "version": 1})
    return await save_switch(
        connection,
        switch,
        status="completed",
        target_run_id=target.id,
        reason=None,
        pending_process_ids=[],
        pending_input_ids=target.pending_input_ids,
        pending_approval_ids=target.pending_approval_ids,
    )
