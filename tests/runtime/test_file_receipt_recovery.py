"""Reconciled file effects resume natively without fabricating missing file boundaries."""

import copy
import json
from pathlib import Path

import pytest
from sqlalchemy import select

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, workspace_session
from tests.runtime.test_run_continuation import continuation
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationService,
)
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.adapters.filesystem.internal.integrations.file_writes import FileWrites
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.forks import ForkCreate, ForkPreviewCreate
from zeekagent.domain.operations import OperationResolution
from zeekagent.service.internal.application.fork_previews import ForkPreviewService
from zeekagent.service.internal.application.forks import ForkService


@pytest.mark.parametrize("kind", ["write_file", "edit_file", "delete_file", "delete_directory"])
@pytest.mark.parametrize("snapshot_lost", [False, True])
async def test_file_reconciliation_preserves_later_edits_and_records_only_real_snapshots(
    execution, tmp_path, monkeypatch, kind, snapshot_lost
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    working_copy, copies, jobs = await services(execution, session)
    root = Path(working_copy.root_path)
    args = {"path": "new.txt", "content": "expected"}
    if kind in {"edit_file", "delete_file"}:
        args = {"path": "file.txt", "expected_digest": content_digest(b"copy content")}
        if kind == "edit_file":
            args["edits"] = [{"old_text": "copy", "new_text": "expected"}]
    elif kind == "delete_directory":
        (root / "removed").mkdir()
        (root / "removed/data.txt").write_text("remove once")
        args = {"path": "removed"}
    requests = install_transport(execution, [(kind, args)])
    published, saved, effects = {}, [], []
    publish, record, apply = (
        FileMutationService.publish,
        OperationService.record_result,
        FileWrites.apply,
    )

    async def lose_snapshot(self, working_copy, operation, identifier, tree, manifest):
        side = (
            "before" if identifier == operation.normalized_action["before_snapshot_id"] else "after"
        )
        if snapshot_lost and side == "after":
            raise OSError("The effect completed but its snapshot was not published.")
        result = await publish(self, working_copy, operation, identifier, tree, manifest)
        published[side] = result
        return result

    async def lose_receipt(self, lease, status, result):
        if status == "succeeded" and lease.operation.normalized_action.get("tool") == kind:
            saved.append(copy.deepcopy(result))
            raise OSError("The complete receipt was not saved.")
        return await record(self, lease, status, result)

    def count_effect(self, prepared, control):
        effects.append(prepared.path)
        return apply(self, prepared, control)

    monkeypatch.setattr(FileMutationService, "publish", lose_snapshot)
    monkeypatch.setattr(OperationService, "record_result", lose_receipt)
    monkeypatch.setattr(FileWrites, "apply", count_effect)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("first"))
    assert (await runs.get(run.id)).status == "recovery_required"
    (operation,) = await effect_rows(runs, run.id)
    assert operation["status"] == "unknown" and effects == [args["path"]]
    monkeypatch.setattr(FileMutationService, "publish", publish)
    monkeypatch.setattr(OperationService, "record_result", record)
    if snapshot_lost:
        action = operation["normalized_action"]
        target = next(item for item in action["changes"] if item["path"] == args["path"])
        result = {
            "path": args["path"],
            "operation_id": operation["id"],
            "status": "succeeded",
            "digest": target["after_state"]["digest"] if target["after_state"] else None,
            "snapshot_status": "unavailable",
            "before_snapshot_id": action["before_snapshot_id"],
            "before_manifest_artifact_id": published["before"][0],
            "before_file_artifact_id": published["before"][1],
            "after_snapshot_id": None,
            "after_manifest_artifact_id": None,
            "after_file_artifact_id": None,
        }
        if kind == "delete_directory":
            result.update(
                before_tree_digest=action["tree_digest"], deleted_entries=len(action["changes"])
            )
    else:
        result = saved[0]
    evidence = await copies.artifacts.upload(
        b"Verified the completed effect and recorded the snapshot gap.",
        "text/plain",
        ArtifactUploadMetadata(purpose="evidence"),
        "evidence",
    )
    operations = OperationService(runs.database, copies.artifacts)
    resolved = await operations.resolve(
        operation["id"],
        OperationResolution(
            expected_version=operation["version"],
            action_digest=operation["action_digest"],
            outcome="confirmed_succeeded",
            result=result,
            evidence_artifact_ids=[evidence.body["id"]],
            note="Verified the effect; unavailable snapshot sides are explicitly identified.",
        ),
        operation["version"],
        "resolve",
    )
    assert resolved.body["result"] == result
    path = root / args["path"]
    if kind == "delete_directory":
        path.mkdir()
        path /= "recreated.txt"
    path.write_text("later edit")
    current = await runs.get(run.id)
    await RunContinuationService(runs, driver.connections.saver).resume(
        current.id, continuation(current), current.version, "resume"
    )
    await driver.execute(await runs.claim("continued"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert path.read_text() == "later edit" and effects == [args["path"]]
    tool = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert json.loads(tool["content"]) == result
    async with runs.database.engine.connect() as connection:
        retained = await connection.scalar(
            select(file_snapshots.c.id).where(
                file_snapshots.c.id == operation["normalized_action"]["after_snapshot_id"]
            )
        )
    assert (retained is None) is snapshot_lost
    if kind == "write_file" and snapshot_lost:
        messages = await HistoryService(runs.database).list_messages(
            session, role="assistant", limit=50, cursor=None, snapshot_cursor=None
        )
        message = messages.items[-1]
        preview = await ForkPreviewService(
            runs.database, copies.artifacts, driver.settings.forks
        ).create(
            session,
            ForkPreviewCreate(
                message_id=message["id"], expected_message_version=message["version"]
            ),
            "preview",
        )
        assert preview.body["file_snapshot_ref"] is not None
        forks = ForkService(
            runs.database, jobs, copies, AgentService(runs.database, driver.settings)
        )
        await forks.create(
            session,
            ForkCreate(
                preview_id=preview.body["id"],
                history_prefix_hash=preview.body["history_prefix_hash"],
            ),
            "fork",
        )
        lease = await jobs.claim_next({"fork"})
        child_result = await forks.execute(lease)
        await jobs.finish(lease, "succeeded", result=child_result)
        child = await copies.get(child_result.working_copy_id)
        assert (Path(child.root_path) / "new.txt").read_text() == "later edit"
