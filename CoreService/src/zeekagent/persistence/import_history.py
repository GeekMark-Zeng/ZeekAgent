"""Reconstruct portable history under fresh identities without executable checkpoints."""

from collections.abc import Awaitable, Callable

from sqlalchemy import insert, select, text, update

from zeekagent.application.resources import configuration_event
from zeekagent.domain.execution import Invocation
from zeekagent.domain.resources import Message, Session
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import content_digest, sha256_hex, utc_now
from zeekagent.domain.workspace_transfer import WorkspaceBundle
from zeekagent.persistence import conversation_tables as history
from zeekagent.persistence.execution_tables import attempts, invocations
from zeekagent.persistence.run_tables import config_snapshots, graph_threads, runs
from zeekagent.persistence.search import search_tokens
from zeekagent.persistence.transactions import Transaction


def imported_id(job_id: str, kind: str, original: str) -> str:
    return kind + "_" + sha256_hex({"import_job": job_id, "source_id": original})[:32]


async def publish_history(
    transaction: Transaction,
    bundle: WorkspaceBundle,
    workspace_id: str,
    job_id: str,
    archive_id: str,
    prepare_copy: Callable[[Transaction, Session], Awaitable[str | None]],
) -> int:
    session_ids = {
        item.session.id: imported_id(job_id, "session", item.session.id) for item in bundle.sessions
    }
    source_runs = {run.id: run for item in bundle.sessions for run in item.runs}
    source_turns = {turn.id: turn for item in bundle.sessions for turn in item.turns}
    calls = {call.id: call for item in bundle.sessions for call in item.invocations}
    captured_attempts = {
        attempt.id: attempt for item in bundle.sessions for attempt in item.attempts
    }
    now = utc_now()

    def reference(kind: str, value: str | None) -> str | None:
        return imported_id(job_id, kind, value) if value is not None else None

    def artifact(value: str) -> str:
        return imported_id(job_id, "artifact", value)

    for item in bundle.sessions:
        original = item.session
        identifier = session_ids[original.id]
        await transaction.connection.execute(
            insert(history.sessions).values(
                id=identifier,
                version=1,
                created_at=original.created_at.isoformat(),
                updated_at=now.isoformat(),
                workspace_id=workspace_id,
                title=original.title,
                default_agent=original.mode if original.mode in {"build", "plan"} else "build",
                model_ref=None,
                permission_level="workspace_readonly",
                execution_mode=original.execution_mode,
                context_epoch=original.context_epoch,
                parent_session_id=None,
                archived_at=now.isoformat() if original.archived else None,
            )
        )
    for item in bundle.sessions:
        original = item.session
        if original.parent_session_id in session_ids:
            await transaction.connection.execute(
                update(history.sessions)
                .where(history.sessions.c.id == session_ids[original.id])
                .values(parent_session_id=session_ids[original.parent_session_id])
            )
        session = Session(
            id=session_ids[original.id],
            created_at=original.created_at,
            updated_at=now,
            workspace_id=workspace_id,
            title=original.title,
            mode=original.mode if original.mode in {"build", "plan"} else "build",
            execution_mode=original.execution_mode,
            permission_level="workspace_readonly",
            context_epoch=original.context_epoch,
            archived=original.archived,
        )
        session.working_copy_id = await prepare_copy(transaction, session)
        await configuration_event(transaction, "session", session)
    for source_turn in source_turns.values():
        value = source_turn.input.model_copy(deep=True)
        value.attachments = [artifact(identifier) for identifier in value.attachments]
        value.mentioned_agents = []
        for input_block in value.content_blocks:
            if input_block.type == "image":
                input_block.artifact_id = artifact(input_block.artifact_id)
        await transaction.connection.execute(
            insert(history.turns).values(
                id=reference("turn", source_turn.id),
                version=1,
                created_at=source_turn.created_at.isoformat(),
                updated_at=now.isoformat(),
                session_id=session_ids[source_turn.session_id],
                ordinal=source_turn.ordinal,
                status=source_turn.status
                if source_turn.status in {"completed", "failed", "cancelled"}
                else "cancelled",
                input_json=value.model_dump(mode="json"),
                effective_run_id=reference("run", source_turn.effective_run_id)
                if source_turn.effective_run_id in source_runs
                else None,
            )
        )
    for source_run in source_runs.values():
        session_id = session_ids[source_run.session_id]
        identifier = imported_id(job_id, "run", source_run.id)
        configuration = RunConfiguration(
            mode="build",
            model_ref=None,
            execution_mode="isolated",
            workspace_id=workspace_id,
            context_epoch=0,
            limits={},
            source_digests={"import_archive": archive_id},
        )
        config_value = configuration.model_dump(mode="json")
        digest = content_digest(config_value)
        snapshot_id, thread_id = (
            imported_id(job_id, "config", source_run.id),
            imported_id(job_id, "thread", source_run.id),
        )
        await transaction.connection.execute(
            insert(config_snapshots).values(
                id=snapshot_id,
                digest=digest,
                snapshot_json=config_value,
                created_at=now.isoformat(),
            )
        )
        await transaction.connection.execute(
            insert(graph_threads).values(
                thread_id=thread_id,
                session_id=session_id,
                graph_version="zeek-imported-history-v1",
                config_digest=digest,
                status="archived",
            )
        )
        restored = source_run.model_copy(
            update={
                "id": identifier,
                "version": 1,
                "session_id": session_id,
                "turn_id": reference("turn", source_run.turn_id),
                "updated_at": now,
                "status": source_run.status
                if source_run.status in {"succeeded", "failed", "cancelled"}
                else "cancelled",
                "thread_id": thread_id,
                "config_digest": digest,
                "graph_version": "zeek-imported-history-v1",
                "checkpoint_ref": None,
                "checkpoint_sync": "unverified",
                "pending_input_ids": [],
                "pending_approval_ids": [],
                "workflow_version_id": None,
                "origin_run_id": None,
                "retry_of_run_id": reference("run", source_run.retry_of_run_id)
                if source_run.retry_of_run_id in source_runs
                else None,
            }
        )
        await transaction.connection.execute(
            insert(runs).values(
                id=identifier,
                version=1,
                created_at=source_run.created_at.isoformat(),
                updated_at=now.isoformat(),
                session_id=session_id,
                turn_id=restored.turn_id,
                thread_id=thread_id,
                config_snapshot_id=snapshot_id,
                generation=restored.generation,
                status=restored.status,
                snapshot_json=restored.model_dump(mode="json"),
            )
        )
    pending = list(calls.values())
    ordinals: dict[str, int] = {}
    published: set[str] = set()
    while pending:
        ready = [call for call in pending if call.parent_id is None or call.parent_id in published]
        if not ready:
            raise ValueError("The imported invocation parent graph is cyclic or incomplete.")
        for source_call in ready:
            run_id = imported_id(job_id, "run", source_call.run_id)
            ordinals[run_id] = ordinals.get(run_id, 0) + 1
            restored_call = Invocation.model_validate(
                source_call.model_copy(
                    update={
                        "id": reference("invocation", source_call.id),
                        "version": 1,
                        "run_id": run_id,
                        "parent_id": reference("invocation", source_call.parent_id),
                        "updated_at": now,
                        "status": source_call.status
                        if source_call.status in {"succeeded", "failed", "cancelled"}
                        else "cancelled",
                        "artifact_ids": [artifact(value) for value in source_call.artifact_ids],
                        "debug_capabilities": ["events"],
                    }
                ).model_dump(mode="json")
            )
            await transaction.connection.execute(
                insert(invocations).values(
                    id=restored_call.id,
                    version=1,
                    created_at=source_call.created_at.isoformat(),
                    updated_at=now.isoformat(),
                    run_id=run_id,
                    parent_id=restored_call.parent_id,
                    ordinal=ordinals[run_id],
                    execution_key="import:" + restored_call.id,
                    generation=source_call.generation,
                    status=restored_call.status,
                    snapshot_json=restored_call.model_dump(mode="json"),
                )
            )
            published.add(source_call.id)
            pending.remove(source_call)
    attempt_ordinals: dict[str, int] = {}
    for source_attempt in sorted(
        captured_attempts.values(), key=lambda item: (item.created_at, item.id)
    ):
        run_id = imported_id(job_id, "run", source_attempt.run_id)
        attempt_ordinals[run_id] = attempt_ordinals.get(run_id, 0) + 1
        restored_attempt = source_attempt.model_copy(
            update={
                "id": reference("attempt", source_attempt.id),
                "version": 1,
                "run_id": run_id,
                "invocation_id": reference("invocation", source_attempt.invocation_id),
                "parent_attempt_id": None,
                "updated_at": now,
                "status": "cancelled"
                if source_attempt.status == "running"
                else source_attempt.status,
            }
        )
        await transaction.connection.execute(
            insert(attempts).values(
                id=restored_attempt.id,
                version=1,
                created_at=source_attempt.created_at.isoformat(),
                updated_at=now.isoformat(),
                run_id=run_id,
                invocation_id=restored_attempt.invocation_id,
                parent_attempt_id=None,
                ordinal=attempt_ordinals[run_id],
                execution_key="import:" + restored_attempt.id,
                kind=source_attempt.kind,
                attempt_number=source_attempt.attempt_number,
                status=restored_attempt.status,
                snapshot_json=restored_attempt.model_dump(mode="json"),
            )
        )
    snapshots: dict[tuple[str, int], Message] = {}
    for source_attempt in captured_attempts.values():
        if source_attempt.parent_attempt_id is not None:
            identifier = imported_id(job_id, "attempt", source_attempt.id)
            parent_id = imported_id(job_id, "attempt", source_attempt.parent_attempt_id)
            raw_attempt = await transaction.connection.scalar(
                select(attempts.c.snapshot_json).where(attempts.c.id == identifier)
            )
            assert isinstance(raw_attempt, dict)
            raw_attempt["parent_attempt_id"] = parent_id
            await transaction.connection.execute(
                update(attempts)
                .where(attempts.c.id == identifier)
                .values(parent_attempt_id=parent_id, snapshot_json=raw_attempt)
            )
    for item in bundle.sessions:
        for source_message in item.messages:
            blocks = [block.model_copy(deep=True) for block in source_message.content_blocks]
            for block in blocks:
                block.block_id = imported_id(job_id, "block", block.block_id)
                if block.artifact_id:
                    block.artifact_id = artifact(block.artifact_id)
            restored_message = source_message.model_copy(
                update={
                    "id": reference("msg", source_message.id),
                    "session_id": session_ids.get(
                        source_message.session_id, session_ids[item.session.id]
                    ),
                    "turn_id": reference("turn", source_message.turn_id),
                    "invocation_id": reference("invocation", source_message.invocation_id),
                    "attempt_id": reference("attempt", source_message.attempt_id),
                    "content_blocks": blocks,
                    "content_digest": content_digest(
                        [block.model_dump(mode="json") for block in blocks]
                    ),
                    "source_ids": [archive_id],
                    "status": "failed"
                    if source_message.status == "streaming"
                    else source_message.status,
                }
            )
            snapshots[(source_message.id, source_message.version)] = restored_message
    grouped: dict[str, list[Message]] = {}
    for (source_id, _), restored_message in snapshots.items():
        grouped.setdefault(source_id, []).append(restored_message)
    for source_id in sorted(grouped):
        versions = grouped[source_id]
        latest = max(versions, key=lambda value: value.version)
        await transaction.connection.execute(
            insert(history.messages).values(
                id=latest.id,
                version=latest.version,
                created_at=latest.created_at.isoformat(),
                updated_at=latest.updated_at.isoformat(),
                owner_session_id=latest.session_id,
                turn_id=latest.turn_id,
                invocation_id=latest.invocation_id,
                attempt_id=latest.attempt_id,
                role=latest.role,
                agent_name=latest.agent_name,
                content_json=[block.model_dump(mode="json") for block in latest.content_blocks],
                content_digest=latest.content_digest,
                status=latest.status,
                source_ids=latest.source_ids,
            )
        )
        for message in versions:
            await transaction.connection.execute(
                insert(history.message_versions).values(
                    message_id=message.id,
                    version=message.version,
                    snapshot_json=message.model_dump(mode="json"),
                )
            )
            display = "\n".join(block.text for block in message.content_blocks if block.text)
            await transaction.connection.execute(
                text(
                    "INSERT INTO zeek_message_search (message_id, version, tokens, display_text) "
                    "VALUES (:id, :version, :tokens, :display)"
                ),
                {
                    "id": message.id,
                    "version": message.version,
                    "tokens": " ".join(search_tokens(display)),
                    "display": display,
                },
            )
    for item in bundle.sessions:
        links = {link.message_id: link for link in item.links}
        for ordinal, source_message in enumerate(item.messages, 1):
            link = links.get(source_message.id)
            await transaction.connection.execute(
                insert(history.session_messages).values(
                    session_id=session_ids[item.session.id],
                    ordinal=ordinal,
                    message_id=reference("msg", source_message.id),
                    frozen_version=source_message.version,
                    context_epoch=link.context_epoch if link else 0,
                    pinned=link.pinned if link else False,
                )
            )
    return len(bundle.sessions)
