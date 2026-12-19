"""Candidate materialization and cleanup reject redirected cache directories."""

import os
import subprocess
from types import SimpleNamespace

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import architecture
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_workspace import (
    prepare_task_workspace,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.service.internal.application.task_cache_cleanup import remove_task_caches


def directory_link(alias, target):
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/d", "/c", "mklink", "/J", str(alias), str(target)],
            check=True,
            capture_output=True,
            timeout=10,
        )
    else:
        alias.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("redirect", ["container", "task", "sibling"])
async def test_candidate_link_cannot_redirect_materialization(pipeline, tmp_path, redirect):
    await pipeline.pipeline.configure(architecture(), None)
    tools, task_id = await pipeline.owner("a")
    state = await pipeline.pipeline.load()
    manifest = await PipelineSnapshots(tools).manifest(state.baseline_snapshot)
    base = tools.settings.data_dir / "task-workspaces"
    outside = base / "other-cache" if redirect == "sibling" else tmp_path / "unrelated"
    outside.mkdir(parents=True)
    sentinel = outside / "keep.txt"
    sentinel.write_bytes(b"unrelated contents")
    if redirect == "container":
        directory_link(base, outside)
    else:
        base.mkdir(exist_ok=True)
        directory_link(base / task_id, outside)
    with pytest.raises(ServiceError) as caught:
        await prepare_task_workspace(tools, manifest)
    assert caught.value.code == "permission_denied"
    assert sentinel.read_bytes() == b"unrelated contents"
    assert list(outside.iterdir()) == [sentinel]


async def test_cleanup_link_cannot_delete_an_unrelated_directory(pipeline, tmp_path):
    identifier = "agent_task_" + "a" * 32
    outside = tmp_path / "unrelated"
    retired = outside / identifier
    retired.mkdir(parents=True)
    sentinel = retired / "keep.txt"
    sentinel.write_bytes(b"unrelated contents")
    parent = pipeline.parent
    directory_link(parent.settings.data_dir / "task-workspaces", outside)
    service = SimpleNamespace(settings=parent.settings, database=parent.journal.database)
    with pytest.raises(ServiceError) as caught:
        await remove_task_caches(service, [identifier])
    assert caught.value.code == "permission_denied"
    assert sentinel.read_bytes() == b"unrelated contents"
