"""Model changes preserve history and adapt historical images."""

import json

import pytest

from tests.api.test_artifacts import PNG
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport, messages, workspace_session
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.runs import TurnCreate


@pytest.mark.parametrize("capability", ["vision", "mime", "image_only", "tools"])
async def test_model_switch_preserves_history_across_capability_changes(
    execution, tmp_path, capability
):
    runs, driver, _, requests, path, config = execution
    config["settings"]["pipeline"] = {"intent": "off"}
    path.write_text(json.dumps(config))
    session = await workspace_session(execution, tmp_path / "project")
    artifacts = ArtifactService(runs.database, driver.settings)
    if capability == "tools":
        install_transport(execution, [("read_file", {"path": "file.txt"})])
        first = await accept(runs, session)
    else:
        image = await artifacts.upload(
            PNG, "image/png", ArtifactUploadMetadata(session_id=session), "image"
        )
        created = await runs.create_turn(
            session,
            TurnCreate(
                input={
                    "content_blocks": [
                        *(
                            [{"type": "text", "text": "Original visual requirement"}]
                            if capability != "image_only"
                            else []
                        ),
                        {"type": "image", "artifact_id": image.body["id"]},
                    ]
                }
            ),
            "first",
        )
        first = await runs.get(created.body["run_id"])
    await driver.execute(await runs.claim("first"))
    first_result = await runs.get(first.id)
    assert first_result.status == "succeeded", [phase.reason for phase in first_result.phases]
    history = await messages(runs, session)
    profile = dict(config["providers"]["test"]["definition"]["model_profiles"][0])
    profile["name"] = "different-model"
    if capability in {"vision", "image_only"}:
        profile["vision"] = False
    elif capability == "mime":
        profile["image_media_types"] = ["image/jpeg"]
    else:
        profile["tool_calling"] = False
    config["providers"]["test"]["definition"]["model_profiles"].append(profile)
    config["settings"]["context"] = {"automatic_compression": False}
    path.write_text(json.dumps(config))
    count = len(requests)
    second = await accept(runs, session, "switch", model_ref="test/different-model")
    await driver.execute(await runs.claim("second"))
    final = await runs.get(second.id)
    assert final.status == "succeeded", final
    assert (await messages(runs, session))[: len(history)] == history
    assert len(requests) == count + 1
    assert requests[-1]["model"] == "different-model"
    context = await ContextService(runs.database).get(session_id=session)
    assert context.model_ref == "test/different-model"
    if capability != "tools":
        assert "iVBORw0KGgo" not in json.dumps(requests[-1])
        assert (
            "Historical image omitted"
            if capability == "image_only"
            else "Original visual requirement"
        ) in json.dumps(requests[-1])
        assert any(item.code == "historical_image_omitted" for item in context.diagnostics)
        third = await accept(runs, session, "switch-back", model_ref="test/test-model")
        await driver.execute(await runs.claim("third"))
        assert (await runs.get(third.id)).status == "succeeded"
        assert "iVBORw0KGgo" in json.dumps(requests[-1])
    else:
        assert "copy content" not in json.dumps(requests[-1]["messages"])
        assert any(item.code == "incomplete_tool_group" for item in context.diagnostics)


async def test_rich_tool_images_follow_the_same_history_and_projection_policy(execution):
    from langchain_core.messages import ToolMessage

    from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import (
        ContextAssembler,
    )
    from zeekagent.adapters.storage.internal.application.history import HistoryService
    from zeekagent.domain.resources import ContentBlock

    runs, _, session, *_ = execution
    records = []
    async with runs.database.transaction() as transaction:
        for role, blocks in [
            ("user", [ContentBlock(type="text", text="Inspect a historical image")]),
            (
                "assistant",
                [
                    ContentBlock(
                        type="tool_call", tool_call_id="image-tool", tool_name="image", data={}
                    )
                ],
            ),
            (
                "tool",
                [
                    ContentBlock(
                        type="tool_result",
                        tool_call_id="image-tool",
                        artifact_id="rich-result",
                        data={"native_mcp_result": True},
                    )
                ],
            ),
        ]:
            records.append(
                await HistoryService(runs.database).record_message(
                    transaction, session, role, blocks
                )
            )
    accepted = await accept(runs, session)
    config = await runs.configuration(accepted.id)
    profile = config.model_binding.profile.model_copy(update={"vision": False})

    async def rich_result(identifier):
        assert identifier == "rich-result"
        return ToolMessage(
            tool_call_id="image-tool",
            content=[
                {"type": "text", "text": "Tool caption"},
                {
                    "type": "image",
                    "source_type": "base64",
                    "mime_type": "image/png",
                    "data": "aW1hZ2U=",
                },
            ],
        )

    assembler = ContextAssembler(runs.database, tool_loader=rich_result)
    ids = {item.id for item in records}
    projected = await assembler.project(records, profile, omittable_image_ids=ids)
    assert "aW1hZ2U=" not in json.dumps(
        [item.model_dump(mode="json") for item in projected.messages]
    )
    assert "Tool caption" in projected.messages[-1].text
    assert projected.messages[-1].tool_call_id == "image-tool"
    assert set(projected.source_ids) == ids
    assert any(item.code == "historical_image_omitted" for item in projected.diagnostics)
