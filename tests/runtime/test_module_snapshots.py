"""Module evidence contains only declared, immutable inputs and authoritative deliveries."""

import asyncio
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from tests.runtime.test_command_snapshots import command_tools as command_tools
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_snapshots import (
    capture_delivery,
    compose_scope_snapshot,
    project_snapshot,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.runtime.execution.internal.runtime.task_read_view import (
    TaskReadView,
)
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.adapters.storage.internal.application.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.internal.persistence.file_ownership import records
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.serialization import new_id, utc_now


@pytest.fixture
def module_tools(command_tools, monkeypatch, tmp_path):
    tools = command_tools
    tools.file_lock = asyncio.Lock()
    tools.read_view_lock = asyncio.Lock()
    tools.read_view = None
    tools.resolver = SimpleNamespace(
        documents=AsyncMock(return_value=(None, SimpleNamespace(settings={})))
    )
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tools


async def saved_snapshot(tools, files):
    store = tools.mutations.writes.store
    directories = {
        "/".join(path.split("/")[:index])
        for path in files
        for index in range(1, len(path.split("/")))
    }
    reference = store.publish(
        [store.put_file(path, value) for path, value in files.items()], directories=directories
    )
    copy = await tools.copy()
    identifier = new_id("snapshot")
    async with tools.journal.database.transaction() as transaction:
        await publish_snapshot(
            transaction,
            identifier=identifier,
            workspace_id=copy.workspace_id,
            session_id=copy.session_id,
            job_id=None,
            reference=reference,
            manifest=store.verify(reference),
            captured_at=utc_now(),
            owner_kind="development",
            owner_id=tools.configuration.development_id,
        )
    return {"snapshot_id": identifier, "digest": reference.digest, "capture_config_digest": "old"}


async def snapshot_contents(tools, snapshot):
    manifest = await PipelineSnapshots(tools).manifest(snapshot)
    store = tools.mutations.writes.store
    return {file.path: store.blobs.read(file.digest, file.byte_length) for file in manifest.files}


async def test_projection_excludes_undeclared_files_and_retains_explicit_absences(module_tools):
    tools = module_tools
    source = await saved_snapshot(tools, {"src/a.py": b"a = 1", "secret.txt": b"not an input"})
    result = await project_snapshot(tools, source, ["src/a.py", "src/missing.py"])
    assert await snapshot_contents(tools, result) == {"src/a.py": b"a = 1"}
    assert result["input_paths"] == ["src/a.py", "src/missing.py"]
    assert result["file_digests"]["src/missing.py"] is None
    assert result["file_digests"]["src/a.py"].startswith("sha256:")
    _, policy = await PipelineSnapshots(tools).capture_configuration(
        (await tools.copy()).workspace_id
    )
    assert result["capture_config_digest"] == policy
    async with tools.journal.database.engine.connect() as connection:
        pin = await connection.scalar(
            select(retention_pins.c.target_id).where(
                retention_pins.c.target_id == result["snapshot_id"],
                retention_pins.c.owner_kind == "development",
                retention_pins.c.owner_id == tools.configuration.development_id,
            )
        )
    assert pin == result["snapshot_id"]


async def test_identical_closed_inputs_reuse_identity_without_live_workspace_reads(module_tools):
    tools = module_tools
    source = await saved_snapshot(tools, {"main.txt": b"frozen", "ignored.txt": b"first"})
    result = await project_snapshot(tools, source, ["main.txt", "absent.txt"])
    (tools.files.root / "main.txt").write_bytes(b"later live change")
    (tools.files.root / "absent.txt").write_bytes(b"later addition")
    other = await saved_snapshot(tools, {"main.txt": b"frozen", "ignored.txt": b"second"})
    assert await project_snapshot(tools, other, ["absent.txt", "main.txt"]) == result
    changed = await saved_snapshot(tools, {"main.txt": b"frozen", "absent.txt": b"addition"})
    assert (await project_snapshot(tools, changed, result["input_paths"]))["digest"] != result[
        "digest"
    ]


async def test_projected_snapshot_cannot_invent_absence_for_an_omitted_input(module_tools):
    source = await saved_snapshot(module_tools, {"a.py": b"a", "b.py": b"b"})
    narrow = await project_snapshot(module_tools, source, ["a.py"])
    with pytest.raises(ServiceError, match="declared"):
        await project_snapshot(module_tools, narrow, ["b.py"])


@pytest.mark.parametrize("paths", [["a.py", "A.py"], ["../a.py"], ["src/*"], ["a.py."]])
async def test_projection_rejects_unsafe_or_aliased_file_declarations(module_tools, paths):
    source = await saved_snapshot(module_tools, {"a.py": b"a"})
    with pytest.raises(ServiceError):
        await project_snapshot(module_tools, source, paths)


@pytest.mark.parametrize("path", ["src", "SRC/a.py"])
async def test_projection_rejects_directories_and_source_case_aliases(module_tools, path):
    source = await saved_snapshot(module_tools, {"src/a.py": b"a"})
    with pytest.raises(ServiceError):
        await project_snapshot(module_tools, source, [path])


async def test_composition_uses_owner_versions_and_deletions_without_live_sibling_content(
    module_tools,
):
    tools = module_tools
    baseline = await saved_snapshot(
        tools, {"a.py": b"old a", "b.py": b"old b", "removed.py": b"old", "config": b"stable"}
    )
    first = await project_snapshot(
        tools,
        await saved_snapshot(tools, {"a.py": b"new a", "b.py": b"stale b"}),
        ["a.py", "b.py", "removed.py"],
    )
    second = await project_snapshot(
        tools,
        await saved_snapshot(tools, {"a.py": b"stale a", "b.py": b"new b"}),
        ["a.py", "b.py"],
    )
    result = await compose_scope_snapshot(
        tools,
        baseline,
        [(first, ["a.py", "removed.py"]), (second, ["b.py"])],
        ["a.py", "b.py", "removed.py", "config"],
    )
    assert await snapshot_contents(tools, result) == {
        "a.py": b"new a",
        "b.py": b"new b",
        "config": b"stable",
    }
    assert result["file_digests"]["removed.py"] is None


async def test_composition_rejects_conflicting_authoritative_versions(module_tools):
    baseline = await saved_snapshot(module_tools, {"shared.py": b"old"})
    left = await saved_snapshot(module_tools, {"shared.py": b"one"})
    right = await saved_snapshot(module_tools, {"shared.py": b"two"})
    with pytest.raises(ServiceError, match="conflicting"):
        await compose_scope_snapshot(
            module_tools, baseline, [(left, ["shared.py"]), (right, ["shared.py"])], ["shared.py"]
        )


async def test_composition_reuses_identical_shared_versions(module_tools):
    baseline = await saved_snapshot(module_tools, {"shared.py": b"old"})
    delivered = await saved_snapshot(module_tools, {"shared.py": b"new"})
    result = await compose_scope_snapshot(
        module_tools,
        baseline,
        [(delivered, ["shared.py"]), (delivered, ["shared.py"])],
        ["shared.py"],
    )
    assert await snapshot_contents(module_tools, result) == {"shared.py": b"new"}


async def test_composition_rejects_aliases_between_baseline_and_delivery(module_tools):
    baseline = await saved_snapshot(module_tools, {"Shared.py": b"old"})
    delivered = await saved_snapshot(module_tools, {"shared.py": b"new"})
    with pytest.raises(ServiceError, match="alias"):
        await compose_scope_snapshot(
            module_tools, baseline, [(delivered, ["shared.py"])], ["shared.py"]
        )


@pytest.mark.parametrize("invalid", ["missing", "digest", "workspace"])
async def test_projection_rejects_missing_changed_or_cross_workspace_references(
    module_tools, invalid
):
    source = await saved_snapshot(module_tools, {"a.py": b"a"})
    if invalid == "missing":
        source["snapshot_id"] = "unavailable"
    elif invalid == "digest":
        source["digest"] = "sha256:" + "0" * 64
    else:
        (await module_tools.copy()).workspace_id = "different-workspace"
    with pytest.raises(ServiceError):
        await project_snapshot(module_tools, source, ["a.py"])


async def test_developer_delivery_freezes_owned_files_while_other_owners_keep_running(module_tools):
    tools = module_tools
    baseline = await saved_snapshot(
        tools, {"active.txt": b"old own", "unaccepted.txt": b"old sibling"}
    )
    manifest = await PipelineSnapshots(tools).manifest(baseline)
    tools.configuration.parent_agent_binding = object()
    tools.configuration.delegation_task_id = "active"
    tools.configuration.baseline_snapshot_id = baseline["snapshot_id"]
    tools.read_view = TaskReadView(
        tools.files, tools.mutations.writes.store, manifest, ["active.txt"], CaptureControl(30)
    )
    try:
        tools.read_view.files.target("active.txt").write_bytes(b"updated active")
        (tools.files.root / "unaccepted.txt").unlink()
        (tools.files.root / "unaccepted.txt").mkdir()
        async with tools.journal.database.engine.connect() as connection:
            before = await records(connection, tools.configuration.development_id, tools.files.root)
        result = await capture_delivery(tools, ["active.txt", "unaccepted.txt"])
        (tools.files.root / "active.txt").write_bytes(b"next module work")
        assert await snapshot_contents(tools, result) == {
            "active.txt": b"updated active",
            "unaccepted.txt": b"old sibling",
        }
        async with tools.journal.database.engine.connect() as connection:
            after = await records(connection, tools.configuration.development_id, tools.files.root)
        assert after == before
        assert next(row for row in after if row["task_id"] == "active")["active"]
    finally:
        tools.read_view.close()


async def test_main_delivery_cannot_claim_active_or_unaccepted_child_files(module_tools):
    with pytest.raises(ServiceError, match="unaccepted|active"):
        await capture_delivery(module_tools, ["active.txt"])
    result = await capture_delivery(module_tools, ["main.txt", "accepted.txt"])
    assert await snapshot_contents(module_tools, result) == {
        "main.txt": b"updated main",
        "accepted.txt": b"updated accepted",
    }
