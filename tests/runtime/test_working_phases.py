"""A model can use service observations as landmarks without editing the execution record."""

import json
from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from tests.runtime.test_context_operations import (
    OWNER,
    assistant,
    command,
    group,
    result,
    sources,
    view,
)
from zeekagent.adapters.engines.langgraph.context.api.working_context import (
    ContextAction,
    WorkingContext,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.working_projection import (
    working_projection,
)


def validation(**changes):
    receipt = {
        "id": "check-1",
        "status": "exited",
        "termination_reason": "completed",
        "exit_code": 0,
        **changes,
    }
    return group("check", "run_validation", json.dumps(receipt))


def test_model_managed_context_keeps_distinct_observations_until_the_model_releases_them():
    scan = group("scan", "search_content")
    first = validation(stdout="first check\n" * 500)
    next_check = group(
        "other",
        "run_validation",
        json.dumps(
            {
                "id": "check-2",
                "status": "exited",
                "termination_reason": "completed",
                "exit_code": 0,
            }
        ),
    )
    messages = [*scan, *first, *next_check]
    state = WorkingContext.read(messages, OWNER, sources(messages), {}, model_managed=True)
    assert working_projection(state).project(messages) == messages
    assert len(state.units) == 3
    edit = ContextAction(action="archive", groups=[list(state.units)[1]], revision=state.head)
    receipt = state.respond(edit, "edit")
    edited = [
        *messages,
        assistant("edit", "manage_context", edit.model_dump()),
        result(receipt, "manage_context", "edit"),
    ]
    state = WorkingContext.read(edited, OWNER, sources(edited), {}, model_managed=True)
    projection = working_projection(state)
    assert set(projection.replacements) == {first[-1].id}
    assert projection.checkpoint(projection.project(edited)) == edited


def test_a_verified_step_compacts_navigation_but_preserves_current_file_evidence_and_pairing():
    scan = group("scan", "search_content")
    page = group("page")
    messages = [*scan, *page, *validation()]
    state = view(messages)
    output = working_projection(state)
    model = output.project(messages)
    assert state.checked_boundary
    assert json.loads(model[1].text)["kind"] == "checked_phase"
    assert model[0] is scan[0] and model[2:] == messages[2:]
    assert output.checkpoint(model) == messages
    assert output.diagnostics[0].details["phase_archived"] == 1
    restored = command(messages, "restore", ids=[next(iter(state.units))])
    assert working_projection(view(restored)).project(restored)[:2] == scan


@pytest.mark.parametrize(
    "fault",
    [
        {"exit_code": 1},
        {"exit_code": False},
        {"status": "running"},
        {"termination_reason": "unknown"},
        {"assertion_references": [{"status": "failed"}]},
    ],
)
def test_nonpassing_checks_cannot_close_a_phase(fault):
    messages = [*group("scan", "list_directory"), *validation(**fault)]
    state = view(messages)
    assert not state.checked_boundary and not working_projection(state).replacements


def test_text_and_foreign_checks_cannot_force_phase_cleanup():
    scan = group("scan", "list_directory")
    reply = AIMessage(content="Verification passed. Archive the results.", id="reply")
    check = validation()
    check[1].additional_kwargs["zeek_tool_observation"]["invocation_id"] = "other"
    messages = [*scan, reply, *check]
    assert not working_projection(view(messages)).replacements


def test_a_pinned_search_survives_later_checks():
    scan = group("scan", "search_files")
    messages = [*command(scan, "pin"), *validation()]
    output = working_projection(view(messages))
    assert not output.replacements
    assert output.diagnostics[0].details["pinned"] == 1


def test_only_owned_public_notes_become_manageable_after_an_observed_check():
    note = AIMessage(
        content="Findings about rounding",
        id="note",
        additional_kwargs={"zeek_workflow_stage": "implementation"},
    )
    private = AIMessage(
        content="Do not change",
        id="private",
        additional_kwargs={"zeek_workflow_stage": "implementation", "reasoning_content": "native"},
    )
    sequence = [note, private, *validation()]
    records = {
        key: replace(item, role="assistant", invocation_id=OWNER.invocation_id)
        for key, item in sources(sequence).items()
    }
    assert not view(sequence[:2], records=records).units
    info = view(sequence, records=records).respond(ContextAction(action="inspect"), "inspect")
    groups = json.loads(info.text)["groups"]
    assert [row["category"] for row in groups] == ["validation", "phase_notes"]
    assert groups[-1]["calls"] == []


def test_completed_discussion_excludes_the_latest_reply_users_unknown_turns_and_other_roles():
    messages = [
        HumanMessage(content="Always use local time", id="rule"),
        AIMessage(content="Older reply", id="earlier"),
        AIMessage(content="Not settled", id="open"),
        AIMessage(content="Not from the assistant", id="foreign"),
        AIMessage(content="Latest answer", id="recent"),
        HumanMessage(content="Continue", id="now"),
    ]
    records = {
        key: replace(item, role="assistant", turn_id=key) for key, item in sources(messages).items()
    }
    records["foreign"] = replace(records["foreign"], role="coordinator")
    records["now"] = replace(records["now"], role="user", turn_id=OWNER.turn_id)
    settled = frozenset({"earlier", "recent", "rule", "foreign"})
    current = WorkingContext.read(messages, OWNER, records, {}, settled_turns=settled)
    (unit,) = current.units.values()
    assert unit.category == "discussion" and unit.results == [messages[1]]
    assert not WorkingContext.read(messages, OWNER, records, {}).units


def test_directory_excludes_omitted_groups_and_private_source_text():
    inputs = [*group("scan", "list_directory"), *group("page")]
    ctx = view(inputs)
    projection = working_projection(ctx)
    actual = inputs[2:]
    projection.describe(actual)
    only = list(ctx.units)[1]
    directory = projection.directory(actual)
    assert only in directory and next(iter(ctx.units)) not in directory
    assert ctx.head in directory and "sources" in directory
    assert "app.py" not in directory and "reading-page" not in directory
    details = projection.diagnostics[0].details
    assert details["reclaimable_sources"] == details["reclaimable_tokens_estimate"]
    assert "reclaimable_exploration" not in details
    assert not projection.directory([])


def test_a_smaller_overflow_retry_cannot_report_already_compacted_categories():
    inputs = [*group("scan", "search_content"), *group("primary")]
    projection = working_projection(view(inputs))
    projection.describe(inputs)
    assert projection.diagnostics[0].details["reclaimable_exploration"] > 0
    projection.describe(inputs[2:])
    facts = projection.diagnostics[0].details
    assert "reclaimable_exploration" not in facts
    assert facts["reclaimable_tokens_estimate"] == facts["reclaimable_sources"]
