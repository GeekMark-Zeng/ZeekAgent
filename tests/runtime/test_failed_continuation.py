"""Terminal failures may continue only while the original execution boundary is safe."""

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import messages, workspace_session
from tests.runtime.test_run_continuation import continuation, fail_then_resume
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_snapshots import (
    RunSnapshotService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunInputCreate


async def test_failed_checkpoint_retains_unprocessed_guidance_without_replaying_completed_write(
    execution, monkeypatch, tmp_path
):
    runs, driver, *_ = execution
    finish = runs.finish
    pending = None

    async def fail_with_pending_guidance(run_id, generation, status, *args, **kwargs):
        nonlocal pending
        if status == "failed" and pending is None:
            current = await runs.get(run_id)
            response = await RunInputService(runs.database).submit(
                run_id,
                RunInputCreate(
                    kind="steer",
                    expected_generation=generation,
                    input={
                        "content_blocks": [
                            {"type": "text", "text": "Summarize the retained result. Do not edit."}
                        ]
                    },
                ),
                current.version,
                "guidance-arriving-with-failure",
            )
            pending = response.body["id"]
        return await finish(run_id, generation, status, *args, **kwargs)

    monkeypatch.setattr(runs, "finish", fail_with_pending_guidance)
    failed, root = await failed_run(execution, monkeypatch, tmp_path)
    assert pending is not None
    assert failed.pending_input_ids == [pending]
    before = await RunSnapshotService(runs.database).capture(failed.id)
    assert next(item for item in before.inputs if item.id == pending).status == "pending"
    await RunContinuationService(runs, driver.connections.saver).resume(
        failed.id, continuation(failed), failed.version, "continue-with-retained-guidance"
    )
    await driver.execute(await runs.claim("resume-with-guidance"))
    final = await runs.get(failed.id)
    assert final.status == "succeeded"
    assert (final.id, final.generation, final.thread_id) == (
        failed.id,
        failed.generation,
        failed.thread_id,
    )
    after = await RunSnapshotService(runs.database).capture(final.id)
    assert next(item for item in after.inputs if item.id == pending).status == "applied"
    assert (root / "generated.txt").read_text() == "first effect"
    assert len(await effect_rows(runs, failed.id)) == 1


async def failed_run(execution, monkeypatch, tmp_path):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    model = fail_then_resume(execution, monkeypatch, write=True)
    # A non-transient failure is terminal, while retaining the native checkpoint.
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.driver.transient_model_error",
        lambda error: False,
    )
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("original"))
    failed = await runs.get(accepted.id)
    assert failed.status == "failed"
    assert (root / "generated.txt").read_text() == "first effect"
    model["fail"] = False
    return failed, root


async def test_failed_run_continues_same_checkpoint_without_repeating_completed_write(
    execution, monkeypatch, tmp_path
):
    runs, driver, *_ = execution
    failed, root = await failed_run(execution, monkeypatch, tmp_path)
    prior = await messages(runs, failed.session_id)
    service = RunContinuationService(runs, driver.connections.saver)
    request = continuation(failed)
    accepted = await service.resume(failed.id, request, failed.version, "recover")
    assert await service.resume(failed.id, request, failed.version, "recover") == accepted
    await driver.execute(await runs.claim("recovered"))
    final = await runs.get(failed.id)
    assert final.status == "succeeded"
    assert (final.id, final.thread_id, final.generation, final.development_id) == (
        failed.id,
        failed.thread_id,
        failed.generation,
        failed.development_id,
    )
    assert (root / "generated.txt").read_text() == "first effect"
    assert len(await effect_rows(runs, failed.id)) == 1
    assert {row["id"] for row in prior} <= {
        row["id"] for row in await messages(runs, failed.session_id)
    }


async def test_failed_continuation_rejects_changed_files_without_overwriting_them(
    execution, monkeypatch, tmp_path
):
    runs, driver, *_ = execution
    failed, root = await failed_run(execution, monkeypatch, tmp_path)
    (root / "generated.txt").write_text("new user work")
    with pytest.raises(ServiceError) as error:
        await RunContinuationService(runs, driver.connections.saver).resume(
            failed.id, continuation(failed), failed.version, "changed-files"
        )
    assert error.value.details["reason"] == "continuation_files_changed"
    assert "generated.txt" in error.value.details["changed_paths"]
    assert (await runs.get(failed.id)).status == "failed"
    assert (root / "generated.txt").read_text() == "new user work"
    assert len(await effect_rows(runs, failed.id)) == 1


async def test_failed_continuation_rejects_a_newer_task(execution, monkeypatch, tmp_path):
    runs, driver, *_ = execution
    failed, _ = await failed_run(execution, monkeypatch, tmp_path)
    await accept(runs, failed.session_id, key="newer")
    with pytest.raises(ServiceError) as error:
        await RunContinuationService(runs, driver.connections.saver).resume(
            failed.id, continuation(failed), failed.version, "old-execution"
        )
    assert error.value.code == ErrorCode.SESSION_BUSY
    assert (await runs.get(failed.id)).status == "failed"


async def test_files_changed_after_admission_block_dispatch(execution, monkeypatch, tmp_path):
    runs, driver, _, requests, *_ = execution
    failed, root = await failed_run(execution, monkeypatch, tmp_path)
    count = len(requests)
    await RunContinuationService(runs, driver.connections.saver).resume(
        failed.id, continuation(failed), failed.version, "admit-before-change"
    )
    (root / "generated.txt").write_text("edit after recovery admission")
    await driver.execute(await runs.claim("changed-before-dispatch"))
    assert (await runs.get(failed.id)).status == "recovery_required"
    assert len(requests) == count
    assert (root / "generated.txt").read_text() == "edit after recovery admission"
    assert len(await effect_rows(runs, failed.id)) == 1


async def test_unknown_effect_must_be_reconciled_before_failed_continuation(
    execution, monkeypatch, tmp_path
):
    from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
        OperationService,
    )
    from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
    from zeekagent.domain.operations import ExecutionContext

    runs, driver, *_ = execution
    service = OperationService(runs.database, ArtifactService(runs.database, driver.settings))
    finish = runs.finish
    operation = None

    async def finish_with_unknown(run_id, generation, status, *args, **kwargs):
        nonlocal operation
        if status == "failed":
            operation = await service.register(
                "uncertain-effect",
                {"tool": "run_shell"},
                {"path": "workspace"},
                ExecutionContext(mode="trusted_local"),
                run_id=run_id,
                generation=generation,
            )
            await service.record_start(operation.id, operation.version)
        return await finish(run_id, generation, status, *args, **kwargs)

    monkeypatch.setattr(runs, "finish", finish_with_unknown)
    failed, _ = await failed_run(execution, monkeypatch, tmp_path)
    assert operation is not None
    await service.recover()
    with pytest.raises(ServiceError) as error:
        await RunContinuationService(runs, driver.connections.saver).resume(
            failed.id, continuation(failed), failed.version, "unknown-effect"
        )
    assert error.value.code == ErrorCode.OPERATION_RESULT_UNKNOWN
    assert error.value.details["operation_id"] == operation.id
    assert (await service.get(operation.id)).status == "unknown"
    assert (await runs.get(failed.id)).status == "failed"


async def test_continues_checkpoint_saved_before_decision_middleware_was_added(
    execution, monkeypatch, tmp_path
):
    from langchain.agents.middleware import AgentMiddleware

    with monkeypatch.context() as old_runtime:
        old_runtime.setattr(
            "zeekagent.adapters.engines.langgraph.execution.internal.runtime.user_decisions.UserDecisionMiddleware",
            lambda *args: AgentMiddleware(),
        )
        failed, _ = await failed_run(execution, old_runtime, tmp_path)
    runs, driver, *_ = execution
    await RunContinuationService(runs, driver.connections.saver).resume(
        failed.id, continuation(failed), failed.version, "original-graph"
    )
    await driver.execute(await runs.claim("updated-graph"))
    assert (await runs.get(failed.id)).status == "succeeded"
    assert len(await effect_rows(runs, failed.id)) == 1
