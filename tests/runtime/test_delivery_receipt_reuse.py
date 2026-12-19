"""A report-only continuation can retain proven candidate validation without replay."""

import sys
from types import SimpleNamespace

import pytest
from sqlalchemy import update

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import architecture
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from tests.runtime.test_task_delivery import delivery, save_process_evidence
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_recovery import (
    reconcile_task,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_delivery import (
    validate_delivery,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
    candidate_snapshot,
)
from zeekagent.adapters.engines.langgraph.verification.validation_failures import environment_digest
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.serialization import content_digest


@pytest.mark.parametrize("change", [None, "source", "environment", "scope", "unknown"])
async def test_report_only_resume_reuses_only_unchanged_owned_validation(pipeline, change):
    await pipeline.pipeline.configure(architecture(), None)
    tools, identifier = await pipeline.owner("a")
    await pipeline.write(tools, "a.py", b"value = 1\n")
    task = await pipeline.repository.get(identifier)
    snapshot = await candidate_snapshot(tools)
    process, operation = await save_process_evidence(pipeline.repository, task)
    copy = await pipeline.parent.copy()
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
        PipelineSnapshots,
    )

    _, policy = await PipelineSnapshots(pipeline.parent).capture_configuration(copy.workspace_id)
    argv = [sys.executable, "-m", "unittest"]
    action = {
        **operation.normalized_action,
        "arguments": {"input_paths": ["a.py"]},
        "argv": argv,
        "execution_scope": "readonly_snapshot",
        "before_snapshot_id": snapshot["snapshot_id"],
        "after_snapshot_id": snapshot["snapshot_id"],
        "snapshot_digest": snapshot["digest"],
        "capture_config_digest": snapshot["capture_config_digest"],
        "verification_capture_config_digest": policy,
        "environment_digest": environment_digest(argv),
    }
    if change == "environment":
        action["environment_digest"] = content_digest("another environment")
    if change == "scope":
        action["capture_config_digest"] = content_digest("another baseline")
    context = ExecutionContext(mode="trusted_local", working_copy_id=copy.id)
    operation = operation.model_copy(
        update={
            "normalized_action": action,
            "execution_context": context,
            "target": {"root_path": copy.root_path},
            "status": "unknown" if change == "unknown" else "succeeded",
            "result": {
                **operation.result,
                "before_snapshot_id": snapshot["snapshot_id"],
                "after_snapshot_id": snapshot["snapshot_id"],
            },
        }
    )
    process = process.model_copy(update={"execution_context": operation.execution_context})
    async with pipeline.repository.database.transaction() as transaction:
        await transaction.connection.execute(
            update(operations)
            .where(operations.c.id == operation.id)
            .values(snapshot_json=operation.model_dump(mode="json"), status=operation.status)
        )
        await transaction.connection.execute(
            update(processes)
            .where(processes.c.id == process.id)
            .values(snapshot_json=process.model_dump(mode="json"))
        )
    if change == "source":
        await pipeline.write(tools, "a.py", b"value = 2\n")
    task = await pipeline.repository.change(task.id, task.revision, execution_epoch=2)
    result = {
        "status": "succeeded",
        "invocation_id": task.invocation_id,
        "structured_result": delivery(process_ids=[process.id]),
    }
    checked = await validate_delivery(
        pipeline.repository.database, task, result, parent=pipeline.parent
    )
    assert checked["status"] == ("succeeded" if change is None else "blocked"), checked
    if change is None:
        evidence = checked["delivery"]["process_evidence"][0]
        assert evidence["process_id"] == process.id
        assert evidence["reuse"]["source_epoch"] == 1
        assert evidence["reuse"]["validated_epoch"] == 2
    async with pipeline.repository.database.engine.connect() as connection:
        saved = await connection.scalar(
            operations.select()
            .with_only_columns(operations.c.snapshot_json)
            .where(operations.c.id == operation.id)
        )
    assert saved == operation.model_dump(mode="json")


async def test_recovered_invocation_cannot_mark_an_invalid_delivery_successful(pipeline):
    await pipeline.pipeline.configure(architecture(), None)
    _, identifier = await pipeline.owner("a")
    task = await pipeline.repository.get(identifier)
    await pipeline.parent.journal.finish_invocation(
        task.invocation_id, "succeeded", structured_result=delivery(process_ids=["missing-process"])
    )
    recovered = await reconcile_task(
        SimpleNamespace(repository=pipeline.repository, parent=pipeline.parent), task
    )
    assert recovered.status == "blocked"
    assert recovered.result["status"] == "blocked"
    assert "unavailable process evidence" in recovered.result["summary"]
