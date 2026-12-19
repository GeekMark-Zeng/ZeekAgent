"""Accepted child process evidence remains tied to its task execution and exact inputs."""

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import insert, select, update

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_validation_reuse import validation_run
from tests.runtime.test_verification_graph import report
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    validate_receipts,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import VerificationCheck, VerificationReport


async def test_child_validation_records_service_owned_task_identity(
    execution, tmp_path, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as module
    from tests.integration.test_models import chat_stream
    from tests.runtime.background_runs import finish_background_run
    from tests.runtime.test_delegation import transport
    from tests.runtime.test_file_tools import tool_stream, workspace_session
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
        PipelineSnapshots,
    )
    from zeekagent.adapters.processes.internal.integrations.native_process import (
        ProcessResult,
    )

    runs, driver, *_ = execution
    driver.settings.working_copies.include = ["file.txt"]
    session = await workspace_session(execution, tmp_path / "project")
    run = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, run.development_id)
    captured = []
    original_execute = module.ValidationTools.execute

    async def observe(self, *args, **kwargs):
        captured.append(self.tools)
        return await original_execute(self, *args, **kwargs)

    class Executor:
        def __init__(self, root, data_dir, **kwargs):
            pass

        async def prepare_shell(self, argv, cwd, **kwargs):
            return argv

        async def run(self, argv, cwd, sink, **kwargs):
            data = (cwd / "file.txt").read_bytes()
            await sink("stdout", data)
            return ProcessResult(0, "completed", data, b"")

    monkeypatch.setattr(module.ValidationTools, "execute", observe)
    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner", request.command])
    child_calls = 0
    parent_calls = 0

    async def respond(payload):
        nonlocal child_calls, parent_calls
        if "Do not assume access to the parent conversation" in str(payload["messages"][0]):
            child_calls += 1
            if child_calls == 1:
                return tool_stream([("run_validation", {"command": "check"})])
            receipt = next(
                json.loads(item["content"])
                for item in reversed(payload["messages"])
                if item["role"] == "tool"
            )
            return json_stream(
                {
                    **report(dependencies=["file.txt"]),
                    "process_ids": [receipt["process_id"]],
                }
            )
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Check the fixed input.",
                            "acceptance_criteria": ["Inspect the actual file content."],
                            "title": "tester",
                            "purpose": "verification",
                        },
                    )
                ]
            )
        task = (await repository.list())[0]
        if task.status == "succeeded":
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        if task.status != "accepted":
            return tool_stream(
                [
                    (
                        "wait_agent_tasks",
                        {
                            "after_cursor": (await repository.events(0))["cursor"],
                            "timeout_seconds": 1,
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    await driver.execute(await runs.claim("child-validation"))
    await finish_background_run(runs, driver, run.id)
    assert (await runs.get(run.id)).status == "succeeded"
    (child,) = captured
    task = (await repository.list())[0]
    assert task.status == "accepted"
    async with runs.database.engine.connect() as connection:
        operation = await connection.scalar(select(operations.c.snapshot_json))
        main_id = await connection.scalar(
            select(invocations.c.parent_id).where(invocations.c.id == task.invocation_id)
        )
    assert operation["normalized_action"]["delegation_task_id"] == task.id
    assert operation["normalized_action"]["delegation_epoch"] == task.execution_epoch
    parent = SimpleNamespace(
        configuration=await runs.configuration(run.id),
        run=run,
        copy=child.copy,
        journal=child.journal,
        processes=child.processes,
        observer=SimpleNamespace(invocation_id=main_id),
    )
    snapshot = await PipelineSnapshots(child).capture()
    assert snapshot is not None
    candidates = await reusable_processes(parent, snapshot)
    assert len(candidates) == 1
    assert next(iter(candidates.values()))["stdout"] == "copy content"


async def accepted_child(execution, tmp_path, monkeypatch, *, defect=None):
    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    repository = AgentTaskRepository(parent.journal.database, parent.configuration.development_id)
    task = await repository.create(
        "implementation",
        AgentTaskContract(
            task="Implement controls.",
            acceptance_criteria=["Controls work."],
            title="Focused task",
            purpose="analysis",
        ),
        parent.run.id,
        parent.run.generation,
        baseline_snapshot_id=snapshot["snapshot_id"],
    )
    child_id = "invocation-child"
    async with parent.journal.database.transaction() as transaction:
        source = (
            (
                await transaction.connection.execute(
                    select(invocations).where(invocations.c.id == parent.observer.invocation_id)
                )
            )
            .mappings()
            .one()
        )
        await transaction.connection.execute(
            insert(invocations).values(
                **{
                    **dict(source),
                    "id": child_id,
                    "parent_id": parent.observer.invocation_id,
                    "ordinal": source["ordinal"] + 1,
                    "execution_key": "agent-task:" + str(parent.run.generation) + ":" + task.id,
                    "snapshot_json": {
                        **source["snapshot_json"],
                        "id": child_id,
                        "kind": "subagent",
                        "parent_id": parent.observer.invocation_id,
                        "agent_ref": "developer",
                    },
                }
            )
        )
    task = await repository.change(
        task.id,
        task.revision,
        status="succeeded" if defect == "unaccepted" else "accepted",
        invocation_id=child_id,
        execution_epoch=2 if defect == "epoch" else 1,
    )
    async with parent.journal.database.transaction() as transaction:
        process = dict(await transaction.connection.scalar(select(processes.c.snapshot_json)))
        operation = dict(
            await transaction.connection.scalar(
                select(operations.c.snapshot_json).where(operations.c.id == process["operation_id"])
            )
        )
        process["invocation_id"] = child_id
        operation["invocation_id"] = "wrong-invocation" if defect == "operation" else child_id
        operation["normalized_action"] = {
            **operation["normalized_action"],
            "delegation_task_id": task.id,
            "delegation_epoch": 1,
            "capture_config_digest": content_digest(
                {
                    "task_id": task.id,
                    "baseline_snapshot_id": task.baseline_snapshot_id,
                    "view": "stable_baseline_and_owned_files",
                }
            ),
        }
        if defect == "generation":
            process["generation"] += 1
        if defect == "snapshot":
            operation["normalized_action"]["snapshot_digest"] = "sha256:" + "0" * 64
        if defect == "capture":
            operation["normalized_action"]["verification_capture_config_digest"] = "other-capture"
        if defect == "scope":
            operation["normalized_action"]["capture_config_digest"] = "other-scope"
        if defect == "failed":
            process["exit_code"] = 1
        await transaction.connection.execute(
            update(processes).where(processes.c.id == process["id"]).values(snapshot_json=process)
        )
        await transaction.connection.execute(
            update(operations)
            .where(operations.c.id == operation["id"])
            .values(snapshot_json=operation)
        )
    return parent, snapshot, process["id"], repository, task


async def test_accepted_child_receipt_is_reusable_without_repeating_its_command(
    execution, tmp_path, monkeypatch
):
    parent, snapshot, identifier, _, _ = await accepted_child(execution, tmp_path, monkeypatch)
    candidates = await reusable_processes(parent, snapshot)
    assert list(candidates) == [identifier]
    assert candidates[identifier]["stdout"] == "copy content"
    assert candidates[identifier]["delegation_epoch"] == 1
    checked, evidence = await validate_receipts(
        parent.journal.database,
        VerificationReport.model_validate({**report(), "process_ids": [identifier]}),
        VerificationCheck(name="tests", stage="test", instructions="Check.", requires_process=True),
        run_id=parent.run.id,
        generation=parent.run.generation,
        invocation_id="independent-verifier",
        reusable_process_ids=frozenset(candidates),
        expected_snapshot_digest=snapshot["digest"],
        expected_capture_config_digest=snapshot["capture_config_digest"],
    )
    assert checked.status == "passed"
    assert evidence[0]["process_id"] == identifier


@pytest.mark.parametrize(
    "defect",
    ["unaccepted", "epoch", "operation", "generation", "snapshot", "capture", "scope", "failed"],
)
async def test_child_evidence_rejects_unproven_identity_or_changed_inputs(
    execution, tmp_path, monkeypatch, defect
):
    parent, snapshot, _, _, _ = await accepted_child(
        execution, tmp_path, monkeypatch, defect=defect
    )
    assert await reusable_processes(parent, snapshot) == {}


async def test_resuming_child_revokes_a_previously_offered_receipt(
    execution, tmp_path, monkeypatch
):
    parent, snapshot, identifier, repository, task = await accepted_child(
        execution, tmp_path, monkeypatch
    )
    candidates = await reusable_processes(parent, snapshot)
    assert identifier in candidates
    await repository.change(task.id, task.revision, status="running", execution_epoch=2)
    checked, evidence = await validate_receipts(
        parent.journal.database,
        VerificationReport.model_validate({**report(), "process_ids": [identifier]}),
        VerificationCheck(name="tests", stage="test", instructions="Check."),
        run_id=parent.run.id,
        generation=parent.run.generation,
        invocation_id="independent-verifier",
        reusable_process_ids=frozenset(candidates),
        expected_snapshot_digest=snapshot["digest"],
        expected_capture_config_digest=snapshot["capture_config_digest"],
    )
    assert checked.status == "blocked"
    assert evidence == []


@pytest.mark.parametrize("same_development", [True, False])
async def test_completed_child_receipt_stays_with_its_development(
    execution, tmp_path, monkeypatch, same_development
):
    original, snapshot, identifier, _, _ = await accepted_child(execution, tmp_path, monkeypatch)
    runs = execution[0]
    next_run = await accept(
        runs,
        original.run.session_id,
        key="follow-up",
        development_action="continue" if same_development else "new",
        development_id=original.configuration.development_id if same_development else None,
    )
    parent = SimpleNamespace(
        configuration=await runs.configuration(next_run.id),
        run=next_run,
        copy=original.copy,
        journal=original.journal,
        processes=original.processes,
        observer=SimpleNamespace(invocation_id="next-main"),
    )
    candidates = await reusable_processes(parent, snapshot)
    assert (identifier in candidates) is same_development
