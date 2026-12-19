"""Branch a workflow through native checkpoint identity updates and existing file guards."""

from typing import TYPE_CHECKING, Any

from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    copy_checkpoint,
    create_checkpoint,
)

from zeekagent.adapters.engines.langgraph.agent.internal.application.checkpoints import (
    CheckpointService,
    checkpoint_config,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.replay_files import (
    capture_replay_files,
)
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import WorkingCopyService
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.jobs import JobService
from zeekagent.adapters.storage.api.replay_inputs import read_preview
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run, RunConfiguration

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.driver import RunDriver


async def start_workflow_replay(
    driver: "RunDriver", run: Run, configuration: RunConfiguration, observer: ModelObserver
) -> tuple[Any, Any]:
    assert configuration.replay_preview_id is not None and driver.connections.saver is not None
    preview, payload = await read_preview(driver.runs.database, configuration.replay_preview_id)
    source = await driver.runs.get(preview.source_run_id)
    saved = await CheckpointService(driver.runs.database, driver.connections.saver).owned(
        source, preview.checkpoint_ref
    )
    copies = WorkingCopyService(
        driver.runs.database,
        driver.settings,
        JobService(driver.runs.database),
        ArtifactService(driver.runs.database, driver.settings),
    )
    current = await capture_replay_files(
        copies, preview.working_copy_id, payload["baseline"], preview.id, publish=False
    )
    if current["digest"] != payload["files"]["digest"]:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Replay files changed before workflow dispatch; create a new preview.",
            409,
        )
    observer.checkpoint_sources = [preview.checkpoint_ref]
    checkpoint = copy_checkpoint(saved.checkpoint)
    ownership = {
        "run_id": run.id,
        "invocation_id": observer.invocation_id,
        "generation": run.generation,
        "config_digest": run.config_digest,
    }
    checkpoint["channel_values"].update(ownership)
    saver: BaseCheckpointSaver[Any] = driver.connections.saver
    next_version = saver.get_next_version(
        max(checkpoint["channel_versions"].values(), default=None), None
    )
    changed: ChannelVersions = dict.fromkeys(ownership, next_version)
    checkpoint["channel_versions"].update(changed)
    step = saved.metadata["step"] + 1
    # Preserve the saved scheduling frontier, but never copy cached task writes or answers.
    branch = await saver.aput(
        checkpoint_config(preview.checkpoint_ref),
        create_checkpoint(checkpoint, None, step),
        {"source": "fork", "step": step, "parents": saved.metadata.get("parents", {})},
        changed,
    )
    return None, {**branch, "recursion_limit": driver.settings.max_document_items}
