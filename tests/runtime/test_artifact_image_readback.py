"""Owned image evidence can be inspected again without repeating browser actions."""

import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import ToolMessage

from tests.api.test_artifacts import PNG
from tests.integration.test_models import binding
from tests.runtime.task_security_support import candidate
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport, messages, workspace_session
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.execution.api.artifact_tools import read_artifact
from zeekagent.adapters.engines.langgraph.execution.api.mcp_content import McpResultLoader
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.errors import ServiceError


async def picture(service, session):
    result = await service.upload(
        PNG,
        "image/png",
        ArtifactUploadMetadata(purpose="evidence", session_id=session, filename="observed.png"),
        "observed-image",
    )
    return result.body["id"]


async def test_native_image_readback_survives_history_reload_without_reexecuting_tools(
    execution, tmp_path
):
    runs, driver, _, requests, config_path, config = execution
    config["settings"]["pipeline"] = {"intent": "off"}
    config_path.write_text(json.dumps(config))
    session = await workspace_session(execution, tmp_path / "project")
    service = ArtifactService(runs.database, driver.settings)
    identifier = await picture(service, session)
    install_transport(execution, [("read_artifact", {"artifact_id": identifier})])
    first = await accept(runs, session, "inspect")
    await driver.execute(await runs.claim("first"))
    assert (await runs.get(first.id)).status == "succeeded"
    result = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert isinstance(result["content"], list)
    metadata = json.loads(result["content"][0]["text"])
    assert metadata["artifact_id"] == identifier
    pixels = result["content"][1]["image_url"]["url"]
    assert base64.b64decode(pixels.split(",", 1)[1]) == PNG
    history = await messages(runs, session)
    count = len(requests)
    second = await accept(runs, session, "Summarize our progress.")
    await driver.execute(await runs.claim("second"))
    assert (await runs.get(second.id)).status == "succeeded"
    assert len(requests) == count + 1
    recalled = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert pixels not in str(requests[-1]["messages"])
    assert json.loads(recalled["content"])["archived_images"] == [
        {key: metadata[key] for key in ("artifact_id", "digest", "media_type")}
    ]
    assert (await messages(runs, session))[: len(history)] == history
    requests.clear()
    third = await accept(runs, session, "Reinspect the original screenshot.")
    await driver.execute(await runs.claim("third"))
    assert (await runs.get(third.id)).status == "succeeded"
    assert len(requests) == 2
    inspected = [item for item in requests[-1]["messages"] if item["role"] == "tool"][-1]
    assert inspected["content"] == result["content"]


@pytest.mark.parametrize("case", ["foreign_session", "no_vision", "format", "paging"])
async def test_image_readback_rejects_unowned_or_incompatible_access(execution, case):
    runs, driver, session, *_ = execution
    service = ArtifactService(runs.database, driver.settings)
    identifier = await picture(service, session)
    profile = binding("openai_chat").profile
    arguments = {"artifact_id": identifier}
    if case == "no_vision":
        profile = profile.model_copy(update={"vision": False})
    elif case == "format":
        profile = profile.model_copy(update={"image_media_types": ["image/jpeg"]})
    elif case == "paging":
        arguments["offset"] = 1
    with pytest.raises(ServiceError) as caught:
        await read_artifact(
            service,
            "other-session" if case == "foreign_session" else session,
            arguments,
            image_profile=profile,
        )
    expected = 403 if case == "foreign_session" else 415 if case == "format" else 422
    assert caught.value.status_code == expected


@pytest.mark.parametrize("granted", [False, True])
async def test_worker_image_reads_require_the_original_explicit_artifact_grant(pipeline, granted):
    parent = pipeline.parent
    service = ArtifactService(parent.journal.database, parent.settings)
    identifier = await picture(service, parent.run.session_id)
    _, task = await candidate(
        pipeline, "owned.py", input_artifact_ids=[identifier] if granted else []
    )
    arguments = {"artifact_id": identifier}
    if not granted:
        with pytest.raises(ServiceError) as caught:
            await read_artifact(
                service,
                parent.run.session_id,
                arguments,
                invocation_id=task.invocation_id,
                image_profile=binding("openai_chat").profile,
            )
        assert caught.value.status_code == 403
        return
    result = await read_artifact(
        service,
        parent.run.session_id,
        arguments,
        invocation_id=task.invocation_id,
        image_profile=binding("openai_chat").profile,
    )
    assert result["artifact_id"] == identifier
    assert result["image"]["image_url"]["url"].endswith(base64.b64encode(PNG).decode())


async def test_image_readback_history_cannot_masquerade_as_another_tool():
    artifact = SimpleNamespace(
        origin={"kind": "context", "purpose": "tool_result"}, filename="tool-result.json"
    )
    message = ToolMessage(content="Unrelated execution.", name="run_shell", tool_call_id="call")
    service = SimpleNamespace(content=AsyncMock(return_value=(artifact, message.model_dump_json())))
    with pytest.raises(ServiceError) as caught:
        await McpResultLoader(service)("saved-readback")
    assert caught.value.status_code == 409
