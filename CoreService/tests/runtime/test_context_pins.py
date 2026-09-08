"""Pinning one tool result preserves its complete call group and observed pin provenance."""

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport, messages, workspace_session
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_pins import ContextPinService
from zeekagent.application.contexts import ContextService
from zeekagent.domain.context_pins import ContextPinsUpdate


async def test_tool_pin_expands_group_and_only_later_model_context_reports_the_pins(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    install_transport(
        execution, [("read_file", {"path": "file.txt"}), ("list_directory", {"path": "."})]
    )
    await accept(runs, session)
    await driver.execute(await runs.claim("first"))
    records = await messages(runs, session)
    group = [
        message
        for message in records
        if message["role"] == "tool"
        or any(block["type"] == "tool_call" for block in message["content_blocks"])
    ]
    selected = next(message for message in group if message["role"] == "tool")
    service = ContextPinService(runs.database, ArtifactService(runs.database, driver.settings))
    before = await ContextService(runs.database).get(session_id=session)
    calls = len(requests)
    pins = await service.replace(session, ContextPinsUpdate(message_ids=[selected["id"]]), 1, "pin")
    assert pins.body["requested_message_ids"] == [selected["id"]]
    assert pins.body["message_ids"] == [message["id"] for message in group]
    assert pins.body["estimated_tokens"] > 0
    assert len(requests) == calls
    assert (await ContextService(runs.database).get(session_id=session)) == before
    await accept(runs, session, "second")
    await driver.execute(await runs.claim("second"))
    current = await ContextService(runs.database).get(session_id=session)
    assert current.pinned_message_ids == [message["id"] for message in group]
