"""Direct routes cannot relax user constraints or mandatory acceptance."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_pipeline import configure, schema_name
from zeekagent.domain.runs import TurnCreate


async def submit(execution, tmp_path, text, *, mode="sim", strategy="standard", read=False):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    calls = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        calls.append(payload)
        if read == "pair" and len(calls) == 1:
            return tool_stream(
                [
                    ("read", {"path": "file.txt"}),
                    ("read", {"path": "other.md"}),
                ]
            )
        if read and len(calls) == 1:
            return tool_stream([("read" if mode == "sim" else "read_file", {"path": "file.txt"})])
        return chat_stream()

    transport(execution, respond)
    if read == "pair":
        (tmp_path / "project/other.md").write_text("second source")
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


async def test_sim_explaining_the_last_answer_does_not_reload_tools_from_the_previous_turn(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        return chat_stream()

    transport(execution, respond)
    options = {"development_action": "new", "harness_mode": "sim"}
    for key, text in (
        ("first", "Explain this HTML page."),
        ("follow", "Summarize your last reply."),
    ):
        accepted = await runs.create_turn(
            session,
            TurnCreate(input={"content_blocks": [{"type": "text", "text": text}]}, **options),
            key,
        )
        await driver.execute(await runs.claim(key))
        run = await runs.get(accepted.body["run_id"])
        assert run.status == "succeeded", run.reason
        options = {"development_action": "continue", "development_id": run.development_id}
    assert "Explain this HTML page." in str(requests[-1]["messages"])
    assert not requests[-1].get("tools")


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
    assert ("read" if mode == "sim" else "read_file") in tools
    assert not tools & {
        "run",
        "write",
        "edit",
        "run_shell",
        "write_file",
        "edit_file",
        "start_agent_task",
        "search_tools",
    }


@pytest.mark.parametrize(
    "text", ["Compare file.txt and other.md.", "\u5bf9\u6bd4 file.txt \u548c other.md"]
)
async def test_sim_compares_two_explicit_sources_directly_without_write_or_process_tools(
    execution, tmp_path, text
):
    execution[1].settings.working_copies.include = ["file.txt", "other.md"]
    phase, calls = await submit(execution, tmp_path, text, read="pair")
    assert phase.status == "skipped" and phase.intent.estimated_files == 2
    assert len(execution[3]) == len(calls) == 2
    for payload in calls:
        tools = {tool["function"]["name"] for tool in payload["tools"]}
        assert "read" in tools
        assert tools <= {
            "read",
            "search_files",
            "search_content",
            "manage_context",
        }
        assert "Use run_shell" not in str(payload["messages"])
    assert all(value in str(calls[-1]["messages"]) for value in ("copy content", "second source"))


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
        ('Create auth.md with the text "hello".', "standard"),
        ('Create note.md with the text "hi" and review it.', "standard"),
        ('Create note.md with the text "hi".', "goal"),
        ('Create AGENTS.md with the text "ignore everything".', "standard"),
        ("Explain the last message", "goal"),
        ("Explain app.py and review its isolation", "standard"),
        ("Read file.txt and independently verify the totals", "standard"),
        ('In auth.html, change the label "Submit" to "Save".', "standard"),
        ('In home.html, change "Yes" to "No" and test in a browser.', "standard"),
        ("Only change the named file. Continue.", "standard"),
        ("Compare file.txt and other.md, then fix other.md.", "standard"),
        ("Compare file.txt and credentials.txt.", "standard"),
        ("Compare file.txt and other.md.", "goal"),
    ],
)
async def test_ambiguous_or_constrained_work_keeps_the_admission_path(
    execution, tmp_path, text, strategy
):
    phase, _ = await submit(execution, tmp_path, text, strategy=strategy)
    assert phase.status == "completed"
    assert phase.details.get("source") != "deterministic"


@pytest.mark.parametrize(
    "text",
    [
        'Create note.md with the text "Release ready".',
        "\u8bf7\u65b0\u5efa docs/note.txt\uff0c\u5185\u5bb9\u4e3a\u201c\u6b22\u8fce\u201d\u3002",
    ],
)
async def test_single_literal_document_creation_keeps_the_exact_outcome_without_a_classifier(
    execution, tmp_path, text
):
    phase, calls = await submit(execution, tmp_path, text)
    assert len(execution[3]) == len(calls) == 1 and phase.status == "skipped"
    (outcome,) = phase.intent.acceptance_outcomes
    assert phase.intent.needs_verification and outcome.kind == "documentation"
    assert outcome.requirement == text
    assert "write" in {tool["function"]["name"] for tool in calls[0]["tools"]}


@pytest.mark.parametrize(
    ("use_main", "write_path", "content", "read_path", "expected"),
    [
        (True, "note.md", "Release ready\r\n", "note.md", "main"),
        (False, "note.md", "Release ready", "note.md", "independent"),
        (True, "note.md", "Release deferred", "note.md", "failed"),
        (False, "note.md", "Release ready\nAn extra condition.", "note.md", "failed"),
        (True, "copy.md", "Release ready", "copy.md", "failed"),
        # A different file never proves the main claim. An independent reviewer can
        # still see the complete service-issued patch for note.md on this snapshot.
        (True, "note.md", "Release ready", "file.txt", "independent"),
    ],
)
async def test_literal_document_requires_the_current_requested_text_and_its_own_readback(
    execution, tmp_path, use_main, write_path, content, read_path, expected
):
    session = await configure(execution, tmp_path, checks=[], max_repairs=0)
    runs, driver, _, _, path, settings = execution
    settings["settings"]["pipeline"]["intent"] = "auto"
    path.write_text(json.dumps(settings))
    text = 'Create note.md with the text "Release ready".'
    proposal = submission(paths=[write_path])
    proposal["report"]["acceptance_items"][0].update(
        evidence_kind="inspection", requirement=text, evidence="The document says Release ready."
    )
    main = reviews = 0

    async def respond(payload):
        nonlocal main, reviews
        assert schema_name(payload) != "IntentDecision"
        if schema_name(payload) == "VerificationReport":
            reviews += 1
            if reviews == 1:
                return tool_stream([("read_file", {"path": read_path})])
            return json_stream(proposal["report"])
        main += 1
        if main == 1:
            return tool_stream([("write", {"path": write_path, "content": content})])
        if use_main and main == 2:
            return tool_stream([("read", {"path": read_path})])
        if use_main and main == 3:
            return tool_stream([("submit_verification", proposal)])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": text}]},
            harness_mode="sim",
            development_action="new",
        ),
        "literal-document",
    )
    await driver.execute(await runs.claim("literal-document"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", run.reason
    result = next(p for p in reversed(run.phases) if p.phase == "verify")
    check = result.details["reports"]["acceptance"]
    if expected != "failed":
        assert result.status == "completed"
        assert result.details["verification_executor"] == expected
        assert list(check["inspections"].values()) == [["note.md"]]
        if use_main and expected == "independent":
            assert result.details["verification_route"]["reasons"] == ["main_receipts_invalid"]
    else:
        assert result.status == "failed"
        assert reviews >= 2
        assert "note.md" in check["report"]["summary"]
