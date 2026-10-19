"""Prepare native Command updates for a historical root checkpoint branch."""

from typing import TYPE_CHECKING, Any

from langchain_core.messages import HumanMessage, messages_from_dict
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.checkpoints import CheckpointService, checkpoint_config
from zeekagent.application.jobs import JobService
from zeekagent.application.replay_files import capture_replay_files
from zeekagent.application.working_copies import WorkingCopyService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.replays import ResumePreview
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.persistence.replay_tables import replay_previews
from zeekagent.persistence.transactions import Database
from zeekagent.runtime.context import ContextAssembler, PreparedContext
from zeekagent.runtime.model_observer import ModelObserver

if TYPE_CHECKING:
    from zeekagent.runtime.driver import RunDriver


async def read_preview(database: Database, identifier: str) -> tuple[ResumePreview, dict[str, Any]]:
    async with database.engine.connect() as connection:
        row = (
            (
                await connection.execute(
                    select(replay_previews).where(replay_previews.c.id == identifier)
                )
            )
            .mappings()
            .one_or_none()
        )
    if row is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The frozen replay input is unavailable.", 409
        )
    return ResumePreview.model_validate(row["snapshot_json"]), row["payload_json"]


async def replay_context(
    assembler: ContextAssembler, identifier: str, prepared: PreparedContext
) -> PreparedContext:
    preview, payload = await read_preview(assembler.database, identifier)
    base = messages_from_dict(payload["messages"])
    if base and prepared.messages and isinstance(prepared.messages[0], HumanMessage):
        prepared.messages[0] = HumanMessage(
            id=prepared.messages[0].id,
            content="Resume the task from the selected historical checkpoint. "
            "Files in the current execution directory are retained. Review existing results before "
            "repeating effects; follow the current user goal and any new guidance.",
        )
    from zeekagent.domain.serialization import canonical_json

    size = sum(
        len(canonical_json(message.model_dump(mode="json")).encode())
        for message in [*base, *prepared.messages]
    )
    assembler._check_size(size)
    prepared.projected_bytes = size
    prepared.messages = [*base, *prepared.messages]
    prepared.diagnostics.append(
        Diagnostic(
            code="historical_replay_input",
            severity="info",
            message="Historical native input comes from the frozen checkpoint; "
            "subsequent original-session messages are excluded.",
            details={
                "preview_id": preview.id,
                "checkpoint_id": preview.checkpoint_ref.checkpoint_id,
            },
        )
    )
    return prepared


async def configure_replay_observer(
    database: Database, configuration: RunConfiguration, observer: ModelObserver
) -> None:
    if configuration.replay_preview_id is None:
        return
    preview, payload = await read_preview(database, configuration.replay_preview_id)
    observer.checkpoint_sources = [preview.checkpoint_ref]
    observer.checkpoint_message_ids = {
        message.id for message in messages_from_dict(payload["messages"]) if message.id is not None
    }


async def replay_start(
    driver: "RunDriver",
    run: Run,
    configuration: RunConfiguration,
    observer: ModelObserver,
    assembler: ContextAssembler,
    graph: CompiledStateGraph[Any, Any, Any, Any],
) -> tuple[Any, Any]:
    assert configuration.replay_preview_id is not None and configuration.model_binding is not None
    preview, payload = await read_preview(driver.runs.database, configuration.replay_preview_id)
    source = await driver.runs.get(preview.source_run_id)
    assert driver.connections.saver is not None
    saved = await CheckpointService(driver.runs.database, driver.connections.saver).owned(
        source, preview.checkpoint_ref
    )
    copies = WorkingCopyService(
        driver.runs.database,
        driver.settings,
        JobService(driver.runs.database),
        ArtifactService(driver.runs.database, driver.settings),
    )
    files = await capture_replay_files(
        copies, preview.working_copy_id, payload["baseline"], preview.id, publish=False
    )
    if files["digest"] != payload["files"]["digest"]:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Replay files changed before dispatch; create a new preview.",
            409,
        )
    prepared = await assembler.for_run(run.id, configuration.model_binding.profile)
    observer.source_ids = prepared.source_ids
    observer.message_sources = prepared.message_sources
    observer.source_aliases = prepared.source_aliases
    observer.context_diagnostics = prepared.diagnostics
    updates = {
        "run_id": run.id,
        "invocation_id": observer.invocation_id,
        "generation": run.generation,
        "config_digest": run.config_digest,
        "messages": prepared.messages,
        "source_ids": prepared.source_ids,
    }
    if saved.checkpoint["channel_values"].get("zeek_workflow_stage") in {"delivery", "complete"}:
        # A replay is a new run. Its saved implementation is retained, but another
        # run's delivery authority cannot finalize it or waive current verification.
        updates.update(
            zeek_delivery=None,
            zeek_workflow_stage="verification",
            zeek_replay_delivery=True,
            verification_performed=False,
            verification_status="pending",
        )
        config = await graph.aupdate_state(
            checkpoint_config(preview.checkpoint_ref), updates, as_node="executed"
        )
        return None, config
    return Command(update=updates), checkpoint_config(preview.checkpoint_ref)
