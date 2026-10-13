"""Content search participates in native agent execution and frozen permissions."""

import json

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport, messages, workspace_session


@pytest.mark.parametrize("mode", ["deepbuild", "ultrabuild"])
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


async def test_live_disable_stops_search_before_dispatch(execution, tmp_path):
    runs, driver, _, _, path, config = execution
    session = await workspace_session(execution, tmp_path / "project")

    agent_path = path.parent / "agents/deepbuild.yaml"
    agent_path.parent.mkdir(exist_ok=True)
    declaration = "name: deepbuild\ntype: main\nextends: builtin\ntools: "
    agent_path.write_text(declaration + "[read_file, search_content]\n")

    def disable():
        agent_path.write_text(declaration + "[read_file]\n")

    install_transport(execution, [("search_content", {"pattern": "copy"})], disable)
    await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    tool = next(message for message in await messages(runs, session) if message["role"] == "tool")
    assert tool["content_blocks"][0]["data"]["status"] == "error"
    assert "does not allow" in tool["content_blocks"][0]["text"]
