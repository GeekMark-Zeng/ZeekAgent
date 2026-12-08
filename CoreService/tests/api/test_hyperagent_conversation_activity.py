"""The conversation list follows real replies and meaningful topic changes."""

import json

import httpx2
import pytest

from tests.api.test_hyperagent_conversation_turns import (
    offers_only_a_conversation_answer,
    send,
    settled,
)
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import document, write
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


async def answer(request):
    payload = json.loads(request.content)
    reply = {"kind": "reply", "text": "I can discuss that."}
    result = reply if offers_only_a_conversation_answer(payload) else {"decision": reply}
    return httpx2.Response(
        200, content=json_stream(result).encode(), headers={"Content-Type": "text/event-stream"}
    )


async def sidebar(http, chat):
    response = await http.get(f"{ROOT}/conversations/{chat}", params={"include_activity": True})
    assert response.status_code == 200, response.text
    return response.json()


async def test_reading_the_open_chat_preserves_newer_and_other_chats_replies(tmp_path):
    write(tmp_path, document())
    settings = AppSettings(data_dir=tmp_path)
    transport = httpx2.MockTransport(answer)
    app = create_app(settings, model_transport=transport)
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        first = await send(http, epoch, "Discuss storage.", "storage")
        await settled(http, first)
        chat = first["conversation_id"]
        (original,) = (await sidebar(http, chat))["unread"]
        assert original["message_id"] == "reply-" + first["turn_id"]
        other = await send(http, epoch, "Explain indexing.", "index")
        await settled(http, other)
        later = await send(http, epoch, "Explain compaction.", "compact", chat=chat)
        await settled(http, later)
        path = f"{ROOT}/conversations/{chat}/read"

        async def read(marker, token):
            return await http.post(
                path, json={"database_epoch": epoch, "token": marker["token"]}, headers=key(token)
            )

        assert (await read(original, "before-other-reply")).status_code == 204
        (current,) = (await sidebar(http, chat))["unread"]
        assert current["message_id"] == "reply-" + later["turn_id"]
        assert (await read(current, "after-other-reply")).status_code == 204
        assert (await read(current, "after-other-reply")).status_code == 204
        assert (await sidebar(http, chat))["unread"] == []
        (other_unread,) = (await sidebar(http, other["conversation_id"]))["unread"]
        assert other_unread["message_id"] == "reply-" + other["turn_id"]
    reopened = create_app(settings, model_transport=transport)
    async with reopened.router.lifespan_context(reopened), open_local(reopened) as http:
        assert (await sidebar(http, chat))["unread"] == []


@pytest.mark.parametrize(
    ("message", "subject", "acknowledgement"),
    [
        (
            "Thanks. New topic: Compare database indexes. Explain the tradeoffs.",
            "Compare database indexes",
            "Thanks!",
        ),
        (
            "\u597d\u7684\u3002\u6362\u4e2a\u8bdd\u9898\uff0c"
            "\u6bd4\u8f83 SQLite \u7d22\u5f15\u3002",
            "\u6bd4\u8f83 SQLite \u7d22\u5f15",
            "\u7ee7\u7eed",
        ),
    ],
)
async def test_sidebar_topic_follows_a_new_subject_and_survives_short_acknowledgements(
    tmp_path,
    message,
    subject,
    acknowledgement,
):
    write(tmp_path, document())
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(answer))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        first = await send(http, epoch, "Discuss release dates.", "release")
        await settled(http, first)
        chat = first["conversation_id"]
        second = await send(http, epoch, message, "switch", chat=chat)
        await settled(http, second)
        assert (await sidebar(http, chat))["topic"] == subject
        follow = await send(http, epoch, acknowledgement, "thanks", chat=chat)
        await settled(http, follow)
        page = await http.get(ROOT + "/conversations", params={"include_activity": True})
        (entry,) = page.json()["items"]
        assert entry["id"] == chat and entry["topic"] == subject
        assert entry["objective_count"] == 0
