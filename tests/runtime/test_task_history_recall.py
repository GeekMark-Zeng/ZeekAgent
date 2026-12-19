"""Re-enter old goals using canonical task history rather than mixed compressed conversation."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain.agents.middleware import ModelRequest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import HumanMessage, SystemMessage, message_to_dict

from tests.integration.test_models import binding
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.agent.internal.application.development_routing import (
    route_development,
)
from zeekagent.adapters.engines.langgraph.context.internal.application.context_artifacts import (
    publish_context_artifact,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import ContextAssembler
from zeekagent.adapters.engines.langgraph.context.internal.runtime.task_history_context import (
    TaskHistoryContext,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.artifact_tools import (
    read_artifact,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.api.context_summaries import register_summary
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.development_repository import get_development
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.developments import DevelopmentRouting
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import ContentBlock, Message
from zeekagent.domain.runs import TurnCreate, Usage


def request(text, **values):
    return TurnCreate(input={"content_blocks": [{"type": "text", "text": text}]}, **values)


async def goal(
    execution, key, text, answer="Recorded result", *, private_answer=None, development_id=None
):
    runs, driver, session_id, *_ = execution
    accepted = await runs.create_turn(
        session_id,
        request(
            text,
            development_action="continue" if development_id else "new",
            development_id=development_id,
        ),
        key,
    )
    run = await runs.claim(key)
    assert run.id == accepted.body["run_id"]
    invocation = await driver.journal.begin_invocation(run.id, run.generation, key)
    async with runs.database.transaction() as transaction:
        message = await HistoryService(runs.database).record_message(
            transaction,
            session_id,
            "assistant",
            [ContentBlock(type="text", text=answer)],
            turn_id=run.turn_id,
            invocation_id=invocation.id,
        )
    if private_answer:
        child = await driver.journal.begin_invocation(
            run.id, run.generation, key + "-child", kind="subagent", parent_id=invocation.id
        )
        async with runs.database.transaction() as transaction:
            await HistoryService(runs.database).record_message(
                transaction,
                session_id,
                "assistant",
                [ContentBlock(type="text", text=private_answer)],
                turn_id=run.turn_id,
                invocation_id=child.id,
            )
        await driver.journal.finish_invocation(child.id, "succeeded")
    await driver.journal.finish_invocation(invocation.id, "succeeded")
    await runs.finish(run.id, run.generation, "succeeded")
    async with runs.database.engine.connect() as connection:
        assert (await get_development(connection, run.development_id)).status == "completed"
    return run, invocation, message


async def continue_goal(execution, original, text):
    runs, _, session_id, *_ = execution
    accepted = await runs.create_turn(
        session_id,
        request(text, development_action="continue", development_id=original.development_id),
        "return-" + original.id,
    )
    return await runs.get(accepted.body["run_id"])


async def test_extremely_uncertain_old_goal_remains_available_in_the_confirmation(execution):
    runs, _, session_id, *_ = execution
    first, _, _ = await goal(execution, "first", "Build Aurora Console.")
    for index in range(13):
        await goal(execution, f"other-{index}", f"Unrelated delivery {index}")
    runs.development_router_model = SimpleNamespace(
        generate=AsyncMock(
            return_value=(
                DevelopmentRouting(
                    relation="continue", development_id=first.development_id, confidence=0.1
                ),
                Usage(),
            )
        )
    )
    with pytest.raises(ServiceError) as error:
        await runs.create_turn(
            session_id, request("Return to Aurora Console, or its replacement."), "uncertain"
        )
    assert error.value.details["development_choice_required"] is True
    assert first.development_id in error.value.details["development_ids"]


@pytest.mark.parametrize("name", ["Aurora Transit Console", "\u661f\u6e2f\u5de1\u68c0\u53f0"])
async def test_historical_goal_is_retrieved_beyond_the_recent_twelve(execution, name):
    runs, _, session_id, *_ = execution
    original, _, _ = await goal(execution, "original", f"Build {name} in apps/aurora/index.html")
    for index in range(13):
        await goal(execution, f"other-{index}", f"Explain unrelated subject {index}")
    session = await ResourceService(runs.database).get_session(session_id)
    turn = request(f"Return to {name} and adjust apps/aurora/index.html")
    configuration = await runs.prepare_configuration(session, turn)

    async def classify(schema, prepared, prompt, **kwargs):
        assert original.development_id in prompt
        assert name in prompt
        return DevelopmentRouting(
            relation="continue", development_id=original.development_id, confidence=0.9
        ), Usage()

    model = AsyncMock(side_effect=classify)
    runs.development_router_model = SimpleNamespace(generate=model)
    decision = await route_development(runs, session, turn, configuration)
    assert decision.development_id == original.development_id
    model.assert_awaited_once()


async def test_reentered_goal_restores_its_history_without_unrelated_goal_instructions(execution):
    runs, _, _, *_ = execution
    first, _, _ = await goal(
        execution,
        "first",
        "Build Aurora Transit Console. Never replace the PARALLAX-731 marker.",
        "Use an event queue because a polling timer loses ordered transitions.",
    )
    await goal(
        execution,
        "second",
        "Build unrelated Beta Tracker. Use a polling timer and marker BETA-999.",
        "Unrelated Beta architecture decision",
    )
    current = await continue_goal(execution, first, "Continue Aurora; retain its original design.")
    prepared = await ContextAssembler(runs.database).for_run(
        current.id, binding("openai_chat").profile
    )
    texts = "\n".join(message.text for message in prepared.messages)
    assert "PARALLAX-731" in texts and "event queue" in texts
    assert "BETA-999" not in texts and "Unrelated Beta architecture" not in texts


async def test_compressed_old_goal_recovers_original_user_constraints_on_reentry(execution):
    runs, driver, session_id, *_ = execution
    first, owner, answer = await goal(
        execution,
        "first",
        "Build Aurora Console. Keep the recovery phrase PARALLAX-731 and never enable polling.",
        "Choose an event queue to preserve event order.",
    )
    history = await HistoryService(runs.database).list_messages(
        session_id, limit=20, cursor=None, snapshot_cursor=None
    )
    messages = [Message.model_validate(value) for value in history.items]
    sources = [
        ContextSource(id=item.id, version=item.version, digest=item.content_digest)
        for item in messages
    ]
    artifacts = ArtifactService(runs.database, driver.settings)
    artifact = await publish_context_artifact(
        artifacts,
        first,
        owner.id,
        "lossy-history",
        json.dumps(
            {
                "sources": [source.model_dump(mode="json") for source in sources],
                "message": message_to_dict(HumanMessage("Aurora was completed.")),
            }
        ).encode(),
        "summary",
    )
    await register_summary(runs.database, artifact, first, owner.id, 0, sources)
    await goal(execution, "second", "Explain a completely unrelated topic.")
    current = await continue_goal(execution, first, "Return to Aurora. Preserve its constraints.")
    prepared = await ContextAssembler(runs.database, artifacts=artifacts).for_run(
        current.id, binding("openai_chat").profile
    )
    current = await runs.claim("recall")
    invocation = await driver.journal.begin_invocation(current.id, current.generation, "recall")
    restored = await TaskHistoryContext(
        artifacts,
        current,
        await runs.configuration(current.id),
        ModelObserver(driver.journal, invocation.id),
    ).prepare(ModelRequest(model=FakeListChatModel(responses=[]), messages=prepared.messages))
    texts = "\n".join(message.text for message in prepared.messages) + restored.system_message.text
    assert "PARALLAX-731" in texts and "never enable polling" in texts
    assert any(item.code == "context_summary_reused" for item in prepared.diagnostics)
    assert (
        await HistoryService(runs.database).get_message(answer.id)
    ).content_digest == answer.content_digest


@pytest.mark.parametrize("repetitions", [120, 1200])
async def test_task_recall_quotes_original_evidence_once_and_pages_exact_passage(
    execution, repetitions
):
    runs, driver, _, *_ = execution
    original_text = "Use an event queue. " + "Historical detail. " * repetitions + "PARALLAX-731"
    first, _, _ = await goal(execution, "first", "Build Aurora Console.", original_text)
    await goal(execution, "second", "Unrelated Beta.", "POLLING-BETA-999")
    current = await continue_goal(execution, first, "Why did Aurora use an event queue?")
    current = await runs.claim("return")
    configuration = await runs.configuration(current.id)
    owner = await driver.journal.begin_invocation(current.id, current.generation, "owner")
    observer = ModelObserver(driver.journal, owner.id)
    artifacts = ArtifactService(runs.database, driver.settings)
    middleware = TaskHistoryContext(artifacts, current, configuration, observer)
    request = ModelRequest(
        model=FakeListChatModel(responses=[]),
        messages=[HumanMessage("A compressed summary without the original reasoning.")],
        system_message=SystemMessage("Existing policy."),
    )
    updated = await middleware.prepare(request)
    repeated = await middleware.prepare(updated)
    assert repeated.system_message.text == updated.system_message.text
    assert repeated.system_message.text.startswith("Existing policy.")
    assert "POLLING-BETA-999" not in repeated.system_message.text
    payload = json.loads(repeated.system_message.text.split("\n", 1)[1])
    source = next(item for item in payload["sources"] if item["role"] == "assistant")
    passage = await read_artifact(
        artifacts,
        current.session_id,
        {
            key: value
            for key, value in {**source, "artifact_id": payload["artifact_id"]}.items()
            if key in {"artifact_id", "offset", "max_chars"}
        },
        invocation_id=owner.id,
    )
    assert passage["text"] == original_text[: source["max_chars"]]
    assert source["total_chars"] == len(original_text)
    if source["max_chars"] < len(original_text):
        rest = await read_artifact(
            artifacts,
            current.session_id,
            {
                "artifact_id": payload["artifact_id"],
                "offset": source["offset"] + source["max_chars"],
                "max_chars": len(original_text) - source["max_chars"],
            },
            invocation_id=owner.id,
        )
        assert passage["text"] + rest["text"] == original_text
    assert passage["digest"] == payload["artifact_digest"]
    assert (
        len([item for item in observer.context_diagnostics if item.code == "task_history_recalled"])
        == 1
    )
    assert request.system_message.text == "Existing policy."


async def test_task_archive_requires_the_owning_main_execution_even_with_artifact_read(execution):
    runs, driver, _, *_ = execution
    first, _, _ = await goal(execution, "first", "Build Aurora.", "Private task reasoning.")
    current = await continue_goal(execution, first, "Return to Aurora.")
    current = await runs.claim("return")
    owner = await driver.journal.begin_invocation(current.id, current.generation, "owner")
    artifacts = ArtifactService(runs.database, driver.settings)
    middleware = TaskHistoryContext(
        artifacts,
        current,
        await runs.configuration(current.id),
        ModelObserver(driver.journal, owner.id),
    )
    payload = json.loads((await middleware.recall()).split("\n", 1)[1])
    child = await driver.journal.begin_invocation(
        current.id, current.generation, "child", kind="subagent", parent_id=owner.id
    )
    for identity in [None, child.id]:
        with pytest.raises(ServiceError) as error:
            await read_artifact(
                artifacts,
                current.session_id,
                {"artifact_id": payload["artifact_id"]},
                invocation_id=identity,
            )
        assert error.value.status_code == 403
    continued = await driver.journal.begin_invocation(
        current.id, current.generation, "resumed-main"
    )
    result = await read_artifact(
        artifacts,
        current.session_id,
        {"artifact_id": payload["artifact_id"]},
        invocation_id=continued.id,
    )
    assert "Private task reasoning." in result["text"]


async def test_original_evidence_does_not_include_child_private_messages(execution):
    runs, _, _, *_ = execution
    first, _, _ = await goal(
        execution,
        "first",
        "Build Aurora.",
        "Visible main conclusion.",
        private_answer="PRIVATE-CHILD-882",
    )
    current = await continue_goal(execution, first, "Return to Aurora.")
    prepared = await ContextAssembler(runs.database).for_run(
        current.id, binding("openai_chat").profile
    )
    assert "Visible main conclusion." in "\n".join(item.text for item in prepared.messages)
    assert "PRIVATE-CHILD-882" not in "\n".join(item.text for item in prepared.messages)


async def test_original_followup_alias_retrieves_a_goal_when_the_initial_goal_has_no_match(
    execution,
):
    runs, _, session_id, *_ = execution
    first, _, _ = await goal(execution, "first", "Build a console.")
    await goal(
        execution,
        "alias",
        "Call this console Moonstone-928 and keep events ordered.",
        development_id=first.development_id,
    )
    for index in range(13):
        await goal(execution, f"other-{index}", f"Unrelated delivery {index}")
    session = await ResourceService(runs.database).get_session(session_id)
    turn = request("Return to Moonstone-928.")
    configuration = await runs.prepare_configuration(session, turn)

    async def classify(schema, prepared, prompt, **kwargs):
        data = json.loads(prompt.split("\n", 1)[1])
        hits = data["history_search"]["local_matches"][first.development_id]
        assert any("Moonstone-928" in item["text"] and item["message_id"] for item in hits)
        return DevelopmentRouting(
            relation="continue", development_id=first.development_id, confidence=0.9
        ), Usage()

    runs.development_router_model = SimpleNamespace(generate=AsyncMock(side_effect=classify))
    decision = await route_development(runs, session, turn, configuration)
    assert decision.development_id == first.development_id
