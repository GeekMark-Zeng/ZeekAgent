"""Task-scoped projection must retain the history explicitly inherited by a fork."""

from tests.api.test_events import seed_run
from tests.api.test_forks import app as app
from tests.api.test_forks import client as client
from tests.api.test_forks import finish_fork, fork, preview
from tests.integration.test_models import binding
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import ContextAssembler
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import TurnCreate


async def test_fork_keeps_the_selected_frozen_main_history_after_new_goal_admission(app, client):
    runs = app.state.runs
    source = await seed_run(app)
    claimed = await runs.claim("source")
    assert claimed.id == source.id
    history = HistoryService(runs.database)
    async with runs.database.transaction() as transaction:
        answer = await history.record_message(
            transaction,
            source.session_id,
            "assistant",
            [ContentBlock(type="text", text="Frozen event queue decision.")],
            turn_id=source.turn_id,
        )
    await runs.finish(source.id, source.generation, "succeeded")
    prepared = await preview(client, source.session_id, answer)
    await fork(client, source.session_id, prepared)
    child = (await finish_fork(app)).result.session_id
    async with runs.database.transaction() as transaction:
        await history.record_message(
            transaction,
            source.session_id,
            "assistant",
            [ContentBlock(type="text", text="A later source-only polling decision.")],
        )
    accepted = await runs.create_turn(
        child,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Continue this fork."}]}),
        "child-turn",
    )
    context = await ContextAssembler(runs.database).for_run(
        accepted.body["run_id"], binding("openai_chat").profile
    )
    texts = [message.text for message in context.messages]
    assert texts == ["Explain this.", "Frozen event queue decision.", "Continue this fork."]
