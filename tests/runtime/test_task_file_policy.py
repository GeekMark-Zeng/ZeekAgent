"""Mode policies and dependency snapshots cannot bypass durable file isolation."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import insert, select

from tests.persistence.test_transactions import connections as connections
from tests.persistence.test_transactions import database as database
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
    advertised_task_tool,
    authorize_task_tool,
    dependency_baseline,
    rebase_development_baseline,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.engines.langgraph.workflows.workflow_tools import WorkflowTools
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.storage.internal.application.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.blobs import BlobStore
from zeekagent.adapters.storage.internal.persistence.development_tables import developments
from zeekagent.adapters.storage.internal.persistence.file_ownership import (
    accept_main_files,
    activate_files,
    claim_files,
    settle_files,
)
from zeekagent.adapters.storage.internal.persistence.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.config import AppSettings
from zeekagent.domain.developments import Development
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import SessionCreate, WorkspaceCreate
from zeekagent.domain.serialization import utc_now


def policy_tools(database, **values):
    run = SimpleNamespace(
        **{
            "id": "test-run",
            "generation": 1,
            "development_id": None,
            "turn_id": "test-turn",
            **vars(values.pop("run", SimpleNamespace())),
        }
    )
    configuration = SimpleNamespace(
        **{
            "parent_agent_binding": None,
            "workflow_parent": False,
            "execution_scope_id": None,
            "task_binding": None,
            "development_id": None,
            "development_epoch": None,
            "delegation_task_id": None,
            "delegation_epoch": None,
            **vars(values.pop("configuration", SimpleNamespace())),
        }
    )
    return SimpleNamespace(
        **{
            "run": run,
            "configuration": configuration,
            "journal": SimpleNamespace(database=database),
            "files": None,
            "active_call": SimpleNamespace(get=lambda: None),
            "processes": SimpleNamespace(
                operations=SimpleNamespace(find_run_operation=AsyncMock(return_value=None))
            ),
            "observer": SimpleNamespace(invocation_id="main"),
            "mcp_bindings": {},
            "external_writes": SimpleNamespace(handles=lambda name, args: False),
            **values,
        }
    )


async def seed_policy_development(database, identifier):
    session = await ResourceService(database).create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local"),
        "policy-session",
    )
    value = Development(
        id=identifier,
        session_id=session.body["id"],
        goal="Check file ownership.",
        created_at=utc_now().isoformat(),
        updated_at=utc_now().isoformat(),
    )
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            insert(developments).values(
                id=value.id,
                session_id=value.session_id,
                status=value.status,
                revision=value.revision,
                snapshot_json=value.model_dump(mode="json"),
            )
        )


async def test_task_read_checks_live_permit_without_waiting_for_an_unrelated_writer(
    database, tmp_path
):
    from tests.api.test_copy_dispatch import occupied_writer
    from zeekagent.adapters.storage.internal.persistence.development_repository import (
        activate_development_execution,
        admit_development,
        finish_development,
    )

    created = await ResourceService(database).create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local"),
        "permit-for-reading",
    )
    async with database.transaction() as tx:
        grant = await admit_development(
            tx.connection,
            session_id=created.body["id"],
            run_id="test-run",
            text="Read the project note",
        )
        await activate_development_execution(
            tx.connection, grant.development_id, "test-run", grant.execution_epoch
        )
    tools = policy_tools(
        database,
        configuration=SimpleNamespace(
            task_scope_required=True,
            development_id=grant.development_id,
            development_epoch=grant.execution_epoch,
        ),
        files=ReadOnlyFiles(tmp_path),
    )
    request = {"path": "note.txt"}
    app = SimpleNamespace(state=SimpleNamespace(connections=SimpleNamespace(business=database)))
    async with occupied_writer(app), asyncio.timeout(1):
        await authorize_task_tool(tools, "read_file", request)
    async with database.transaction() as tx:
        await finish_development(tx.connection, grant.development_id, "test-run", succeeded=True)
    with pytest.raises(ServiceError, match="revoked") as denied:
        await authorize_task_tool(tools, "read_file", request)
    assert denied.value.status_code == 403


@pytest.mark.parametrize("active", [False, True])
async def test_verification_execution_keeps_original_file_ownership(database, tmp_path, active):
    from zeekagent.adapters.engines.langgraph.verification.verification_command_scope import (
        verification_command,
    )
    from zeekagent.adapters.storage.internal.persistence.file_ownership import records

    root = tmp_path / "workspace"
    root.mkdir()
    await seed_policy_development(database, "development")
    async with database.transaction() as transaction:
        await claim_files(transaction.connection, "development", "original", root, ["source.txt"])
        if active:
            await activate_files(
                transaction.connection, "development", "original", root, "child", 1
            )
        before = await records(transaction.connection, "development", root)
    tools = policy_tools(
        database,
        run=SimpleNamespace(id="test-run", generation=1),
        configuration=SimpleNamespace(
            workflow_parent=False,
            execution_scope_id=None,
            task_binding=None,
            task_scope_required=True,
            parent_agent_binding=None,
            development_id="development",
        ),
        files=ReadOnlyFiles(root),
        journal=SimpleNamespace(database=database),
        mcp_bindings={},
        active_call=SimpleNamespace(get=lambda: FileMutationCall("verification-command:check")),
        observer=SimpleNamespace(invocation_id="main"),
    )
    with pytest.raises(ServiceError):
        await authorize_task_tool(tools, "run_shell", {"command": "check"})
    token = verification_command.set(("main", "verification-command:check"))
    try:
        if active:
            with pytest.raises(ServiceError, match="Settle active developer"):
                await authorize_task_tool(tools, "run_shell", {"command": "check"})
        else:
            await authorize_task_tool(tools, "run_shell", {"command": "check"})
    finally:
        verification_command.reset(token)
    async with database.engine.connect() as connection:
        assert await records(connection, "development", root) == before
    with pytest.raises(ServiceError):
        await authorize_task_tool(tools, "run_shell", {"command": "check"})


@pytest.mark.parametrize("tool", ["run_shell", "run_workflow", "mcp_write", "git_commit"])
async def test_helpers_cannot_bypass_exact_file_tools_with_opaque_effects(database, tool):
    tools = policy_tools(
        database,
        run=SimpleNamespace(id="test-run", generation=1),
        journal=SimpleNamespace(database=database),
        configuration=SimpleNamespace(
            workflow_parent=False,
            execution_scope_id=None,
            task_binding=None,
            task_scope_required=True,
            parent_agent_binding=object(),
            delegation_task_id="task",
        ),
    )
    with pytest.raises(ServiceError, match="bypass task file isolation"):
        await authorize_task_tool(tools, tool, {})


async def test_helper_task_identity_does_not_replace_a_stable_file_view(database):
    tools = policy_tools(
        database,
        run=SimpleNamespace(id="test-run", generation=1),
        journal=SimpleNamespace(database=database),
        configuration=SimpleNamespace(
            workflow_parent=False,
            execution_scope_id=None,
            task_binding=None,
            task_scope_required=True,
            parent_agent_binding=object(),
            delegation_task_id="task",
        ),
    )
    with pytest.raises(ServiceError, match="relative paths in the stable workspace view"):
        await authorize_task_tool(tools, "write_file", {"path": "a.txt"})


@pytest.mark.parametrize("tool", ["write_file", "run_shell"])
async def test_legacy_execution_cannot_bypass_a_modern_developments_occupied_files(
    database, tmp_path, tool
):
    root = tmp_path / "workspace"
    root.mkdir()
    async with database.transaction() as transaction:
        await claim_files(transaction.connection, "modern", "original", root, ["source.txt"])
    legacy = policy_tools(
        database,
        configuration=SimpleNamespace(task_scope_required=False),
        files=ReadOnlyFiles(root),
        journal=SimpleNamespace(database=database),
        run=SimpleNamespace(id="legacy-run"),
        mcp_bindings={},
    )
    with pytest.raises(ServiceError, match="another development"):
        await authorize_task_tool(
            legacy, tool, {"path": "source.txt"} if tool == "write_file" else {}
        )


@pytest.mark.parametrize("tool", ["run_shell", "mcp_write"])
async def test_main_cannot_run_unbounded_effects_while_child_writer_is_active(
    database, tmp_path, tool
):
    root = tmp_path / "workspace"
    root.mkdir()
    await seed_policy_development(database, "dev")
    async with database.transaction() as transaction:
        await claim_files(transaction.connection, "dev", "task", root, ["new.txt"])
        await activate_files(transaction.connection, "dev", "task", root, "inv", 1)
    tools = policy_tools(
        database,
        run=SimpleNamespace(id="test-run", generation=1),
        configuration=SimpleNamespace(
            workflow_parent=False,
            execution_scope_id=None,
            task_binding=None,
            task_scope_required=True,
            parent_agent_binding=None,
            development_id="dev",
        ),
        files=ReadOnlyFiles(root),
        journal=SimpleNamespace(database=database),
        mcp_bindings={"mcp_write": object()},
    )
    with pytest.raises(ServiceError, match="Settle active developer"):
        await authorize_task_tool(tools, tool, {})


@pytest.fixture
async def dependency_tools(database, tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    for name in ("parent.txt", "accepted.txt", "active.txt"):
        (root / name).write_bytes(b"baseline")
    workspace = await ResourceService(database).create_workspace(
        WorkspaceCreate(root_path=str(root)),
        "ownership-view",
    )
    store = SnapshotContentStore(BlobStore(tmp_path / "data", 4 * 1024 * 1024))
    base = store.publish([store.put_file(path.name, path.read_bytes()) for path in root.iterdir()])
    async with database.transaction() as transaction:
        await publish_snapshot(
            transaction,
            identifier="baseline",
            workspace_id=workspace.body["id"],
            session_id="session",
            job_id=None,
            reference=base,
            manifest=store.verify(base),
            captured_at=utc_now(),
            owner_kind="development",
            owner_id="dev",
        )
        await claim_files(transaction.connection, "dev", "accepted", root, ["accepted.txt"])
        await activate_files(transaction.connection, "dev", "accepted", root, "inv-a", 1)
    (root / "accepted.txt").write_bytes(b"accepted output")
    async with database.transaction() as transaction:
        await settle_files(transaction.connection, "dev", "accepted", root, 1)
        await claim_files(
            transaction.connection, "dev", "active", root, ["active.txt", "new-child.txt"]
        )
        await activate_files(transaction.connection, "dev", "active", root, "inv-b", 1)
    (root / "parent.txt").write_bytes(b"updated parent interface")
    (root / "active.txt").write_bytes(b"unfinished sibling")
    (root / "new-child.txt").write_bytes(b"unfinished new file")
    current = store.publish(
        [store.put_file(path.name, path.read_bytes()) for path in root.iterdir()]
    )
    pipeline = SimpleNamespace(
        capture=AsyncMock(return_value={"snapshot_id": "current"}),
        manifest=AsyncMock(return_value=store.verify(current)),
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy.PipelineSnapshots",
        lambda tools: pipeline,
    )
    return SimpleNamespace(
        files=ReadOnlyFiles(root),
        mutations=SimpleNamespace(writes=SimpleNamespace(store=store)),
        configuration=SimpleNamespace(development_id="dev"),
        journal=SimpleNamespace(database=database),
        settings=AppSettings(data_dir=tmp_path / "data"),
        run=SimpleNamespace(id="run"),
        pipeline=pipeline,
        copy=AsyncMock(
            return_value=SimpleNamespace(workspace_id=workspace.body["id"], session_id="session")
        ),
    )


async def test_dependency_snapshot_contains_accepted_output_and_main_changes_but_no_active_sibling(
    database,
    dependency_tools,
):
    identifier = await dependency_baseline(dependency_tools, "baseline", ["accepted"])
    async with database.engine.connect() as connection:
        saved = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(file_snapshots.c.id == identifier)
        )
    from zeekagent.domain.file_snapshots import SnapshotBlob

    store = dependency_tools.mutations.writes.store
    snapshot = SnapshotBlob.model_validate(saved["manifest"])
    assert store.read_file(snapshot, "accepted.txt") == b"accepted output"
    assert store.read_file(snapshot, "parent.txt") == b"updated parent interface"
    assert store.read_file(snapshot, "active.txt") == b"baseline"
    assert "new-child.txt" not in {entry.path for entry in store.verify(snapshot).files}


async def test_active_dependencies_cannot_be_presented_as_accepted(dependency_tools):
    with pytest.raises(ServiceError, match="active writer"):
        await dependency_baseline(dependency_tools, "baseline", ["active"])


async def test_reopened_development_uses_current_source_without_restoring_its_old_baseline(
    database, dependency_tools
):
    from zeekagent.adapters.storage.internal.persistence.file_ownership import records
    from zeekagent.adapters.storage.internal.persistence.file_ownership_tables import (
        development_baselines,
    )

    tools = dependency_tools
    store = tools.mutations.writes.store
    async with database.transaction() as transaction:
        await settle_files(transaction.connection, "dev", "active", tools.files.root, 1)
    (tools.files.root / "accepted.txt").write_bytes(b"later completed touch support")
    tools.pipeline.manifest.side_effect = lambda _: store.verify(
        store.publish(
            [store.put_file(path.name, path.read_bytes()) for path in tools.files.root.iterdir()]
        )
    )
    baseline = await rebase_development_baseline(tools)
    assert baseline == "current"
    assert (tools.files.root / "accepted.txt").read_bytes() == b"later completed touch support"
    async with database.engine.connect() as connection:
        assert (
            await connection.scalar(
                select(development_baselines.c.snapshot_id).where(
                    development_baselines.c.development_id == "dev"
                )
            )
            == "current"
        )
        owned = next(
            row
            for row in await records(connection, "dev", tools.files.root)
            if row["task_id"] == "accepted"
        )
    assert (
        owned["settled_digest"]
        == store.put_file("accepted.txt", b"later completed touch support").digest
    )


async def test_main_takeover_dependency_requires_explicit_reacceptance_after_each_change(
    database,
    dependency_tools,
):
    tools = dependency_tools
    store = tools.mutations.writes.store
    tools.pipeline.manifest.side_effect = lambda _: store.verify(
        store.publish(
            [store.put_file(path.name, path.read_bytes()) for path in tools.files.root.iterdir()]
        )
    )
    async with database.transaction() as transaction:
        await settle_files(
            transaction.connection, "dev", "accepted", tools.files.root, 1, takeover=True
        )
    (tools.files.root / "accepted.txt").write_bytes(b"accepted primary implementation")
    async with database.transaction() as transaction:
        await accept_main_files(transaction.connection, "dev", "accepted", tools.files.root)
    identifier = await dependency_baseline(tools, "baseline", ["accepted"])
    async with database.engine.connect() as connection:
        saved = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(file_snapshots.c.id == identifier)
        )
    from zeekagent.domain.file_snapshots import SnapshotBlob

    assert (
        store.read_file(SnapshotBlob.model_validate(saved["manifest"]), "accepted.txt")
        == b"accepted primary implementation"
    )
    (tools.files.root / "accepted.txt").write_bytes(b"unaccepted primary change")
    with pytest.raises(ServiceError, match="changed after its task settled"):
        await dependency_baseline(tools, "baseline", ["accepted"])


@pytest.mark.parametrize("arguments", [{}, {"path": None}, {"path": 42}])
async def test_malformed_write_path_returns_a_tool_error_instead_of_crashing_the_run(
    database,
    tmp_path,
    arguments,
):
    tools = SimpleNamespace(
        run=SimpleNamespace(id="test-run", generation=1),
        configuration=SimpleNamespace(
            workflow_parent=False,
            execution_scope_id=None,
            task_binding=None,
            task_scope_required=True,
            parent_agent_binding=None,
            development_id="dev",
            delegation_task_id=None,
            delegation_epoch=None,
        ),
        files=ReadOnlyFiles(tmp_path),
        journal=SimpleNamespace(database=database),
        external_writes=SimpleNamespace(handles=lambda name, args: False),
        observer=SimpleNamespace(invocation_id="main"),
    )
    with pytest.raises(ServiceError, match="file path"):
        await authorize_task_tool(tools, "write_file", arguments)


@pytest.mark.parametrize(
    "status,epoch,invocation",
    [
        ("cancelled", 1, "inv"),
        ("running", 2, "inv"),
        ("running", 1, "replacement"),
    ],
)
async def test_validation_stops_when_task_is_cancelled_or_replaced(
    execution, status, epoch, invocation
):
    runs, _, session_id, *_ = execution
    database = runs.database
    run = await accept(runs, session_id)
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            insert(agent_tasks).values(
                id="task",
                development_id="dev",
                run_id=run.id,
                logical_key="start",
                revision=1,
                snapshot_json={
                    "status": status,
                    "execution_epoch": epoch,
                    "invocation_id": invocation,
                    "run_id": run.id,
                    "generation": 1,
                },
            )
        )
    tools = SimpleNamespace(
        configuration=SimpleNamespace(
            workflow_parent=False,
            execution_scope_id=None,
            task_binding=None,
            task_scope_required=True,
            parent_agent_binding=object(),
            delegation_task_id="task",
            delegation_epoch=1,
            development_id="dev",
        ),
        journal=SimpleNamespace(database=database),
        observer=SimpleNamespace(invocation_id="inv"),
        run=SimpleNamespace(id=run.id, generation=1),
        files=None,
    )
    with pytest.raises(ServiceError, match="no longer active"):
        await authorize_task_tool(tools, "run_validation", {"command": "validate"})


async def test_main_rejects_workflows_outside_the_frozen_catalog():
    configuration = SimpleNamespace(task_scope_required=True, limits={}, workflow_tools=[])
    workflow = WorkflowTools(None, SimpleNamespace(configuration=configuration), None)
    with pytest.raises(ServiceError, match="frozen catalog"):
        await workflow.execute(
            FileMutationCall("workflow"), {"workflow_id": "selected", "input": {}}
        )


def test_main_advertises_workflow_with_runtime_scope_checks():
    configuration = SimpleNamespace(task_scope_required=True, parent_agent_binding=None)
    assert advertised_task_tool(configuration, "run_workflow")
    assert advertised_task_tool(configuration, "read_file")
