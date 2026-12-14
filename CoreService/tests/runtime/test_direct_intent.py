"""Direct routes cannot relax user constraints or mandatory acceptance."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.domain.runs import TurnCreate


async def submit(execution, tmp_path, text, *, mode="sim", strategy="standard", read=False):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    calls = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        calls.append(payload)
        if read and len(calls) == 1:
            return tool_stream([("read_file", {"path": "file.txt"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": text}]},
            harness_mode=mode,
            verification_strategy=strategy,
            development_action="new",
        ),
        "direct",
    )
    await driver.execute(await runs.claim("short-path"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", run.reason
    phase = next(p for p in run.phases if p.phase == "intent")
    return phase, calls


@pytest.mark.parametrize("mode", ["standard", "sim"])
async def test_an_exact_request_for_the_previous_answer_uses_one_tool_free_call(
    execution, tmp_path, mode
):
    phase, calls = await submit(execution, tmp_path, "Explain the previous answer.", mode=mode)
    assert phase.status == "skipped"
    assert len(execution[3]) == len(calls) == 1
    assert not calls[0].get("tools")


@pytest.mark.parametrize("mode", ["standard", "sim"])
async def test_a_simple_file_question_goes_directly_to_controlled_reading(
    execution, tmp_path, mode
):
    phase, calls = await submit(
        execution, tmp_path, "Read file.txt and summarize it.", mode=mode, read=True
    )
    assert phase.status == "skipped"
    assert len(execution[3]) == len(calls) == 2
    assert "copy content" in str(calls[-1]["messages"])
    tools = {tool["function"]["name"] for tool in calls[0]["tools"]}
    assert "read_file" in tools
    assert not tools & {"run_shell", "write_file", "edit_file", "start_agent_task", "search_tools"}


@pytest.mark.parametrize(
    "text",
    [
        'In home.html, change the button label "Submit" to "Save".',
        "\u628a home.html \u4e2d\u7684\u6309\u94ae\u6587\u6848"
        "\u201c\u786e\u5b9a\u201d\u6539\u6210\u201c\u4fdd\u5b58\u201d",
    ],
)
async def test_explicit_button_replacement_freezes_a_rendered_acceptance_requirement(
    execution, tmp_path, text
):
    phase, _ = await submit(execution, tmp_path, text)
    assert phase.status == "skipped"
    assert phase.intent.needs_verification
    (outcome,) = phase.intent.acceptance_outcomes
    assert outcome.requirement == text and outcome.kind == "appearance"


@pytest.mark.parametrize(
    ("text", "strategy"),
    [
        ("Explain the last message", "goal"),
        ("Explain app.py and review its isolation", "standard"),
        ("Read file.txt and independently verify the totals", "standard"),
        ('In auth.html, change the label "Submit" to "Save".', "standard"),
        ('In home.html, change "Yes" to "No" and test in a browser.', "standard"),
        ("Only change the named file. Continue.", "standard"),
    ],
)
async def test_ambiguous_or_constrained_work_keeps_the_admission_path(
    execution, tmp_path, text, strategy
):
    phase, _ = await submit(execution, tmp_path, text, strategy=strategy)
    assert phase.status == "completed"
    assert phase.details.get("source") != "deterministic"
