"""Selected required checks cannot be waived by a model or a final response."""

import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, document_decision, json_stream
from tests.runtime.test_verification_graph import document_report, report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.storage.internal.persistence.development_repository import get_development
from zeekagent.domain.runs import PhaseSummary


@pytest.mark.parametrize("observed", [False, True])
async def test_requested_review_without_changes_still_requires_direct_evidence(
    execution, tmp_path, observed
):
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Review the existing file."}],
        max_repairs=0,
    )
    configuration = json.loads(execution[4].read_text())
    configuration["settings"]["pipeline"]["intent"] = "always"
    execution[4].write_text(json.dumps(configuration))
    calls = 0

    async def respond(payload):
        nonlocal calls
        calls += 1
        if calls == 1:
            return json_stream(document_decision())
        if schema_name(payload) == "VerificationReport":
            if observed and not any(item["role"] == "tool" for item in payload["messages"]):
                return tool_stream([("read_file", {"path": "file.txt"})])
            return json_stream(document_report(dependencies=["file.txt"]))
        if calls == 2:
            return tool_stream([("read_file", {"path": "file.txt"})])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    phase = next(item for item in run.phases if item.phase == "verify")
    assert phase.details["original_paths"] == []
    assert phase.details["reports"]["review"]["report"]["status"] == (
        "passed" if observed else "blocked"
    )


@pytest.mark.parametrize("required", [True, False])
async def test_only_explicitly_optional_checks_may_be_skipped(execution, tmp_path, required):
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "tests",
                "stage": "test",
                "requires_process": True,
                "required": required,
                "instructions": "Run the relevant test command.",
            }
        ],
        max_repairs=0,
    )
    calls = 0

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "app.py", "content": "value = 1\n"})])
        if schema_name(payload) == "VerificationReport":
            return json_stream({**report("skipped"), "summary": "No runner was available."})
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    result = verify.details["reports"]["tests"]
    assert result["required"] is required
    assert result["report"]["status"] == ("blocked" if required else "skipped")
    assert verify.details["required_checks"] == (["tests"] if required else [])


@pytest.mark.parametrize("failure", ["skipped", "missing"])
async def test_completion_rejects_missing_or_skipped_required_evidence(execution, failure):
    runs, driver, session, *_ = execution
    await accept(
        runs,
        session,
    )
    source = await runs.claim("completion-gate")
    reports = (
        {"tests": {"required": True, "report": {"status": "skipped"}}}
        if failure == "skipped"
        else {}
    )
    await driver.journal.phase(
        source.id,
        source.generation,
        PhaseSummary(
            phase="verify",
            status="completed",
            details={"required_checks": ["tests"], "reports": reports},
        ),
    )
    await runs.finish(source.id, source.generation, "succeeded")
    async with runs.database.engine.connect() as connection:
        development = await get_development(connection, source.development_id)
    assert development.status == "paused"


async def test_disabled_selector_is_nonapplicable_without_model_waiver(execution, tmp_path):
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "tests",
                "stage": "test",
                "paths": ["src/**"],
                "instructions": "Verify source changes.",
            }
        ],
    )
    calls = 0

    async def respond(payload):
        nonlocal calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        calls += 1
        assert schema_name(payload) != "VerificationReport"
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Guide"})])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded"
    assert not any(phase.details.get("reports") for phase in run.phases)
