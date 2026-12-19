"""Native shell tools require a durable decision and keep processes attached to their run."""

import asyncio
import json
import shlex
import sys
from pathlib import Path

import httpx2
import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, tool_stream, workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.approvals import (
    ApprovalService,
)
from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.domain.agents import AgentCreate
from zeekagent.domain.approvals import ApprovalDecision
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunCancel


def python_command(code):
    if sys.platform == "win32":
        return "& '" + sys.executable.replace("'", "''") + "' -c '" + code.replace("'", "''") + "'"
    return shlex.join([sys.executable, "-c", code])


async def reviewed_command(execution, tmp_path, *, background=False, code=None):
    runs, driver, *_ = execution
    await MemoryService(runs.database, driver.connections.store).initialize()
    session = await workspace_session(execution, tmp_path / "project")
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "zeekagent",
                    "type": "main",
                    "extends": "builtin",
                    "permission": "full",
                },
            }
        ),
        "native-build",
    )
    command = python_command(
        code
        or 'from pathlib import Path; Path("generated.txt").write_text("from-shell"); '
        'print("native-output")'
    )
    requests = install_transport(
        execution,
        [
            (
                "run_shell",
                {
                    "command": command,
                    "background": background,
                    "sandbox_permissions": "require_escalated",
                    "justification": "Exercise the reviewed host-command workflow.",
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("first"))
    current = await runs.get(run.id)
    assert current.status == "waiting_approval", requests[-1]["messages"]
    service = ApprovalService(runs.database)
    service.on_resolution = RunContinuationService(runs, driver.connections.saver).queue_approval
    page = await service.list(
        run_id=run.id, job_id=None, status=None, limit=50, cursor=None, snapshot_cursor=None
    )
    (approval,) = page.items
    assert approval.high_risk
    assert approval.normalized_action["arguments"]["command"] == command
    assert len(requests) == 1
    return session, current, service, approval, requests


async def admit_review(execution, decision):
    from zeekagent.adapters.engines.langgraph.agent.api.run_continuations import prepare_review
    from zeekagent.adapters.storage.api.jobs import JobService

    runs, driver, *_ = execution
    assert decision["resume_queued"] is False
    jobs = JobService(runs.database)
    lease = await jobs.claim_next({"approval_continuation"})
    assert lease is not None and lease.job.id == decision["approval"]["continuation_job_id"]
    receipt = await prepare_review(RunContinuationService(runs, driver.connections.saver), lease)
    assert receipt.approval_id == decision["approval"]["id"]
    await jobs.finish(lease, "succeeded", result=receipt)


async def approve(execution, service, approval, decision="approve"):
    response = await service.decide(
        approval.id,
        ApprovalDecision(
            expected_version=approval.request_version,
            decision=decision,
            action_digest=approval.action_digest,
        ),
        approval.version,
        "decision",
    )
    await admit_review(execution, response.body)


@pytest.mark.parametrize("background", [False, True])
async def test_approved_shell_writes_workspace_and_finishes_before_run_completion(
    execution, tmp_path, background
):
    runs, driver, *_ = execution
    session, run, service, approval, requests = await reviewed_command(
        execution, tmp_path, background=background
    )
    copy, _, _ = await services(execution, session)
    assert not (Path(copy.root_path) / "generated.txt").exists()
    await approve(execution, service, approval)
    await driver.execute(await runs.claim("resumed"))
    final = await runs.get(run.id)
    assert final.status == "succeeded", final
    assert (Path(copy.root_path) / "generated.txt").read_text() == "from-shell"
    assert (tmp_path / "project" / "generated.txt").read_text() == "from-shell"
    page = await driver.processes.list_run(run.id, limit=50, cursor=None, snapshot_cursor=None)
    assert len(page.items) == 1
    process = page.items[0]
    assert process["status"] == "exited"
    assert process["exit_code"] == 0
    artifact, data = await driver.processes.artifacts.content(process["stdout_artifact_id"])
    assert data.strip() == b"native-output"
    (operation,) = await effect_rows(runs, run.id)
    assert operation["status"] == "succeeded"
    assert operation["result"]["before_snapshot_id"] != operation["result"]["after_snapshot_id"]
    assert len(requests) == 2
    tool = next(message for message in requests[-1]["messages"] if message["role"] == "tool")
    assert json.loads(tool["content"])["process_id"] == process["id"]
    if not background:
        assert json.loads(tool["content"])["stdout"].strip() == "native-output"
    assert not driver.processes.active


async def test_rejecting_shell_does_not_create_a_process(execution, tmp_path):
    runs, driver, *_ = execution
    _, run, service, approval, _ = await reviewed_command(execution, tmp_path)
    await approve(execution, service, approval, "reject")
    await driver.execute(await runs.claim("resumed"))
    assert (await runs.get(run.id)).status == "succeeded"
    page = await driver.processes.list_run(run.id, limit=50, cursor=None, snapshot_cursor=None)
    assert page.items == []


async def test_editing_shell_requires_new_review_and_only_runs_the_edited_command(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session, run, service, approval, _ = await reviewed_command(execution, tmp_path)
    assert "edit" in approval.allowed_decisions
    command = python_command(
        'from pathlib import Path; Path("edited.txt").write_text("edited-shell")'
    )
    edited = await service.decide(
        approval.id,
        ApprovalDecision(
            expected_version=approval.request_version,
            decision="edit",
            action_digest=approval.action_digest,
            edited_args={"command": command, "background": False},
        ),
        approval.version,
        "edit-shell",
    )
    await admit_review(execution, edited.body)
    await driver.execute(await runs.claim("edited"))
    current = await runs.get(run.id)
    assert current.status == "waiting_approval"
    next_approval = await service.get(current.pending_approval_ids[0])
    assert next_approval.request_version == 2 and next_approval.high_risk is True
    assert next_approval.edited_from_approval_id == approval.id
    await approve(execution, service, next_approval)
    await driver.execute(await runs.claim("approved-edit"))
    assert (await runs.get(run.id)).status == "succeeded"
    copy, _, _ = await services(execution, session)
    assert (Path(copy.root_path) / "edited.txt").read_text() == "edited-shell"
    assert not (Path(copy.root_path) / "generated.txt").exists()
    processes = await driver.processes.list_run(run.id, limit=50, cursor=None, snapshot_cursor=None)
    assert len(processes.items) == 1
    assert (await effect_rows(runs, run.id))[0]["status"] == "not_started"


async def test_cancel_run_stops_background_process_before_releasing_session(execution, tmp_path):
    runs, driver, *_ = execution
    _, run, service, approval, _ = await reviewed_command(
        execution,
        tmp_path,
        background=True,
        code='import time; print("ready",flush=True); time.sleep(20)',
    )
    await approve(execution, service, approval)
    execution_task = asyncio.create_task(driver.execute(await runs.claim("resumed")))
    for _ in range(200):
        page = await driver.processes.list_run(run.id, limit=50, cursor=None, snapshot_cursor=None)
        if page.items and page.items[0]["status"] == "running":
            break
        await asyncio.sleep(0.03)
    assert page.items[0]["status"] == "running"
    for retry in range(10):
        current = await runs.get(run.id)
        try:
            await runs.cancel(
                run.id,
                RunCancel(expected_generation=current.generation, expected_version=current.version),
                current.version,
                f"cancel-{retry}",
            )
            break
        except ServiceError as error:
            if error.code != ErrorCode.VERSION_CONFLICT:
                raise
    else:
        pytest.fail("Run cancellation kept conflicting with concurrent progress updates.")
    await asyncio.wait_for(execution_task, 10)
    assert (await runs.get(run.id)).status == "cancelled"
    process = await driver.processes.get(page.items[0]["id"])
    assert process.status == "exited"
    assert process.termination_reason == "cancelled"
    assert not driver.processes.active


async def test_background_shell_reserves_copy_without_failing_the_run_on_competing_write(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session, run, service, approval, requests = await reviewed_command(
        execution,
        tmp_path,
        background=True,
        code="import time; time.sleep(2)",
    )
    credentials = driver.factory_builder(driver.policy.authorize).credentials

    def respond(request):
        requests.append(json.loads(request.content))
        content = (
            tool_stream([("write_file", {"path": "competing.txt", "content": "bad"})])
            if len(requests) == 2
            else chat_stream()
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        credentials, authorize, transport=httpx2.MockTransport(respond)
    )
    await approve(execution, service, approval)
    await driver.execute(await runs.claim("resumed"))
    assert (await runs.get(run.id)).status == "succeeded"
    copy, *_ = await services(execution, session)
    assert not (Path(copy.root_path) / "competing.txt").exists()
    assert any(
        "process is still using this workspace" in message.get("content", "")
        for message in requests[-1]["messages"]
        if message["role"] == "tool"
    )
