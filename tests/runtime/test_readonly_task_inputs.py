"""New read-only tasks inspect accepted outputs without importing unfinished sibling work."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import architecture
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    AgentTaskTools,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import task_baseline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_publication import (
    freeze_delivery,
    publish_task_changes,
    snapshot_reference,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.storage.internal.persistence.development_files import reserve_paths
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError


@pytest.mark.parametrize("action", ["start", "resume"])
@pytest.mark.parametrize("kind", ["file", "subtree"])
async def test_readonly_task_rejects_an_empty_selected_snapshot_before_scheduling(
    pipeline, action, kind
):
    parent = pipeline.parent
    async with parent.journal.database.transaction() as transaction:
        await reserve_paths(
            transaction.connection, "paused-foreign-goal", parent.files.root, ["a.py"], "main"
        )
    async with parent.file_lock:
        baseline = await task_baseline(parent)
    tools = AgentTaskTools(
        SimpleNamespace(
            parent=parent,
            configuration=parent.configuration,
            driver=pipeline.driver,
            capacity=asyncio.Semaphore(0),
            event=AsyncMock(),
        )
    )
    tools.coordinator.scheduling_enabled = False
    tools.coordinator.allow_verification = True
    contract = {
        "title": "Inspect the protected input",
        "purpose": "verification",
        "task": "Review the selected immutable source without changing it.",
        "read_paths": [{"kind": kind, "path": "a.py"}],
        "acceptance_criteria": ["Return findings supported by the selected source."],
    }
    previous = None
    if action == "resume":
        previous = await tools.repository.create(
            "existing-review",
            AgentTaskContract.model_validate(contract),
            parent.run.id,
            parent.run.generation,
            baseline_snapshot_id=baseline,
        )
        previous = await tools.repository.change(previous.id, previous.revision, status="cancelled")
    try:
        with pytest.raises(ServiceError) as failure:
            if previous is None:
                await tools.start(FileMutationCall("missing-input-review"), contract)
            else:
                await tools.reply(
                    FileMutationCall("resume-missing-input-review"),
                    {
                        "task_id": previous.id,
                        "expected_revision": previous.revision,
                        "action": "resume",
                    },
                )
        assert failure.value.code == ErrorCode.DEPENDENCY_CONFLICT
        assert failure.value.details["reason"] == "task_read_inputs_unavailable"
        assert failure.value.details["read_paths"] == contract["read_paths"]
        assert failure.value.details["baseline_snapshot_id"]
        if previous is None:
            assert not await tools.repository.list()
        else:
            assert await tools.repository.get(previous.id) == previous
        assert (parent.files.root / "a.py").read_bytes() == b"a = 0\n"
    finally:
        await tools.coordinator.close(cancelled=True)


@pytest.mark.parametrize("selection", ["partial", "empty_directory"])
async def test_readonly_task_retains_valid_partial_or_empty_directory_read_scopes(
    pipeline, selection
):
    parent = pipeline.parent
    (parent.files.root / "empty").mkdir()
    targets = (
        [{"kind": "subtree", "path": "empty"}]
        if selection == "empty_directory"
        else [{"kind": "file", "path": path} for path in ["a.py", "optional.txt"]]
    )
    tools = AgentTaskTools(
        SimpleNamespace(
            parent=parent,
            configuration=parent.configuration,
            driver=pipeline.driver,
            capacity=asyncio.Semaphore(0),
            event=AsyncMock(),
        )
    )
    tools.coordinator.scheduling_enabled = False
    tools.coordinator.allow_verification = True
    try:
        started = await tools.start(
            FileMutationCall("valid-read-scope"),
            {
                "title": "Inspect available inputs",
                "purpose": "verification",
                "task": "Inspect the selected inputs and report any limits.",
                "read_paths": targets,
                "acceptance_criteria": ["Return observations of the available input scope."],
            },
        )
        task = await tools.repository.get(started["task_id"])
        assert task.status == "queued"
        assert task.contract.read_paths is not None
        assert [target.model_dump() for target in task.contract.read_paths] == targets
        assert (parent.files.root / "a.py").read_bytes() == b"a = 0\n"
    finally:
        await tools.coordinator.close(cancelled=True)


@pytest.mark.parametrize("capabilities", [[], ["file_read"]])
async def test_text_only_task_can_start_and_resume_without_an_unrelated_file_baseline(
    pipeline, capabilities
):
    parent = pipeline.parent
    async with parent.journal.database.transaction() as transaction:
        await reserve_paths(
            transaction.connection, "foreign", parent.files.root, ["a.py"], "foreign-child"
        )
    tools = AgentTaskTools(
        SimpleNamespace(
            parent=parent,
            configuration=parent.configuration,
            driver=pipeline.driver,
            capacity=asyncio.Semaphore(0),
            event=AsyncMock(),
        )
    )
    contract = {
        "title": "Analyze supplied text",
        "purpose": "analysis",
        "task": "Explain the supplied addition expression without accessing workspace files.",
        "read_paths": [],
        "requested_capabilities": capabilities,
        "acceptance_criteria": ["Return an explanation and technical summary."],
    }
    try:
        if capabilities:
            with pytest.raises(ServiceError, match="stable development baseline"):
                await tools.start(FileMutationCall("text-analysis"), contract)
            assert not await tools.repository.list()
            return
        started = await tools.start(FileMutationCall("text-analysis"), contract)
        task = await tools.repository.get(started["task_id"])
        assert task.baseline_snapshot_id is None
        assert task.execution_binding["tools"] == ["report_agent_blocked"]
        assert task.execution_binding["read_paths"] == []
        cancelled = await tools.repository.change(task.id, task.revision, status="cancelled")
        resumed = await tools.reply(
            FileMutationCall("resume-text-analysis"),
            {"task_id": task.id, "expected_revision": cancelled.revision, "action": "resume"},
        )
        saved = await tools.repository.get(resumed["task_id"])
        assert saved.id == task.id
        assert saved.contract == task.contract
        assert saved.baseline_snapshot_id is None
        assert saved.execution_binding == task.execution_binding
        assert len(await tools.repository.list()) == 1
        assert (parent.files.root / "a.py").read_bytes() == b"a = 0\n"
    finally:
        await tools.coordinator.close(cancelled=True)


@pytest.mark.parametrize("state", ["settled", "active_sibling", "accepted_changed", "resume"])
async def test_readonly_task_admission_uses_current_accepted_files(pipeline, state):
    (pipeline.parent.files.root / "a.py").unlink()
    await pipeline.pipeline.configure(architecture(), None)
    async with pipeline.parent.file_lock:
        initial = await task_baseline(pipeline.parent)
    writer, identifier = await pipeline.owner("a")
    await pipeline.write(writer, "a.py", b"accepted_value = 7\n")
    original = await pipeline.repository.get(identifier)
    frozen = await freeze_delivery(pipeline.parent, original)
    await publish_task_changes(pipeline.parent, original, frozen, ["a.py"])
    settled = await pipeline.settle_owner(identifier)
    await pipeline.repository.change(settled.id, settled.revision, status="accepted")
    if state == "active_sibling":
        await pipeline.owner("b")
        (pipeline.parent.files.root / "b.py").write_bytes(b"unaccepted_live_value = 99\n")
    elif state == "accepted_changed":
        (pipeline.parent.files.root / "a.py").write_bytes(b"unaccepted_revision = 99\n")
    delegation = SimpleNamespace(
        parent=pipeline.parent,
        configuration=pipeline.parent.configuration,
        driver=pipeline.driver,
        capacity=asyncio.Semaphore(0),
        event=AsyncMock(),
    )
    tools = AgentTaskTools(delegation)
    tools.coordinator.scheduling_enabled = False
    tools.coordinator.allow_verification = True
    contract = {
        "title": "Inspect accepted game",
        "purpose": "verification",
        "task": "Read the accepted module and verify its integration.",
        "acceptance_criteria": ["The accepted file is present."],
    }
    try:
        if state == "accepted_changed":
            with pytest.raises(ServiceError) as failure:
                await tools.start(FileMutationCall("review-current"), contract)
            assert failure.value.code == ErrorCode.MERGE_CONFLICT
            assert "changed after" in failure.value.message
            assert len(await pipeline.repository.list()) == 1
            return
        if state == "resume":
            previous = await tools.repository.create(
                "old-review",
                AgentTaskContract.model_validate(contract),
                pipeline.parent.run.id,
                pipeline.parent.run.generation,
                baseline_snapshot_id=initial,
            )
            previous = await tools.repository.change(
                previous.id, previous.revision, status="cancelled"
            )
            started = await tools.reply(
                FileMutationCall("resume-review"),
                {
                    "task_id": previous.id,
                    "expected_revision": previous.revision,
                    "action": "resume",
                    "message": "Inspect the newly accepted inputs.",
                },
            )
            assert started["task_id"] == previous.id
        else:
            started = await tools.start(FileMutationCall("review-current"), contract)
        task = await tools.repository.get(started["task_id"])
        reference = await snapshot_reference(pipeline.parent, task.baseline_snapshot_id)
        manifest = await PipelineSnapshots(pipeline.parent).manifest(reference)
        store = pipeline.parent.mutations.writes.store
        contents = {
            entry.path: store.blobs.read(entry.digest, entry.byte_length)
            for entry in manifest.files
        }
        assert contents.get("a.py") == b"accepted_value = 7\n", contents
        assert contents["b.py"] == b"b = 0\n"
        assert (await pipeline.repository.get(identifier)).status == "accepted"
        assert (pipeline.parent.files.root / "a.py").read_bytes() == b"accepted_value = 7\n"
    finally:
        await tools.coordinator.close(cancelled=True)
