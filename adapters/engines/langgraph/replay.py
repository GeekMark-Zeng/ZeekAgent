"""Prepare native Command updates for a historical root checkpoint branch."""

from typing import TYPE_CHECKING, Any

from langchain_core.messages import messages_from_dict
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from zeekagent.adapters.engines.langgraph.agent.internal.application.checkpoints import (
    CheckpointService,
    checkpoint_config,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.replay_files import (
    capture_replay_files,
)
from zeekagent.adapters.engines.langgraph.context.api.context import ContextAssembler
from zeekagent.adapters.engines.langgraph.context.api.replay_context import (
    replay_context as replay_context,
)
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import WorkingCopyService
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.jobs import JobService
from zeekagent.adapters.storage.api.replay_inputs import read_preview as read_preview
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run, RunConfiguration

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.driver import RunDriver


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
        "verification_cursor": None,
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
