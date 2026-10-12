"""Large raw history is summarized before bounded model-input assembly."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import messages, tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.application.contexts import ContextService
from zeekagent.domain.runs import TurnCreate


@pytest.mark.parametrize("scenario", ["automatic", "recent_overflow", "disabled"])
async def test_raw_history_overflow_respects_compression_and_current_input(execution, scenario):
    runs, driver, session, requests, path, config = execution
    config["settings"]["context"] = {
        "trigger_fraction": 0.99,
        "recent_turns": 20 if scenario == "recent_overflow" else 1,
        "automatic_compression": scenario != "disabled",
        "summary_chunk_tokens": 1024,
    }
    path.write_text(json.dumps(config), encoding="utf-8")
    first = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Original " * 1300}]}),
        "first",
    )
    await driver.execute(await runs.claim("first"))
    assert (await runs.get(first.body["run_id"])).status == "succeeded"
    original = await messages(runs, session)

    driver.settings.max_request_bytes = 8192
    value = {
        "narrative": "Original decision retained",
        "facts": [],
        "constraints": [],
        "open_tasks": [],
    }

    async def respond(payload):
        if payload.get("response_format"):
            return json_stream(value)
        if any(
            item["function"]["name"] == "ConversationSummary" for item in payload.get("tools", [])
        ):
            return tool_stream([("ConversationSummary", value)])
        return chat_stream()

    transport(execution, respond)
    second = await accept(runs, session, "second")
    await driver.execute(await runs.claim("second"))
    final = await runs.get(second.id)
    if scenario in {"automatic", "recent_overflow"}:
        assert final.status == "succeeded", final
        assert len(requests) > 3
        assert "Original decision retained" in json.dumps(requests[-1]["messages"])
        assert "Original " * 100 not in json.dumps(requests[-1]["messages"])
        observed = await ContextService(runs.database).get(session_id=session)
        assert {item["id"] for item in original} <= set(observed.message_ids)
        assert any(item.code == "context_summary_reused" for item in observed.diagnostics)
    else:
        assert final.status == "paused"
        assert len(requests) == 1
    assert (await messages(runs, session))[: len(original)] == original
