"""An active run keeps its frozen epoch after clear while newly accepted turns start clean."""

import asyncio
import json

import httpx2

from tests.integration.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.adapters.engines.runtime.context.internal.application.context_clear import (
    ContextClearService,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.domain.contexts import ContextClear
from zeekagent.domain.runs import TurnCreate


async def test_clear_during_tool_turn_does_not_move_later_old_run_messages_to_new_epoch(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    execution[-1]["settings"]["pipeline"] = {"intent": "off"}
    execution[-2].write_text(json.dumps(execution[-1]), encoding="utf-8")
    entered, release = asyncio.Event(), asyncio.Event()

    async def handle(request):
        payload = json.loads(request.content)
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=json_stream(decision("question")).encode(),
            )
        requests.append(payload)
        if len(requests) == 1:
            entered.set()
            await release.wait()
            body = tool_stream([("read_file", {"path": "file.txt"})])
        else:
            body = chat_stream()
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=body.encode()
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        driver.credentials, authorize, transport=httpx2.MockTransport(handle)
    )
    source = await accept(runs, session)
    task = asyncio.create_task(driver.execute(await runs.claim("source")))
    await asyncio.wait_for(entered.wait(), 10)
    observed = await ContextService(runs.database).get(session_id=session)
    cleared = await ContextClearService(runs.database).clear(
        session, ContextClear(expected_context_version=observed.version), observed.version, "clear"
    )
    assert cleared.body["effective_at"] == "next_turn"
    next_run = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "NEW_CONTEXT"}]}),
        "next",
    )
    release.set()
    await asyncio.wait_for(task, 15)
    assert (await runs.get(source.id)).status == "succeeded"
    await driver.execute(await runs.claim("next"))
    assert (await runs.get(next_run.body["run_id"])).status == "succeeded"
    assert not any(message["role"] == "assistant" for message in requests[-1]["messages"])
    assert "copy content" not in json.dumps(requests[-1])
    assert "NEW_CONTEXT" in json.dumps(requests[-1])
