"""Task decisions must be current before their candidate can affect primary files."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.task_security_support import candidate, delivered
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_coordinator import (
    AgentTaskCoordinator,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    AgentTaskTools,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_publication import (
    publish_task_changes,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.domain.errors import ErrorCode, ServiceError


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["accept", "takeover"])
async def test_stale_decision_cannot_publish_candidate(pipeline, action):
    tools, original = await candidate(pipeline, "a.py")
    before = pipeline.parent.files.target("a.py").read_bytes()
    await pipeline.write(tools, "a.py", b"a = 123\n")
    current = await delivered(pipeline, original)
    coordinator = AgentTaskCoordinator(
        pipeline.repository,
        AsyncMock(),
        run_id=current.run_id,
        generation=current.generation,
    )
    facade = SimpleNamespace(
        parent=pipeline.parent,
        repository=pipeline.repository,
        coordinator=coordinator,
        delegation_enabled=True,
    )
    with pytest.raises(ServiceError) as error:
        await AgentTaskTools.reply(
            facade,
            FileMutationCall("stale-decision"),
            {"task_id": current.id, "expected_revision": original.revision, "action": action},
        )
    assert error.value.code == ErrorCode.VERSION_CONFLICT
    assert pipeline.parent.files.target("a.py").read_bytes() == before
    assert (await pipeline.repository.get(current.id)).status == "succeeded"


@pytest.mark.asyncio
async def test_changed_revision_during_publication_preparation_preserves_primary(
    pipeline, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks import (
        module_snapshots as module_snapshots,
    )

    tools, original = await candidate(pipeline, "a.py")
    before = pipeline.parent.files.target("a.py").read_bytes()
    await pipeline.write(tools, "a.py", b"a = 123\n")
    current = await delivered(pipeline, original)
    project = module_snapshots.project_snapshot
    changed = False

    async def race(*args, **kwargs):
        nonlocal changed
        result = await project(*args, **kwargs)
        if not changed:
            changed = True
            await pipeline.repository.change(current.id, current.revision, message="Reconsider.")
        return result

    monkeypatch.setattr(module_snapshots, "project_snapshot", race)
    with pytest.raises(ServiceError) as error:
        await publish_task_changes(
            pipeline.parent,
            current,
            current.result["delivery"],
            ["a.py"],
            expected_revision=current.revision,
            decision="accept",
        )
    assert error.value.code == ErrorCode.VERSION_CONFLICT
    assert pipeline.parent.files.target("a.py").read_bytes() == before


@pytest.mark.asyncio
async def test_acceptance_resume_reuses_confirmed_publication(pipeline, monkeypatch):
    tools, original = await candidate(pipeline, "a.py")
    await pipeline.write(tools, "a.py", b"a = 123\n")
    current = await delivered(pipeline, original)
    coordinator = AgentTaskCoordinator(
        pipeline.repository, AsyncMock(), run_id=current.run_id, generation=current.generation
    )
    facade = SimpleNamespace(
        parent=pipeline.parent,
        repository=pipeline.repository,
        coordinator=coordinator,
        delegation_enabled=True,
    )
    reply = coordinator.reply
    monkeypatch.setattr(coordinator, "reply", AsyncMock(side_effect=RuntimeError("Interrupted.")))
    arguments = {"task_id": current.id, "expected_revision": current.revision, "action": "accept"}
    with pytest.raises(RuntimeError, match="Interrupted"):
        await AgentTaskTools.reply(facade, FileMutationCall("accept-once"), arguments)
    target = pipeline.parent.files.target("a.py")
    written_at = target.stat().st_mtime_ns
    assert target.read_bytes() == b"a = 123\n"
    assert (await pipeline.repository.get(current.id)).status == "succeeded"
    monkeypatch.setattr(coordinator, "reply", reply)
    result = await AgentTaskTools.reply(facade, FileMutationCall("accept-once"), arguments)
    assert result["status"] == "accepted"
    assert target.stat().st_mtime_ns == written_at
