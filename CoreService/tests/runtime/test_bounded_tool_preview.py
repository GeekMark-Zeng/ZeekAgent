"""Restored checkpoint previews preserve the paging envelope of already bounded tools."""

import json

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_artifacts import publish_context_artifact
from zeekagent.runtime.context_tool_middleware import ContextToolMiddleware
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.tool_previews import project_tool_previews


@pytest.mark.parametrize("tool", ["web_fetch", "read_file"])
async def test_old_checkpoint_preview_is_restored_from_its_owned_complete_artifact(execution, tool):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("preview")
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "preview")
    artifacts = ArtifactService(runs.database, driver.settings)
    original = ToolMessage(
        json.dumps(
            {"text": "x" * 2000, "path": "file.txt", "next_line": 101}
            if tool == "read_file"
            else {"text": "x" * 2000, "artifact_id": "web_body", "next_offset": 2000}
        ),
        tool_call_id="web",
        id="tool",
    )

    async def publish(message):
        artifact = await publish_context_artifact(
            artifacts, run, invocation.id, "legacy-preview", message.content.encode(), "tool_output"
        )
        return artifact.id

    projected, _ = await project_tool_previews([original], max_chars=100, publish=publish)
    request = ModelRequest(
        model=FakeListChatModel(responses=["done"]),
        messages=[
            AIMessage(content="", tool_calls=[{"name": tool, "id": "web", "args": {}}]),
            *projected,
        ],
    )
    observed = []

    async def handle(value):
        observed.extend(value.messages)
        return ModelResponse(result=[AIMessage(content="done")])

    await ContextToolMiddleware(
        artifacts, run, ModelObserver(driver.journal, invocation.id), 0, 2000
    ).awrap_model_call(request, handle)
    assert observed[-1].content == original.content
    assert "zeek_tool_preview" not in observed[-1].additional_kwargs


@pytest.mark.parametrize("restored", [False, True])
async def test_fixed_validation_receipt_keeps_identity_and_conclusion(execution, restored):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("validation-preview")
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "preview")
    artifacts = ArtifactService(runs.database, driver.settings)
    original = ToolMessage(
        json.dumps(
            {
                "process_id": "process_current",
                "status": "exited",
                "exit_code": 0,
                "stdout": "test detail\n" * 100 + "tests 30\npass 30\nfail 0\n",
                "stdout_artifact_id": "complete-stdout",
                "stdout_truncated": False,
                "execution_scope": "readonly_snapshot",
                "validation_snapshot_id": "snapshot_fixed",
                "validation_snapshot_digest": "sha256:fixed",
            }
        ),
        tool_call_id="validation",
        id="receipt",
    )

    async def publish(message):
        artifact = await publish_context_artifact(
            artifacts,
            run,
            invocation.id,
            "legacy-validation",
            message.content.encode(),
            "tool_output",
        )
        return artifact.id

    messages = [original]
    if restored:
        messages, _ = await project_tool_previews(messages, max_chars=100, publish=publish)
    observed = []

    async def handle(value):
        observed.extend(value.messages)
        return ModelResponse(result=[AIMessage(content="done")])

    await ContextToolMiddleware(
        artifacts, run, ModelObserver(driver.journal, invocation.id), 0, 100
    ).awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=["done"]),
            messages=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": "run_validation", "id": "validation", "args": {}}],
                ),
                *messages,
            ],
        ),
        handle,
    )
    receipt = json.loads(observed[-1].content)
    assert receipt["process_id"] == "process_current"
    assert receipt["validation_snapshot_digest"] == "sha256:fixed"
    assert receipt["stdout"].endswith("tests 30\npass 30\nfail 0\n")
    assert observed[-1].content == original.content
    assert "zeek_tool_preview" not in observed[-1].additional_kwargs
