"""Automatic compression follows the configured model window rather than a mode ceiling."""

import json

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.resources import ContentBlock, SessionCreate


async def test_zeekagent_does_not_summarize_history_that_fits_its_configured_window(execution):
    runs, driver, _, requests, path, document = execution
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(context_window_tokens=1000000, max_output_tokens=384000)
    path.write_text(json.dumps(document), encoding="utf-8")
    created = await ResourceService(runs.database).create_session(
        SessionCreate(
            workspace_id=None,
            permission_level="full",
            execution_mode="trusted_local",
        ),
        "ultra-window",
    )
    session = created.body["id"]
    async with runs.database.transaction() as transaction:
        await HistoryService(runs.database).record_message(
            transaction,
            session,
            "user",
            [ContentBlock(type="text", text="Initial assignment")],
        )
        for index in range(8):
            await HistoryService(runs.database).record_message(
                transaction,
                session,
                "assistant",
                [ContentBlock(type="text", text=f"Saved findings {index}: " + "evidence " * 4000)],
            )
    summaries = []

    async def respond(payload):
        if payload.get("response_format") or any(
            item["function"]["name"] == "ConversationSummary" for item in payload.get("tools", [])
        ):
            summaries.append(payload)
        return chat_stream()

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("model-window"))
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert summaries == []
    assert len(requests) == 1
    assert all(f"Saved findings {index}" in str(requests[0]["messages"]) for index in range(8))
    context = await ContextService(runs.database).get(session_id=session)
    assert context.max_input_tokens == 1000000 - 384000
    assert 65536 < context.estimated_input_tokens < context.max_input_tokens * 0.85
