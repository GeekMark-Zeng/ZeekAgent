"""Repair controls cannot spend budget or resume writers beyond current authority."""

from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import architecture
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from tests.runtime.test_session_permissions import set_permission
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_pipeline_tools import (
    register_module_tools,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.persistence.task_constraints import (
    apply_proposal,
    read_scope,
    save_scope,
    scope_id,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.task_constraints import (
    TaskConstraintProposal,
    TaskRestriction,
    WriteScope,
)
from zeekagent.domain.tool_permissions import AgentToolLimit


@pytest.fixture
async def failed_pipeline(pipeline):
    await pipeline.pipeline.configure(architecture(same_owner=True), None)
    tools, owner = await pipeline.owner("shared")
    await pipeline.publish(tools, "a")
    await pipeline.pipeline.reconcile()
    await pipeline.finish_check("a-local", "failed")
    await pipeline.settle_owner(owner)
    async with pipeline.repository.database.transaction() as transaction:
        state = await read_scope(transaction.connection, scope_id(pipeline.parent.run))
        if state is not None and state.pending:
            await apply_proposal(
                transaction.connection,
                state,
                TaskConstraintProposal(
                    action="keep", evidence="", write_scope=None, release_ids=[], question=""
                ),
            )
    register_module_tools(pipeline.parent, pipeline.pipeline)
    return pipeline, owner


async def invoke(pipeline, name="repair_module_deliveries", arguments=None):
    return await pipeline.parent.catalog.handler(name)(
        FileMutationCall("permission-test:" + name),
        arguments
        if arguments is not None
        else {"module_ids": ["a"], "feedback": "Fix the defect."},
    )


@pytest.mark.parametrize("ceiling", ["live_session", "frozen_role", "frozen_parent"])
async def test_readonly_ceiling_denies_repair_without_spending_or_resuming(
    failed_pipeline, ceiling
):
    pipeline, owner = failed_pipeline
    before = await pipeline.pipeline.load()
    task_before = await pipeline.repository.get(owner)
    if ceiling == "live_session":
        await set_permission(
            ResourceService(pipeline.repository.database),
            pipeline.parent.run.session_id,
            "workspace_readonly",
        )
    else:
        limit = AgentToolLimit(
            permission="workspace_readonly",
            allowed_tools=[tool.name for tool in pipeline.parent.tools],
        )
        if ceiling == "frozen_role":
            pipeline.parent.frozen.agent = limit
        else:
            pipeline.parent.frozen.parent = limit
    with pytest.raises(ServiceError) as error:
        await invoke(pipeline)
    assert error.value.status_code == 403
    assert await pipeline.pipeline.load() == before
    assert await pipeline.repository.get(owner) == task_before


@pytest.mark.parametrize("restriction", ["pending", "excluded", "other_file"])
async def test_task_scope_denies_repair_without_spending_or_resuming(failed_pipeline, restriction):
    pipeline, owner = failed_pipeline
    async with pipeline.repository.database.transaction() as transaction:
        scope = await read_scope(transaction.connection, scope_id(pipeline.parent.run))
        assert scope is not None
        if restriction == "pending":
            scope.sequence += 1
        else:
            scope.restrictions = [
                TaskRestriction(
                    id=1,
                    source_ids=[],
                    evidence="Only the explicitly allowed file may be modified.",
                    write_scope=WriteScope.model_validate(
                        {
                            "allow": [
                                {
                                    "kind": "file",
                                    "path": "a.py" if restriction == "excluded" else "b.py",
                                    "operations": ["write"],
                                }
                            ],
                            "deny": [{"kind": "file", "path": "a.py"}]
                            if restriction == "excluded"
                            else [],
                        }
                    ),
                )
            ]
        await save_scope(transaction.connection, scope)
    before = await pipeline.pipeline.load()
    task_before = await pipeline.repository.get(owner)
    with pytest.raises(ServiceError) as error:
        await invoke(pipeline)
    assert error.value.details.get("task_constraint") is True
    assert await pipeline.pipeline.load() == before
    assert await pipeline.repository.get(owner) == task_before


async def test_allowed_repair_consumes_one_batch_and_resumes_original_owner(failed_pipeline):
    pipeline, owner = failed_pipeline
    await invoke(pipeline)
    state = await pipeline.pipeline.load()
    assert len(state.repair_batches) == 1
    assert state.repair_batches[0].dispatched == [owner]
    assert (await pipeline.repository.get(owner)).status == "queued"
    assert (pipeline.parent.files.root / "a.py").read_bytes() == b"a = 0\n"


async def test_unknown_module_is_rejected_before_any_repair_dispatch(failed_pipeline):
    pipeline, owner = failed_pipeline
    before = await pipeline.pipeline.load()
    task_before = await pipeline.repository.get(owner)
    with pytest.raises(ServiceError):
        await invoke(pipeline, arguments={"module_ids": ["missing"], "feedback": "Fix it."})
    assert await pipeline.pipeline.load() == before
    assert await pipeline.repository.get(owner) == task_before


async def test_readonly_metadata_access_does_not_require_source_write_authority(failed_pipeline):
    pipeline, owner = failed_pipeline
    await set_permission(
        ResourceService(pipeline.repository.database),
        pipeline.parent.run.session_id,
        "workspace_readonly",
    )
    before = await pipeline.pipeline.load()
    result = await invoke(pipeline, "get_module_pipeline", {})
    assert result["modules"][0]["delivery"]["version"] == 1
    assert result["checks"][0]["status"] == "failed"
    assert await pipeline.pipeline.load() == before
    assert (await pipeline.repository.get(owner)).status == "succeeded"


async def test_readonly_check_retry_uses_existing_read_control_without_a_repair_batch(
    failed_pipeline, monkeypatch
):
    pipeline, owner = failed_pipeline
    await set_permission(
        ResourceService(pipeline.repository.database),
        pipeline.parent.run.session_id,
        "workspace_readonly",
    )
    retry = AsyncMock()
    monkeypatch.setattr(pipeline.pipeline, "retry_checks", retry, raising=False)
    before = await pipeline.pipeline.load()
    await invoke(pipeline, "get_module_pipeline", {"retry_check_ids": ["a-local"]})
    retry.assert_awaited_once_with(["a-local"])
    assert await pipeline.pipeline.load() == before
    assert (await pipeline.repository.get(owner)).status == "succeeded"


@pytest.mark.parametrize("restriction", ["tool_name", "generation"])
async def test_metadata_controls_retain_tool_and_generation_restrictions(
    failed_pipeline, restriction
):
    pipeline, _ = failed_pipeline
    before = await pipeline.pipeline.load()
    if restriction == "tool_name":
        pipeline.parent.frozen.agent = AgentToolLimit(
            permission="full", allowed_tools=["repair_module_deliveries"]
        )
    else:
        pipeline.parent.run = pipeline.parent.run.model_copy(
            update={"generation": pipeline.parent.run.generation + 1}
        )
    with pytest.raises(ServiceError):
        await invoke(pipeline, "get_module_pipeline", {})
    assert await pipeline.pipeline.load() == before
