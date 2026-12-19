"""Real isolated candidates for task admission and publication boundary tests."""

import asyncio
from types import SimpleNamespace

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_bindings import prepare_binding
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_publication import (
    freeze_delivery,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_workspace import TaskWorkspace
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.adapters.storage.internal.persistence.file_ownership import (
    activate_files,
    claim_files,
    settle_files,
)
from zeekagent.domain.agent_tasks import AgentTaskContract


async def candidate(pipeline, path, **contract_updates):
    parent = pipeline.parent
    contract = AgentTaskContract(
        title="Update one assigned file",
        purpose="implementation",
        task="Update only the assigned synthetic file.",
        acceptance_criteria=["Preserve other owners' files."],
        writable_paths=[path],
        read_paths=[{"kind": "file", "path": path}],
        **contract_updates,
    )
    baseline = await PipelineSnapshots(parent).capture(include_paths=(path,))
    binding = await prepare_binding(parent, contract)
    task = await pipeline.repository.create(
        "candidate:" + path,
        contract,
        parent.run.id,
        parent.run.generation,
        baseline_snapshot_id=baseline["snapshot_id"],
        execution_binding=binding.model_dump(mode="json"),
    )
    invocation = await parent.journal.begin_invocation(
        parent.run.id,
        parent.run.generation,
        "candidate:" + path,
        kind="subagent",
        parent_id=parent.observer.invocation_id,
        task_id=task.id,
    )
    task = await pipeline.repository.change(
        task.id, task.revision, status="running", execution_epoch=1, invocation_id=invocation.id
    )
    async with pipeline.repository.database.transaction() as transaction:
        await claim_files(
            transaction.connection, task.development_id, task.id, parent.files.root, [path]
        )
        await activate_files(
            transaction.connection,
            task.development_id,
            task.id,
            parent.files.root,
            invocation.id,
            1,
        )
    manifest = await PipelineSnapshots(parent).manifest(baseline)
    view = TaskWorkspace(
        parent.files, parent.mutations.writes.store, manifest, [path], CaptureControl(30)
    )
    pipeline.views.append(view)
    tools = SimpleNamespace(**vars(parent))
    tools.configuration = parent.configuration.model_copy(
        update={
            "parent_agent_binding": parent.configuration.agent_binding,
            "delegation_task_id": task.id,
            "delegation_epoch": 1,
            "baseline_snapshot_id": baseline["snapshot_id"],
        }
    )
    tools.copy = parent.copy
    tools.read_view = view
    tools.read_view_lock = asyncio.Lock()
    tools.observer = SimpleNamespace(invocation_id=invocation.id)
    return tools, task


async def delivered(pipeline, task):
    snapshot = await freeze_delivery(pipeline.parent, task)
    async with pipeline.repository.database.transaction() as transaction:
        await settle_files(
            transaction.connection,
            task.development_id,
            task.id,
            pipeline.parent.files.root,
            task.execution_epoch,
        )
    return await pipeline.repository.change(
        task.id, task.revision, status="succeeded", result={"delivery": snapshot}
    )
