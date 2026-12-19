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
from zeekagent.adapters.storage.api.delivery_context import RunDeliveryQueries
from zeekagent.adapters.storage.api.execution_tables import attempts, invocations
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.tables import events
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.task_constraints import TaskConstraintState


async def collect(
    monkeypatch,
    *,
    occupied=False,
    changed_capture=False,
    denied=False,
    projected=False,
    managed=False,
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
    if managed:
        parent.run.execution_limit = SimpleNamespace(source_passages_verified=True)
        parent.journal = SimpleNamespace(database=None)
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


@pytest.mark.parametrize("delivered", [True, False])
async def test_review_start_only_identifies_a_delivered_workspace_without_host_paths(
    monkeypatch, delivered
):
    binding = {"name": "Project", "work_item_id": "ticket", "root_path": "/private"}
    if delivered:
        binding["dispatch_receipt"] = {"coordinator_instruction": "delivered"}
    monkeypatch.setattr(RunDeliveryQueries, "registered_workspace", AsyncMock(return_value=binding))
    start = (await collect(monkeypatch, managed=True))["task_start"]
    if delivered:
        assert start["registered_workspace"] == {
            "name": "Project",
            "work_item_id": "ticket",
            "dispatch_receipt": binding["dispatch_receipt"],
        }
    else:
        assert "registered_workspace" not in start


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
        "isolated_root",
        "root_shell",
        "root_foreign_input",
        "root_unbounded",
        "root_stale_manifest",
        "root_foreign_manifest",
        "root_mismatched_target",
        "failed_artifact",
        "mismatched_artifact",
        "failed_read",
        "reads",
        "outside_read",
        "unpaired_read",
        "wrong_generation",
        "wrong_call",
        "foreign_session",
        "unknown_tool",
        "no_events",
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
    root = defect == "isolated_root" or str(defect).startswith("root_")
    digest = "sha256:" + "a" * 64
    if root:
        test["target"]["path"] = "."
        validation = test["normalized_action"]
        validation.update(
            before_snapshot_id="snapshot", after_snapshot_id="snapshot", snapshot_digest=digest
        )
        if defect != "root_mismatched_target":
            validation["arguments"]["cwd"] = "."
        if defect == "root_shell":
            validation["tool"] = "run_shell"
        if defect == "root_foreign_input":
            validation["closed_input_paths"].append("demo2/private.py")
        if defect == "root_unbounded":
            validation["arguments"].pop("input_paths")
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(operations.create)
            if root:
                await conn.run_sync(file_snapshots.create)
                await conn.execute(
                    file_snapshots.insert().values(
                        id="snapshot",
                        workspace_id="other" if defect == "root_foreign_manifest" else "workspace",
                        created_at="start",
                        snapshot_json={
                            "manifest": {
                                "digest": "wrong" if defect == "root_stale_manifest" else digest
                            }
                        },
                    )
                )
            for table in (attempts, invocations, events):
                await conn.run_sync(table.create)
            if defect in {
                "failed_artifact",
                "mismatched_artifact",
                "failed_read",
                "reads",
                "outside_read",
                "unpaired_read",
                "wrong_generation",
                "wrong_call",
                "foreign_session",
                "unknown_tool",
                "no_events",
            }:
                common = dict(
                    run_id="run",
                    version=1,
                    ordinal=1,
                    execution_key="read",
                    status="succeeded",
                    snapshot_json={},
                    created_at="start",
                    updated_at="end",
                )
                await conn.execute(invocations.insert().values(id="inv", generation=1, **common))
                await conn.execute(
                    attempts.insert().values(
                        id="attempt", invocation_id="inv", kind="tool", attempt_number=1, **common
                    )
                )
                for status in ("running", "succeeded"):
                    if defect == "no_events" or defect == "unpaired_read" and status == "running":
                        continue
                    await conn.execute(
                        events.insert().values(
                            epoch="epoch",
                            event_id=status,
                            type="tool.execution",
                            run_id="run",
                            invocation_id="inv",
                            attempt_id="attempt",
                            committed_at="now",
                            session_id="other" if defect == "foreign_session" else "session",
                            generation=2 if defect == "wrong_generation" else 1,
                            payload_json={
                                "tool_name": "custom" if defect == "unknown_tool" else "read_file",
                                "tool_call_id": status if defect == "wrong_call" else "read",
                                "status": status,
                                "input": {"path": "other/x" if defect == "outside_read" else path},
                            },
                        )
                    )
                if defect in {"failed_artifact", "mismatched_artifact", "failed_read"}:
                    await conn.execute(
                        attempts.insert().values(
                            id="failed",
                            invocation_id="inv",
                            kind="tool",
                            attempt_number=1,
                            **{
                                **common,
                                "execution_key": "failed",
                                "ordinal": 2,
                                "status": "failed",
                            },
                        )
                    )
                    for result in ("running", "failed"):
                        artifact_id = result if defect == "mismatched_artifact" else "artifact_a"
                        await conn.execute(
                            events.insert().values(
                                epoch="epoch",
                                event_id="fail_" + result,
                                type="tool.execution",
                                run_id="run",
                                invocation_id="inv",
                                attempt_id="failed",
                                committed_at="now",
                                session_id="session",
                                generation=1,
                                payload_json={
                                    "tool_name": "read_file"
                                    if defect == "failed_read"
                                    else "read_artifact",
                                    "tool_call_id": "failed",
                                    "status": result,
                                    "input": {"path": path}
                                    if defect == "failed_read"
                                    else {"artifact_id": artifact_id},
                                },
                            )
                        )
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
            run=SimpleNamespace(id="run", generation=1, session_id="session"),
            journal=SimpleNamespace(database=SimpleNamespace(engine=engine)),
            copy=AsyncMock(
                return_value=SimpleNamespace(
                    id="copy", root_path="/workspace", workspace_id="workspace"
                )
            ),
        )
        edits = {"file_edits": 1, "snapshot_validations": 1}
        expected = None if defect else edits
        if defect == "isolated_root":
            expected = {**edits, "isolated_root_validations": 1}
        if defect in {"reads", "failed_artifact"}:
            expected = {**edits, "file_reads": 1, "directory_listings": 0, "content_searches": 0}
            if defect == "failed_artifact":
                expected["failed_artifact_reads"] = 1
        elif defect in {
            "mismatched_artifact",
            "failed_read",
            "outside_read",
            "unpaired_read",
            "wrong_generation",
            "wrong_call",
            "foreign_session",
            "unknown_tool",
            "no_events",
        }:
            expected = edits
        assert await recorded_scope(parent, {"demo"}) == expected
    finally:
        await engine.dispose()
