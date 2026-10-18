"""Waiting native questions and reviews transfer through the public handoff API."""

from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_shell_tools import python_command
from zeekagent.api.mode_handoffs import router
from zeekagent.application.approvals import ApprovalService
from zeekagent.application.memories import MemoryService
from zeekagent.application.mode_handoffs import ModeSwitchService
from zeekagent.application.run_collections import RunCollectionService
from zeekagent.domain.approvals import ApprovalDecision
from zeekagent.domain.runs import RunInputCreate


@pytest.mark.parametrize("kind", ["question", "approval"])
async def test_waiting_native_intent_changes_mode_before_user_decision_and_resumes_once(
    execution,
    tmp_path,
    kind,
):
    runs, driver, *_ = execution
    await MemoryService(runs.database, driver.connections.store).initialize()
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    call_count = 0
    command = {
        "command": python_command(
            'from pathlib import Path; Path("approved.txt").write_text("one execution")'
        ),
        "sandbox_permissions": "require_escalated",
        "justification": "Run this exact command after review.",
    }

    async def respond(payload):
        nonlocal call_count
        from tests.runtime.test_intent_pipeline import decision, json_stream

        if "task_constraint" in str(payload.get("response_format", {})):
            return json_stream(decision("question"))
        call_count += 1
        if call_count == 1:
            return tool_stream(
                [("ask_user", {"prompt": "Which option?", "options": ["One", "Two"]})]
                if kind == "question"
                else [("run_shell", command)]
            )
        if kind == "approval" and call_count == 2:
            assert "approved" in str(payload["messages"])
            return tool_stream([("run_shell", command)])
        if kind == "question":
            assert "Use option One" in str(payload["messages"])
        return chat_stream()

    transport(execution, respond)
    source = await accept(runs, session)
    await driver.execute(await runs.claim("source"))
    source = await runs.get(source.id)
    expected = "waiting_input" if kind == "question" else "waiting_approval"
    assert source.status == expected
    collections = RunCollectionService(runs.database)
    reviews = ApprovalService(runs.database)
    source_questions = await collections.page(
        source.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    app = FastAPI()
    app.state.mode_switches = service
    app.include_router(router)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/v1/runs/{source.id}/switch-mode",
            json={
                "expected_version": source.version,
                "expected_generation": source.generation,
                "target_mode": "deepbuild",
            },
            headers={"If-Match": f'"{source.version}"', "Idempotency-Key": "switch"},
        )
        assert response.status_code == 202, response.text
        await service.advance(source.id)
        switched = (await client.get(f"/api/v1/runs/{source.id}/mode-switch")).json()
    assert switched["status"] == "completed"
    target = await runs.get(switched["target_run_id"])
    assert target.status == expected and target.mode == "deepbuild"
    assert target.development_id == source.development_id
    assert (await runs.get(source.id)).status == "cancelled"
    assert await runs.claim("not-yet-authorized") is None
    copy, *_ = await services(execution, session)
    assert not (Path(copy.root_path) / "approved.txt").exists()
    if kind == "question":
        questions = await collections.page(
            target.id, "questions", limit=50, cursor=None, snapshot_cursor=None
        )
        assert questions.items[0]["id"] == source_questions.items[0]["id"]
        await driver.inputs.submit(
            target.id,
            RunInputCreate(
                kind="answer",
                question_id=questions.items[0]["id"],
                expected_generation=target.generation,
                input={"content_blocks": [{"type": "text", "text": "Use option One"}]},
            ),
            target.version,
            "answer",
        )
    else:
        approval = await reviews.get(target.pending_approval_ids[0])
        await reviews.decide(
            approval.id,
            ApprovalDecision(
                expected_version=approval.request_version,
                action_digest=approval.action_digest,
                decision="approve",
            ),
            approval.version,
            "approve",
        )
    await service.advance(source.id)
    await driver.execute(await runs.claim("continued"))
    final = await runs.get(target.id)
    assert final.status == "succeeded", [
        phase.model_dump() for phase in final.phases if phase.status == "failed"
    ]
    assert call_count == (2 if kind == "question" else 3)
    if kind == "approval":
        assert (Path(copy.root_path) / "approved.txt").read_text() == "one execution"
        processes = await driver.processes.list_run(
            target.id, limit=50, cursor=None, snapshot_cursor=None
        )
        assert len(processes.items) == 1
