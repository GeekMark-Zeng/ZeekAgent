"""Final delivery uses recorded conclusions without reopening the investigation."""

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.context.internal.runtime.final_response_context import (
    FinalResponseContext,
)
from zeekagent.adapters.engines.langgraph.execution.api.task_errors import TaskModelFailure


@pytest.mark.parametrize("report_key", ["checks", "reports"])
async def test_final_delivery_uses_current_item_evidence_after_a_superseded_repair(report_key):
    user = HumanMessage(content="Build the game and document its controls.")
    old = AIMessage(
        content="Delivery instructions are missing.",
        additional_kwargs={"zeek_workflow_output": {"run_id": "current", "stage": "fix"}},
    )
    final = HumanMessage(
        content="Deliver the recorded result.",
        additional_kwargs={"zeek_runtime_context": "final_response"},
    )
    checks = {
        "acceptance": {
            "report": {
                "status": "blocked",
                "summary": "One requirement still needs evidence.",
                "findings": [],
                "acceptance_items": [
                    {
                        "requirement": "Document controls",
                        "status": "passed",
                        "evidence": "Verified DELIVERY.md on disk.",
                    },
                    {
                        "requirement": "Restore input focus",
                        "status": "blocked",
                        "evidence": "Keyboard focus was unobserved.",
                    },
                ],
            }
        }
    }

    checks["old-check"] = {
        "stale": True,
        "report": {"status": "passed", "summary": "Obsolete browser result from an older build."},
    }

    async def handler(request):
        text = request.system_message.text
        assert "Verified DELIVERY.md on disk." in text
        assert "Keyboard focus was unobserved." in text
        assert old.text not in text
        assert "Obsolete browser result" not in text and "stale" in text
        assert user in request.messages and request.tools == []
        return ModelResponse(
            result=[AIMessage(content="Documented controls; keyboard focus remains unverified.")]
        )

    await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=[user, old, final],
            state={"verification_evidence": {report_key: checks}, "verification_status": "blocked"},
        ),
        handler,
    )


@pytest.mark.parametrize("changed", ["digest", "capture_config_digest", "input_paths", None])
async def test_current_pending_review_keeps_only_matching_observations(changed):
    snapshot = {"digest": "current", "capture_config_digest": "config"}
    gap = {
        **snapshot,
        "reasons": ["sensitive_behavior"],
        "observations": [{"process_ids": ["measured"], "observed": "220.1/s"}],
    }
    if changed:
        snapshot[changed] = "newer"
    user = HumanMessage(content="Measure throughput.")
    old = AIMessage(
        content="240.9/s",
        additional_kwargs={"zeek_workflow_output": {"run_id": "run", "stage": "implementation"}},
    )
    evidence = {
        "snapshot": snapshot,
        "pending_review": gap,
        "checks": {
            "acceptance": {"report": {"status": "blocked", "summary": old.text}, "stale": True}
        },
    }

    async def handle(request):
        text = request.system_message.text
        assert ("220.1/s" in text) is (changed is None)
        assert ("independent review" in text) is (changed is None)
        if not changed:
            assert "240.9/s" not in text and old not in request.messages
        assert user in request.messages and request.tools == []
        return ModelResponse(result=[AIMessage(content="Not independently accepted.")])

    await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=[user, old],
            state={"verification_evidence": evidence, "verification_status": "incomplete"},
        ),
        handle,
    )


@pytest.mark.parametrize(
    "checks", [{}, {"acceptance": {"stale": True, "report": {"status": "failed"}}}]
)
async def test_pending_review_without_eligible_observations_never_revives_a_superseded_answer(
    checks,
):
    snapshot = {"digest": "current", "capture_config_digest": "config", "input_paths": ["cli.py"]}
    user = HumanMessage(content="Measure throughput.")
    old = AIMessage(
        content="Old throughput 240.9/s",
        additional_kwargs={"zeek_workflow_output": {"run_id": "run", "stage": "implementation"}},
    )
    evidence = {
        "snapshot": snapshot,
        "pending_review": {**snapshot, "reasons": ["sensitive_behavior"], "observations": []},
        "checks": checks,
    }

    async def handle(request):
        assert old not in request.messages
        assert "240.9/s" not in request.system_message.text
        assert "independent review" in request.system_message.text
        assert user in request.messages and request.tools == []
        return ModelResponse(result=[AIMessage(content="Pending verification.")])

    await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=[user, old],
            state={"verification_evidence": evidence, "verification_status": "incomplete"},
        ),
        handle,
    )


async def test_late_refinement_does_not_erase_the_current_runs_original_delivery():
    def handoff(content, run_id):
        return AIMessage(
            content=content,
            additional_kwargs={
                "zeek_workflow_output": {"run_id": run_id, "stage": "implementation"}
            },
        )

    original = handoff("Created the three-level game with saved progress and controls.", "current")
    repair = handoff("Corrected the victory message.", "current")
    stale = handoff("An unrelated older project.", "older")
    messages = [
        stale,
        HumanMessage(content="Build a game."),
        original,
        HumanMessage(content="Also fix the victory label."),
        repair,
        AIMessage(content="The latest check passed with browser limitations."),
    ]

    async def handler(request):
        texts = [message.text for message in request.messages]
        assert original.text in texts
        assert repair.text in texts
        assert stale.text not in texts
        assert request.tools == []
        return ModelResponse(result=[AIMessage(content="The game is delivered, with limits.")])

    await FinalResponseContext().awrap_model_call(
        ModelRequest(model=FakeListChatModel(responses=[]), messages=messages), handler
    )


async def test_final_response_preserves_user_constraints_and_conclusions_without_raw_tools():
    original = [
        SystemMessage(content="Retained project constraints."),
        HumanMessage(content="Implement the requested behavior; preserve other files."),
        HumanMessage(
            content="Durable earlier facts.", additional_kwargs={"zeek_summary_artifact": "s"}
        ),
        AIMessage(content="An obsolete hypothesis."),
        AIMessage(content="", tool_calls=[{"name": "read_file", "args": {}, "id": "c"}]),
        ToolMessage(content="A large exploration result.", tool_call_id="c"),
        HumanMessage(content="Finish this version and list the browser limitation."),
        AIMessage(content="Delivered the module; process-1 passed.", id="delivery"),
        AIMessage(content="Verification incomplete: browser blocked.", id="verification"),
        HumanMessage(content="Summarize the recorded outcome."),
    ]

    async def handler(request):
        contents = [message.text for message in request.messages]
        assert "Implement the requested behavior; preserve other files." in contents
        assert "Finish this version and list the browser limitation." in contents
        assert "Durable earlier facts." in contents
        assert "Delivered the module; process-1 passed." in contents
        assert "Verification incomplete: browser blocked." in contents
        assert "An obsolete hypothesis." not in contents
        assert not any(isinstance(message, ToolMessage) for message in request.messages)
        assert request.tools == []
        return ModelResponse(
            result=[AIMessage(content="Delivered, with browser verification blocked.")]
        )

    response = await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]), messages=original, tools=[{"name": "run_shell"}]
        ),
        handler,
    )
    assert "blocked" in response.result[0].text
    assert len(original) == 10
    assert isinstance(original[5], ToolMessage)


async def test_final_response_keeps_compressed_memory_and_does_not_invent_a_delivery():
    memory = AIMessage(
        id=None, content="Earlier verified facts.", additional_kwargs={"zeek_summary_artifact": "s"}
    )

    async def handler(request):
        assert memory in request.messages
        assert [message.id for message in request.messages if message.id] == ["check"]
        return ModelResponse(result=[AIMessage(content="The required check remains blocked.")])

    await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=[
                memory,
                HumanMessage(content="Check only.", id=None),
                AIMessage(content="Blocked.", id="check"),
            ],
        ),
        handler,
    )


async def test_final_response_preserves_generated_message_ids_without_inventing_a_delivery():
    memory = AIMessage(
        content="Earlier verified facts.", additional_kwargs={"zeek_summary_artifact": "s"}
    )
    user = HumanMessage(content="Check only.")
    blocked = AIMessage(content="Blocked.", id="check")
    assert memory.id and user.id and memory.id != user.id
    expected = [memory.id, user.id, "check"]

    async def handler(request):
        assert request.messages == [memory, user, blocked]
        assert [message.id for message in request.messages] == expected
        return ModelResponse(result=[AIMessage(content="The required check remains blocked.")])

    await FinalResponseContext().awrap_model_call(
        ModelRequest(model=FakeListChatModel(responses=[]), messages=[memory, user, blocked]),
        handler,
    )


@pytest.mark.parametrize("origin", ["verification_repair", "acceptance_contract"])
async def test_final_delivery_drops_consumed_repair_but_preserves_user_and_verdict(origin):
    user = HumanMessage(content="Finish the requested game and reply in Spanish.")
    repair = HumanMessage(
        content="Repair instructions, obsolete findings and a large check implementation.",
        additional_kwargs={"zeek_runtime_context": origin},
    )
    progress = HumanMessage(
        content="Internal progress request: only describe the next check.",
        additional_kwargs={"zeek_runtime_context": "progress_reply"},
    )
    delivered = AIMessage(content="The changed behavior and focused checks are complete.")
    verdict = AIMessage(content="Verification passed; real-device input remains unverified.")
    original = [user, repair, progress, delivered, verdict]

    async def handler(request):
        assert request.messages == [user, delivered, verdict]
        assert original == [user, repair, progress, delivered, verdict]
        return ModelResponse(result=[AIMessage(content="Recorded delivery.")])

    await FinalResponseContext().awrap_model_call(
        ModelRequest(model=FakeListChatModel(responses=[]), messages=original), handler
    )


@pytest.mark.parametrize("with_system", [True, False])
async def test_finalization_keeps_real_user_as_user_and_conclusions_as_service_data(with_system):
    user = HumanMessage(content="Deliver this game; code and UI use English.")
    delivered = AIMessage(content="Created the requested game in its own directory.")
    verdict = AIMessage(content="Verification passed; native touch input remains unverified.")
    kickoff = HumanMessage(
        content="Summarize the completed work honestly; do not make more changes.",
        additional_kwargs={"zeek_runtime_context": "final_response"},
    )
    original = [user, delivered, verdict, kickoff]
    system = (
        SystemMessage(content="Retained permission and reply constraints.") if with_system else None
    )

    async def handler(request):
        assert request.messages == [user]
        assert request.system_message is not None
        assert kickoff.text in request.system_message.text
        assert delivered.text in request.system_message.text
        assert verdict.text in request.system_message.text
        if system:
            assert system.text in request.system_message.text
        assert original == [user, delivered, verdict, kickoff]
        assert request.tools == []
        return ModelResponse(result=[AIMessage(content="Recorded delivery.")])

    await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]), system_message=system, messages=original
        ),
        handler,
    )


PROTOCOL_REPLY = '<tool_call>{"name":"run_browser","arguments":{"calls":[]}}</tool_call>'
DSML_REPLY = (
    '<\uff5cDSML\uff5c calls> <\uff5cDSML\uff5c invoke name="run_browser">'
    '{"calls":[]} </\uff5cDSML\uff5c invoke> </\uff5cDSML\uff5c calls>'
)
ASCII_DSML_REPLY = (
    '<|DSML|function_calls><|DSML|invoke name="run_browser">'
    '{"calls":[]}</|DSML|invoke></|DSML|function_calls>'
)
PROTOCOL_REPLIES = [
    PROTOCOL_REPLY,
    DSML_REPLY,
    ASCII_DSML_REPLY,
    DSML_REPLY.replace("\uff5c", "\uff5c\uff5c"),
    ASCII_DSML_REPLY.replace("|", "||"),
]


@pytest.mark.parametrize("protocol_reply", PROTOCOL_REPLIES)
async def test_protocol_only_handoff_is_not_a_recorded_delivery_conclusion(protocol_reply):
    user = HumanMessage(content="Deliver the board and state remaining limitations.")
    handoff = AIMessage(content=protocol_reply)
    kickoff = HumanMessage(
        content="Summarize the recorded outcome without new actions.",
        additional_kwargs={"zeek_runtime_context": "final_response"},
    )

    async def handler(request):
        assert protocol_reply not in str(request.messages)
        assert "DSML" not in request.system_message.text
        assert "<tool_call>" not in request.system_message.text
        assert user in request.messages
        return ModelResponse(result=[AIMessage(content="Saved; visual review remains unverified.")])

    await FinalResponseContext().awrap_model_call(
        ModelRequest(model=FakeListChatModel(responses=[]), messages=[user, handoff, kickoff]),
        handler,
    )


@pytest.mark.parametrize("protocol_reply", PROTOCOL_REPLIES)
async def test_protocol_text_is_corrected_as_prose_without_executing_its_tool(protocol_reply):
    user = HumanMessage(content="Deliver the board; preserve files and state failed checks.")
    original = [user, AIMessage(content="The drag check still fails.")]
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        assert not request.tools
        assert user in request.messages
        if calls == 1:
            return ModelResponse(result=[AIMessage(content=protocol_reply)])
        assert calls == 2
        assert "not executed" in request.messages[-1].text
        assert "language" in request.messages[-1].text
        return ModelResponse(
            result=[AIMessage(content="The board is saved; drag verification failed.")]
        )

    result = await FinalResponseContext().awrap_model_call(
        ModelRequest(model=FakeListChatModel(responses=[]), messages=original), handler
    )
    assert calls == 2
    assert result.result[-1].text == "The board is saved; drag verification failed."
    assert original[1].text == "The drag check still fails."
    assert len(original) == 2


@pytest.mark.parametrize("protocol_reply", PROTOCOL_REPLIES)
async def test_protocol_reply_correction_is_bounded_and_preserves_progress(protocol_reply):
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        assert not request.tools
        return ModelResponse(result=[AIMessage(content=protocol_reply)])

    with pytest.raises(TaskModelFailure) as caught:
        await FinalResponseContext().awrap_model_call(
            ModelRequest(
                model=FakeListChatModel(responses=[]), messages=[HumanMessage(content="Deliver.")]
            ),
            handler,
        )
    assert calls == 3
    assert caught.value.diagnostic.code == "model_reply_invalid"
    assert caught.value.diagnostic.details["recovery"] == "resume_same_task"


@pytest.mark.parametrize("protocol_reply", PROTOCOL_REPLIES)
async def test_quoted_protocol_example_remains_a_valid_explanation(protocol_reply):
    answer = "A protocol example:\n```xml\n" + protocol_reply + "\n```"
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        return ModelResponse(result=[AIMessage(content=answer)])

    result = await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]), messages=[HumanMessage(content="Explain XML.")]
        ),
        handler,
    )
    assert result.result[-1].text == answer
    assert calls == 1


async def test_declared_structured_output_keeps_its_existing_format_recovery_owner():
    contract = ToolStrategy(
        {
            "title": "WorkflowResult",
            "type": "object",
            "properties": {"result": {"type": "string"}},
            "required": ["result"],
        }
    )
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        assert request.response_format is contract
        return ModelResponse(result=[AIMessage(content=PROTOCOL_REPLY)])

    result = await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=[HumanMessage(content="Return the workflow's declared result.")],
            response_format=contract,
        ),
        handler,
    )
    assert calls == 1
    assert result.result[-1].text == PROTOCOL_REPLY
