"""Older browser trees remain recoverable without crowding current observations."""

import json
from copy import deepcopy
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_browser_evidence_projection import report
from zeekagent.modules.context.internal.runtime.tool_context_projection import project_tool_messages
from zeekagent.modules.execution.internal.runtime.browser_evidence import project_browser_report


def exchange(identifier, *, failed=False):
    browser = project_browser_report({**report(), "backend": "playwright_sdk"})
    value = {
        "process_id": "process_" + identifier,
        "status": "exited",
        "exit_code": 1 if failed else 0,
        "termination_reason": "completed",
        "stdout_artifact_id": "report_" + identifier,
        "browser": browser,
    }
    return [
        AIMessage("", tool_calls=[{"id": identifier, "name": "run_browser", "args": {}}]),
        ToolMessage(
            content=[
                {"type": "text", "text": json.dumps(value)},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,pixels"}},
            ],
            tool_call_id=identifier,
            status="error" if failed else "success",
        ),
    ]


async def test_older_browser_trees_use_existing_artifacts_while_images_and_latest_stay_complete():
    messages = [*exchange("old"), *exchange("latest")]
    original = deepcopy(messages)
    publish = AsyncMock()
    result, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=publish,
        file_page_fits=lambda _: True,
    )
    previous = json.loads(result[1].content[0]["text"])
    assert len(result[1].content[0]["text"]) < len(original[1].content[0]["text"]) / 2
    assert previous["process_id"] == "process_old"
    assert previous["browser"]["assertions"] == 1
    for index, step in enumerate(previous["browser"]["steps"]):
        assert step["snapshots"] == [
            {
                "artifact_id": f"tree-{index}",
                "complete": True,
                "text_in_artifact": True,
            }
        ]
        assert step["text"] == "Observed page"
    assert result[1].content[1] == original[1].content[1]
    assert result[2:] == original[2:]
    assert messages == original
    publish.assert_not_awaited()


async def test_failed_browser_observations_remain_complete_after_a_later_success():
    messages = [*exchange("failed", failed=True), *exchange("latest")]
    result, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=AsyncMock(),
        file_page_fits=lambda _: True,
    )
    assert result == messages
