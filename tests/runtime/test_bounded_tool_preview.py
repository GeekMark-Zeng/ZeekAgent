"""Restored checkpoint previews preserve the paging envelope of already bounded tools."""

import json

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.adapters.engines.langgraph.context.internal.application.context_artifacts import (
    publish_context_artifact,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_tool_middleware import (
    ContextToolMiddleware,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.tool_previews import (
    project_tool_previews,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService


async def test_requested_source_page_fits_model_without_a_second_truncation(execution, tmp_path):
    from pathlib import Path

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    copy, _, _ = await services(execution, session)
    source = "const boundary = { minimum: 0, maximum: 78, size: 52 };\n" * 250
    (Path(copy.root_path) / "layout.js").write_bytes(source.encode("utf-8"))
    requests = install_transport(
        execution, [("read_file", {"path": "layout.js", "max_lines": 400})]
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("page-reader"))
    assert (await runs.get(run.id)).status == "succeeded"
    sent = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    page = json.loads(sent["content"])
    assert page["text"] == source
    assert page["total_lines"] == 250
    assert page["next_line"] is None


@pytest.mark.parametrize("restored", [False, True])
@pytest.mark.parametrize("capacity", ["fits", "small", "fallback"])
async def test_source_page_uses_current_model_capacity_after_checkpoint_restore(
    execution, restored, capacity
):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("page-capacity")
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "preview")
    configuration = await runs.configuration(run.id)
    primary = configuration.model_binding
    assert primary is not None
    smaller = primary.model_copy(
        update={
            "model_ref": "test/small",
            "profile": primary.profile.model_copy(
                update={"context_window_tokens": 1000 + primary.profile.max_output_tokens}
            ),
        }
    )
    if capacity == "small":
        configuration = configuration.model_copy(update={"model_binding": smaller})
    elif capacity == "fallback":
        configuration = configuration.model_copy(update={"fallback_bindings": [smaller]})
    selected = primary if capacity == "fits" else smaller
    artifacts = ArtifactService(runs.database, driver.settings)
    original = ToolMessage(
        json.dumps(
            {
                "text": "source boundary\n" * 900,
                "path": "layout.js",
                "start_line": 1,
                "total_lines": 900,
                "next_line": None,
            }
        ),
        tool_call_id="page",
        id="page-result",
    )

    async def publish(message):
        artifact = await publish_context_artifact(
            artifacts,
            run,
            invocation.id,
            "legacy-large-page",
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
        artifacts,
        run,
        ModelObserver(driver.journal, invocation.id),
        0,
        2000,
        configuration=configuration,
    ).awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(
                responses=["done"], metadata={"zeek_model_ref": selected.model_ref}
            ),
            messages=[
                AIMessage(content="", tool_calls=[{"name": "read_file", "id": "page", "args": {}}]),
                *messages,
            ],
        ),
        handle,
    )
    if capacity == "fits":
        assert observed[-1].content == original.content
        assert "zeek_tool_preview" not in observed[-1].additional_kwargs
    else:
        assert len(observed[-1].content) < 2500
        assert "zeek_tool_preview" in observed[-1].additional_kwargs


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
