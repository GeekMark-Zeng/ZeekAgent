"""A continued candidate cannot silently replace changes from temporary primary execution."""

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import architecture
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_publication import (
    freeze_delivery,
    publish_task_changes,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_workspace import (
    prepare_task_workspace,
)
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.domain.errors import ServiceError


async def test_rebased_candidate_requires_its_original_owner_to_resolve_changed_inputs(pipeline):
    await pipeline.pipeline.configure(architecture(), None)
    tools, identifier = await pipeline.owner("a")
    await pipeline.write(tools, "a.py", b"a = 1\n")
    official = pipeline.parent.files.root / "a.py"
    official.write_bytes(b"a = 9\n")
    refreshed = await PipelineSnapshots(pipeline.parent).capture(include_paths=("a.py",))
    task = await pipeline.repository.get(identifier)
    task = await pipeline.repository.change(
        task.id, task.revision, baseline_snapshot_id=refreshed["snapshot_id"]
    )
    delivery = await freeze_delivery(pipeline.parent, task)
    with pytest.raises(ServiceError) as caught:
        await publish_task_changes(pipeline.parent, task, delivery, ["a.py"])
    assert caught.value.code == "merge_conflict"
    assert official.read_bytes() == b"a = 9\n"
    assert tools.read_view.files.bytes("a.py", CaptureControl(30)) == b"a = 1\n"

    baseline = await PipelineSnapshots(pipeline.parent).manifest(refreshed)
    restored = await prepare_task_workspace(tools, baseline)
    pipeline.views.append(restored)
    delta = restored.git_read("git_diff", {"path": "a.py"}, CaptureControl(30))
    assert "-a = 9\n+a = 1\n" in delta["diff"]
    tools.read_view = restored
    tools.configuration.baseline_snapshot_id = refreshed["snapshot_id"]
    await pipeline.write(tools, "a.py", b"a = 10\n")
    delivery = await freeze_delivery(pipeline.parent, task)
    await publish_task_changes(pipeline.parent, task, delivery, ["a.py"])
    assert official.read_bytes() == b"a = 10\n"


async def test_unchanged_owned_file_keeps_the_refreshed_primary_input(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, identifier = await pipeline.owner("shared")
    await pipeline.write(tools, "a.py", b"a = 1\n")
    official = pipeline.parent.files.root / "b.py"
    official.write_bytes(b"b = 9\n")
    refreshed = await PipelineSnapshots(pipeline.parent).capture(include_paths=("a.py", "b.py"))
    task = await pipeline.repository.get(identifier)
    task = await pipeline.repository.change(
        task.id, task.revision, baseline_snapshot_id=refreshed["snapshot_id"]
    )
    delivery = await freeze_delivery(pipeline.parent, task)
    manifest = await PipelineSnapshots(pipeline.parent).manifest(delivery)
    latest = await PipelineSnapshots(pipeline.parent).manifest(refreshed)
    assert next(entry.digest for entry in manifest.files if entry.path == "b.py") == next(
        entry.digest for entry in latest.files if entry.path == "b.py"
    )
    await publish_task_changes(pipeline.parent, task, delivery, ["a.py", "b.py"])
    assert official.read_bytes() == b"b = 9\n"
