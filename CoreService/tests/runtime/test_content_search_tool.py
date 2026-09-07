"""Content search participates in native agent execution and frozen permissions."""

import json

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport, messages, workspace_session


@pytest.mark.parametrize("mode", ["build", "plan"])
async def test_native_agent_searches_its_copy_and_persists_the_result(execution, tmp_path, mode):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", mode)
    requests = install_transport(execution, [("search_content", {"pattern": "copy"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(requests) == 2
    tool = next(message for message in await messages(runs, session) if message["role"] == "tool")
    result = json.loads(tool["content_blocks"][0]["text"])
    assert result["matches"] == [
        {"path": "file.txt", "line_number": 1, "text": "copy content", "line_truncated": False}
    ]
    assert "original changed" not in json.dumps(requests[-1]["messages"])
    assert tool["content_blocks"][0]["data"]["operation_id"] is None


async def test_admitted_version_two_run_does_not_gain_content_search(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    prepare = runs.prepare_configuration

    async def previous(session, request):
        return (await prepare(session, request)).model_copy(update={"file_tool_version": 2})

    runs.prepare_configuration = previous
    requests = install_transport(execution, [("search_content", {"pattern": "copy"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    names = {item["function"]["name"] for item in requests[0]["tools"]}
    assert "search_content" not in names
    assert {"write_file", "edit_file", "delete_file"} <= names
    tool = next(message for message in await messages(runs, session) if message["role"] == "tool")
    assert tool["content_blocks"][0]["data"]["status"] == "error"


async def test_live_disable_stops_search_before_dispatch(execution, tmp_path):
    runs, driver, _, _, path, config = execution
    session = await workspace_session(execution, tmp_path / "project")

    def disable():
        config["settings"]["permissions"] = {"allowed_tools": ["read_file"]}
        path.write_text(json.dumps(config))

    install_transport(execution, [("search_content", {"pattern": "copy"})], disable)
    await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    tool = next(message for message in await messages(runs, session) if message["role"] == "tool")
    assert tool["content_blocks"][0]["data"]["status"] == "error"
    assert "excluded" in tool["content_blocks"][0]["text"]
