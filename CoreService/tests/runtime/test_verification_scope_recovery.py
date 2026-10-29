"""Broad observations keep report facts and cannot become narrowly reusable evidence."""

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import Backend, execute, report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.runtime.verification_evidence import invalidated


def item_report():
    return {
        **report("failed", dependencies=["guide.md"]),
        "affected_paths": ["guide.md"],
        "acceptance_items": [
            {
                "requirement": "Explain the procedure",
                "status": "failed",
                "evidence": "The procedure is missing.",
                "dependency_paths": ["guide.md"],
                "process_ids": [],
            }
        ],
    }


async def test_broad_verification_preserves_item_facts_without_crashing(execution, tmp_path):
    session = await configure(execution, tmp_path, max_repairs=0)
    checks = 0

    async def respond(payload):
        nonlocal checks
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if len(execution[3]) == 2:
            return tool_stream([("write_file", {"path": "guide.md", "content": "A guide."})])
        if schema_name(payload) == "VerificationReport":
            checks += 1
            if checks == 1:
                return tool_stream([("list_directory", {"path": "."})])
            return json_stream(item_report())
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    value = VerificationReport.model_validate(verify.details["reports"]["review"]["report"])
    assert value.status == "failed" and value.findings == item_report()["findings"]
    assert value.acceptance_items[0].evidence == "The procedure is missing."
    assert value.acceptance_items[0].dependency_paths == []
    assert checks == 2


async def test_saved_unscoped_items_resume_assessment_without_repeating_checks():
    async def check(backend, selected, state):
        return {**item_report(), "dependency_paths": [], "affected_paths": []}

    backend = Backend(check)
    backend.max_repairs = 0
    result = await execute(backend, [("review", "review")])
    assert result["status"] == "incomplete"
    assert backend.calls == ["review"]
    value = VerificationReport.model_validate(result["reports"]["review"]["report"])
    assert value.status == "failed"
    assert value.acceptance_items[0].dependency_paths == []


def test_unscoped_report_invalidates_on_changes_outside_its_finding_paths():
    value = VerificationReport.model_validate({**report("failed"), "dependency_paths": []})
    assert invalidated(value, ["other.py"])
    assert not invalidated(value, [])
