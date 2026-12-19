"""A private process exemption needs explicit task-scope proof in its frozen configuration."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from zeekagent.adapters.storage.internal.persistence.validation_boundaries import (
    isolated_workspace_operations,
)
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import content_digest, utc_now


@pytest.mark.parametrize(
    "configuration, expected",
    [
        ({}, frozenset()),
        ({"task_scope_required": False}, frozenset()),
        ({"task_scope_required": "true"}, frozenset()),
        ({"task_scope_required": True}, frozenset({"operation-private"})),
    ],
)
async def test_only_explicit_task_scope_can_exempt_a_private_snapshot_process(
    configuration, expected
):
    now = utc_now()
    digest = content_digest("snapshot")
    action = {
        "tool": "run_validation",
        "execution_scope": "readonly_snapshot",
        "before_snapshot_id": "snapshot-private",
        "after_snapshot_id": "snapshot-private",
        "snapshot_digest": digest,
    }
    context = ExecutionContext(mode="trusted_local", working_copy_id="copy-private")
    target = {"root_path": "C:/private-copy"}
    operation = Operation(
        id="operation-private",
        created_at=now,
        updated_at=now,
        run_id="run-current",
        job_id=None,
        generation=1,
        invocation_id="invocation-current",
        normalized_action=action,
        target=target,
        execution_context=context,
        action_digest=content_digest(
            {
                "action": action,
                "target": target,
                "execution_context": context.model_dump(mode="json"),
            }
        ),
        status="running",
    )
    process = Process(
        id="process-private",
        created_at=now,
        updated_at=now,
        run_id=operation.run_id,
        job_id=None,
        generation=1,
        invocation_id=operation.invocation_id,
        operation_id=operation.id,
        execution_context=context,
        command_digest=operation.action_digest,
        status="running",
    )
    rows = [
        (
            process.model_dump(mode="json"),
            operation.model_dump(mode="json"),
            operation.run_id,
            operation.generation,
            configuration,
            {"workspace_id": "workspace-current", "root_path": target["root_path"]},
            {"manifest": {"digest": digest}},
            "workspace-current",
        )
    ]
    connection = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: rows)))
    assert await isolated_workspace_operations(connection, "copy-private") == expected
