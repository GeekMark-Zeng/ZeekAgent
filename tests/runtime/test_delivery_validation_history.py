"""Historical failures cannot invalidate a proven rerun or hide unresolved checks."""

import sys
from datetime import timedelta

import pytest
from sqlalchemy import insert, update

from tests.runtime.test_agent_task_coordinator import repository as repository
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import architecture
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from tests.runtime.test_task_delivery import delivery, save_process_evidence
from tests.runtime.test_task_delivery import recorded_delivery as recorded_delivery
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


@pytest.mark.parametrize(
    "defect",
    [
        None,
        "command",
        "cwd",
        "inputs",
        "environment",
        "scope",
        "owner",
        "unknown",
        "later_failure",
        "overlap",
        "missing_identity",
    ],
)
async def test_ready_delivery_distinguishes_superseded_failures_from_unresolved_checks(
    repository, recorded_delivery, defect
):
    task, passed, operation, result = recorded_delivery
    action = {
        **operation.normalized_action,
        "argv": ["node", "--test", "tests/storage.test.js"],
        "arguments": {
            "program": "node",
            "argv": ["--test", "tests/storage.test.js"],
            "cwd": "game",
            "input_paths": ["game/storage.js", "game/tests/storage.test.js"],
        },
        "environment_digest": content_digest("node environment"),
        "capture_config_digest": content_digest("task capture"),
        "verification_capture_config_digest": content_digest("verification capture"),
        "execution_scope": "readonly_snapshot",
        "closed_input_paths": ["game/storage.js", "game/tests/storage.test.js"],
    }
    operation = operation.model_copy(update={"normalized_action": action})
    failed = passed.model_copy(
        update={
            "id": "process-earlier-failure",
            "operation_id": "operation-earlier-failure",
            "exit_code": 1,
            "started_at": passed.started_at - timedelta(seconds=2),
            "finished_at": passed.started_at - timedelta(seconds=1),
        }
    )
    failed_action = {**action, "snapshot_digest": content_digest("before repair")}
    if defect == "command":
        failed_action = {**failed_action, "argv": ["node", "--test", "tests/rules.test.js"]}
    elif defect in {"cwd", "inputs"}:
        failed_action["arguments"] = {
            **action["arguments"],
            **({"cwd": "other"} if defect == "cwd" else {"input_paths": ["game/rules.js"]}),
        }
    elif defect == "environment":
        failed_action["environment_digest"] = content_digest("other environment")
    elif defect == "scope":
        failed_action["capture_config_digest"] = content_digest("other capture")
    elif defect == "owner":
        failed_action["delegation_task_id"] = "other-task"
    elif defect == "unknown":
        failed = failed.model_copy(update={"status": "running", "finished_at": None})
    elif defect == "later_failure":
        failed = failed.model_copy(
            update={
                "started_at": passed.started_at + timedelta(seconds=1),
                "finished_at": passed.finished_at + timedelta(seconds=2),
            }
        )
    elif defect == "overlap":
        failed = failed.model_copy(update={"finished_at": passed.started_at + timedelta(seconds=1)})
    elif defect == "missing_identity":
        failed_action.pop("environment_digest")
        operation = operation.model_copy(
            update={
                "normalized_action": {k: v for k, v in action.items() if k != "environment_digest"}
            }
        )
    failed_operation = operation.model_copy(
        update={
            "id": failed.operation_id,
            "normalized_action": failed_action,
            "result": {**operation.result, "process_id": failed.id, "exit_code": 1},
        }
    )
    async with repository.database.transaction() as transaction:
        await transaction.connection.execute(
            update(operations)
            .where(operations.c.id == operation.id)
            .values(snapshot_json=operation.model_dump(mode="json"))
        )
        await transaction.connection.execute(
            insert(operations).values(
                id=failed_operation.id,
                version=1,
                owner_key=task.run_id,
                logical_key="earlier-failed-check",
                run_id=task.run_id,
                status=failed_operation.status,
                snapshot_json=failed_operation.model_dump(mode="json"),
            )
        )
        await transaction.connection.execute(
            insert(processes).values(
                id=failed.id,
                created_at=failed.created_at.isoformat(),
                updated_at=failed.updated_at.isoformat(),
                run_id=task.run_id,
                operation_id=failed.operation_id,
                status=failed.status,
                snapshot_json=failed.model_dump(mode="json"),
            )
        )
    result["structured_result"]["process_ids"] = [passed.id, failed.id]
    checked = await validate_delivery(repository.database, task, result)
    assert checked["status"] == ("succeeded" if defect is None else "blocked"), checked
    if defect is None:
        assert [item["process_id"] for item in checked["delivery"]["process_evidence"]] == [
            passed.id
        ]
        assert checked["delivery"]["process_history"][0]["superseded_by"] == passed.id
        assert checked["delivery"]["process_history"][0]["process_id"] == failed.id
        assert checked["structured_result"]["process_ids"] == [passed.id, failed.id]


@pytest.mark.parametrize("change", [None, "source", "environment", "resume"])
async def test_superseding_rerun_must_still_prove_current_candidate(pipeline, change):
    await pipeline.pipeline.configure(architecture(), None)
    tools, identifier = await pipeline.owner("a")
    await pipeline.write(tools, "a.py", b"value = 1\n")
    task = await pipeline.repository.get(identifier)
    before = await candidate_snapshot(tools)
    await pipeline.write(tools, "a.py", b"value = 2\n")
    after = await candidate_snapshot(tools)
    passed, operation = await save_process_evidence(pipeline.repository, task)
    argv = [sys.executable, "-m", "unittest"]
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
        PipelineSnapshots,
    )

    _, policy = await PipelineSnapshots(pipeline.parent).capture_configuration(
        (await pipeline.parent.copy()).workspace_id
    )
    action = {
        **operation.normalized_action,
        "argv": argv,
        "arguments": {"input_paths": ["a.py"]},
        "environment_digest": environment_digest(argv),
        "capture_config_digest": after["capture_config_digest"],
        "verification_capture_config_digest": policy,
        "execution_scope": "readonly_snapshot",
        "closed_input_paths": ["a.py"],
        "before_snapshot_id": after["snapshot_id"],
        "after_snapshot_id": after["snapshot_id"],
        "snapshot_digest": after["digest"],
    }
    if change == "environment":
        action["environment_digest"] = content_digest("outdated environment")
    copy = await pipeline.parent.copy()
    context = ExecutionContext(mode="trusted_local", working_copy_id=copy.id)
    operation = operation.model_copy(
        update={
            "normalized_action": action,
            "execution_context": context,
            "target": {"root_path": copy.root_path},
            "result": {
                **operation.result,
                "before_snapshot_id": after["snapshot_id"],
                "after_snapshot_id": after["snapshot_id"],
            },
        }
    )
    passed = passed.model_copy(update={"execution_context": context})
    failed = passed.model_copy(
        update={
            "id": "process-before-repair",
            "operation_id": "operation-before-repair",
            "exit_code": 1,
            "started_at": passed.started_at - timedelta(seconds=2),
            "finished_at": passed.started_at - timedelta(seconds=1),
        }
    )
    failed_operation = operation.model_copy(
        update={
            "id": failed.operation_id,
            "normalized_action": {
                **action,
                "before_snapshot_id": before["snapshot_id"],
                "after_snapshot_id": before["snapshot_id"],
                "snapshot_digest": before["digest"],
            },
            "result": {
                **operation.result,
                "process_id": failed.id,
                "exit_code": 1,
                "before_snapshot_id": before["snapshot_id"],
                "after_snapshot_id": before["snapshot_id"],
            },
        }
    )
    async with pipeline.repository.database.transaction() as transaction:
        await transaction.connection.execute(
            update(processes)
            .where(processes.c.id == passed.id)
            .values(snapshot_json=passed.model_dump(mode="json"))
        )
        await transaction.connection.execute(
            update(operations)
            .where(operations.c.id == operation.id)
            .values(snapshot_json=operation.model_dump(mode="json"))
        )
        await transaction.connection.execute(
            insert(operations).values(
                id=failed_operation.id,
                version=1,
                owner_key=task.run_id,
                logical_key="before-repair",
                run_id=task.run_id,
                status=failed_operation.status,
                snapshot_json=failed_operation.model_dump(mode="json"),
            )
        )
        await transaction.connection.execute(
            insert(processes).values(
                id=failed.id,
                created_at=failed.created_at.isoformat(),
                updated_at=failed.updated_at.isoformat(),
                run_id=task.run_id,
                operation_id=failed.operation_id,
                status=failed.status,
                snapshot_json=failed.model_dump(mode="json"),
            )
        )
    if change == "source":
        await pipeline.write(tools, "a.py", b"value = 3\n")
    elif change == "resume":
        task = await pipeline.repository.change(task.id, task.revision, execution_epoch=2)
    checked = await validate_delivery(
        pipeline.repository.database,
        task,
        {
            "status": "succeeded",
            "invocation_id": task.invocation_id,
            "structured_result": delivery(process_ids=[failed.id, passed.id]),
        },
        parent=pipeline.parent,
    )
    assert checked["status"] == ("succeeded" if change in {None, "resume"} else "blocked"), checked
    if change in {"source", "environment"}:
        assert "candidate inputs" in checked["summary"], checked
    assert (await pipeline.repository.get(task.id)).status == task.status
