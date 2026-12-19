"""Only service-owned and still authorized starting observations reach main collection."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from tests.runtime.test_verifier_selection import intent, manifest
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.primary_provenance import recorded_scope
from zeekagent.adapters.engines.langgraph.verification.primary_scope import collection_scope
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.task_constraints import TaskConstraintState


async def collect(
    monkeypatch, *, occupied=False, changed_capture=False, denied=False, projected=False
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard as guard
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks import (
        task_verification_policy as policies,
    )

    parent = SimpleNamespace(
        configuration=SimpleNamespace(
            harness=HarnessPolicy.select("sim", {}, {}, ()),
            task_scope_required=True,
            execution_mode="trusted_local",
            workflow_parent=False,
            replay_preview_id=None,
        ),
        tools=[SimpleNamespace(name="list_directory")],
        run=SimpleNamespace(id="run", generation=1),
        authorize=AsyncMock(),
        copy=AsyncMock(return_value=None),
        read_view=None,
    )
    if denied:
        from zeekagent.domain.errors import ErrorCode, ServiceError

        parent.authorize.side_effect = ServiceError(ErrorCode.PERMISSION_DENIED, "Denied.", 403)
    current = manifest(**{"demo/app.py": "source"})
    files = {"demo/prior.py": "original"} if occupied else {}
    before = manifest(**files).model_copy(update={"directories": ("demo", "other")})
    baseline = {
        "snapshot_id": "start",
        "capture_config_digest": "old" if changed_capture else "same",
        "digest": "before",
    }
    snapshot = {"snapshot_id": "current", "capture_config_digest": "same", "digest": "after"}
    if projected:
        baseline["input_paths"] = ["demo/app.py"]
    state = {
        "reports": {
            "acceptance": {
                "invocation_id": "review",
                "report": {"status": "failed"},
                "snapshot": snapshot,
            }
        },
        "baseline": baseline,
        "empty_starting_trees": ["demo", "other", "untrusted"],
        "intent": intent().model_dump(mode="json"),
    }
    scope = TaskConstraintState.model_validate(
        {
            "scope_id": "work",
            "inputs": [{"id": "source", "run_id": "run", "kind": "turn"}],
            "restrictions": [
                {
                    "id": 1,
                    "source_ids": ["source"],
                    "evidence": "Create only under demo",
                    "write_scope": {
                        "allow": [
                            {"path": "demo", "kind": "subtree", "operations": ["create", "write"]}
                        ],
                        "deny": [],
                    },
                }
            ],
        }
    )
    monkeypatch.setattr(guard, "current_scope", AsyncMock(return_value=scope))
    monkeypatch.setattr(
        policies,
        "task_policy",
        AsyncMock(return_value={"strategy": "standard", "admissions_used": 2}),
    )
    monkeypatch.setattr(
        PipelineSnapshots, "difference", AsyncMock(return_value=([], current, current))
    )
    return await collection_scope(parent, state, snapshot, ["demo/app.py"], (before, current), {})


async def test_main_collection_can_observe_the_same_empty_start_as_the_reviewer(monkeypatch):
    facts = await collect(monkeypatch)
    start = facts["task_start"]
    assert start["empty_captured_subtrees"] == ["demo"]
    assert start["snapshot"]["snapshot_id"] == "start"
    assert "excluded files" in start["scope"]
    assert "other" not in str(facts)


@pytest.mark.parametrize("missing", ["occupied", "changed_capture", "denied", "projected"])
async def test_main_does_not_advertise_an_unconfirmed_starting_observation(monkeypatch, missing):
    facts = await collect(monkeypatch, **{missing: True})
    assert "task_start" not in facts


def ledger_item(name, path, action):
    return {
        "id": name,
        "run_id": "run",
        "job_id": None,
        "generation": 1,
        "created_at": "2026-12-19T00:00:00Z",
        "updated_at": "2026-12-19T00:01:00Z",
        "action_digest": "sha256:" + "e" * 64,
        "status": "succeeded",
        "execution_context": {"mode": "trusted_local", "working_copy_id": "copy"},
        "target": {"root_path": "/workspace", "path": path},
        "normalized_action": action,
    }


@pytest.mark.parametrize(
    "defect",
    [
        None,
        "foreign_copy",
        "unknown",
        "outside_input",
        "traversal",
        "other_generation",
        "moved_file",
        "unrelated_directory",
        "parent_only",
        "replaced_parent",
        "shell",
        "unscoped",
    ],
)
async def test_operation_counts_require_the_entire_recorded_scope(defect):
    path = "demo/app.py"
    edit = ledger_item(
        "edit",
        path,
        {
            "tool": "edit_file",
            "arguments": {"path": path},
            "changes": [{"path": path}],
        },
    )
    test = ledger_item(
        "test",
        "demo",
        {
            "tool": "run_validation",
            "arguments": {"cwd": "demo", "input_paths": ["demo"]},
            "execution_scope": "readonly_snapshot",
            "closed_input_paths": [path],
        },
    )
    if defect == "foreign_copy":
        edit["execution_context"]["working_copy_id"] = "other"
    elif defect == "outside_input":
        test["normalized_action"]["closed_input_paths"].append("demo2/secret")
    elif defect == "traversal":
        test["normalized_action"]["arguments"]["input_paths"] = ["demo/../other"]
    elif defect == "other_generation":
        test["generation"] = 2
    elif defect == "moved_file":
        edit["normalized_action"]["changes"][0]["old_path"] = "outside/app.py"
    elif defect in ("unrelated_directory", "parent_only", "replaced_parent"):
        action = edit["normalized_action"]
        action["tool"] = "write_file"
        if defect == "parent_only":
            action["changes"].clear()
        action["changes"].append(
            {
                "kind": "add",
                "path": "demo/unrelated" if defect == "unrelated_directory" else "demo",
                "before_state": {"kind": "file"} if defect == "replaced_parent" else None,
                "after_state": {"kind": "directory"},
            }
        )
    elif defect == "shell":
        test["normalized_action"]["tool"] = "run_shell"
    elif defect == "unscoped":
        test["normalized_action"]["arguments"].pop("input_paths")
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(operations.create)
            for row in (edit, test):
                await conn.execute(
                    operations.insert().values(
                        id=row["id"],
                        version=1,
                        owner_key="run",
                        logical_key=row["id"],
                        run_id="run",
                        status="unknown" if defect == "unknown" and row is test else row["status"],
                        snapshot_json=row,
                    )
                )
        parent = SimpleNamespace(
            configuration=SimpleNamespace(workspace_id="workspace"),
            run=SimpleNamespace(id="run", generation=1),
            journal=SimpleNamespace(database=SimpleNamespace(engine=engine)),
            copy=AsyncMock(
                return_value=SimpleNamespace(
                    id="copy", root_path="/workspace", workspace_id="workspace"
                )
            ),
        )
        assert await recorded_scope(parent, {"demo"}) == (
            None if defect else {"file_edits": 1, "snapshot_validations": 1}
        )
    finally:
        await engine.dispose()
