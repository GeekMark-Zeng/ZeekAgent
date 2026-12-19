"""The ordinary review limit must settle a mandatory main-agent evidence report."""

import hashlib

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.storage.api.execution_repository import get_invocation
from zeekagent.adapters.storage.internal.persistence.development_repository import get_development


def outcome(status, path="guide.md"):
    return {
        "status": status,
        "user_answer": "The current guide was checked against the requested result.",
        "summary": "Observed the current required guide content.",
        "findings": ["The required guide content still needs correction."]
        if status == "failed"
        else [],
        "affected_paths": [path],
        "dependency_paths": [path],
        "process_ids": [],
        "acceptance_items": [
            {
                "requirement": "The guide contains the required final result.",
                "status": status,
                "evidence": "Read the actual guide content from the assigned copy.",
                "evidence_kind": "inspection",
                "dependency_paths": [path],
                "process_ids": [],
            }
        ],
    }


@pytest.mark.parametrize(
    "collected_status",
    ["passed", "blocked", "business_risk", "security_risk", "security_blocked", "invalid_format"],
)
async def test_main_finalization_collects_evidence_after_prose_without_a_third_review(
    execution, tmp_path, collected_status
):
    session = await configure(execution, tmp_path, checks=[])
    main_calls = 0
    review_calls = 0
    collections = 0

    async def respond(payload):
        nonlocal main_calls, review_calls, collections
        names = {tool["function"]["name"] for tool in payload.get("tools", [])}
        schema = schema_name(payload)
        if schema == "IntentDecision":
            return json_stream(
                {
                    **decision("question"),
                    "verification_risks": ["data_integrity"]
                    if collected_status == "business_risk"
                    else ["isolation"]
                    if collected_status.startswith("security_")
                    else [],
                }
            )
        if schema == "PrimaryVerificationReport" or "PrimaryVerificationReport" in names:
            collections += 1
            assert review_calls == 4
            assert not names.intersection(
                {"write_file", "run_browser", "run_validation", "spawn_agent_task"}
            )
            value = outcome("passed" if collected_status.endswith("risk") else collected_status)
            if collected_status == "security_blocked":
                value = outcome("blocked")
            if collected_status == "invalid_format":
                value = {"invalid": "The report is not a valid outcome."}
            return (
                tool_stream([("PrimaryVerificationReport", value)]) if names else json_stream(value)
            )
        if schema == "VerificationReport":
            review_calls += 1
            if review_calls % 2:
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(outcome("failed"))
        main_calls += 1
        if main_calls in {1, 3, 5}:
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "guide.md",
                            "content": "Final result." if main_calls == 5 else str(main_calls),
                            **(
                                {
                                    "expected_digest": "sha256:"
                                    + hashlib.sha256(
                                        ("1" if main_calls == 3 else "3").encode()
                                    ).hexdigest()
                                }
                                if main_calls != 1
                                else {}
                            ),
                        },
                    )
                ]
            )
        if main_calls == 6:
            return tool_stream([("read_file", {"path": "guide.md"})])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert collections == (
        3
        if collected_status == "invalid_format"
        else 2
        if collected_status in {"blocked", "business_risk", "security_blocked"}
        else 1
    )
    assert review_calls == 4
    verify = next(phase for phase in reversed(run.phases) if phase.phase == "verify")
    assert verify.details["verification_policy"]["admissions_used"] == 2
    assert verify.details["verification_route"]["submission_source"] == "service_collection"
    reasons = verify.details["verification_route"]["reasons"]
    if collected_status == "business_risk":
        from zeekagent.verification.behavior_coverage import (
            DATA_REQUIREMENTS,
        )

        assert "sensitive_behavior" not in reasons
        assert reasons == ["main_report_incomplete"]
        assert verify.details["verification_route"]["proposed_status"] == "blocked"
        unresolved = verify.details["reports"]["acceptance"]["report"]["acceptance_items"]
        assert any(
            item.get("required", True) and item["status"] == "blocked" for item in unresolved
        )
        assert {item.requirement for item in DATA_REQUIREMENTS} <= {
            item["requirement"] for item in unresolved if item["status"] == "blocked"
        }
        assert verify.details["verification_route"]["gate_recovery_rounds"] == 1
    if collected_status == "security_blocked":
        assert "main_report_incomplete" in reasons
        assert "sensitive_behavior" in reasons
        assert "independent review" in verify.details["completion_reason"]
    if collected_status == "security_risk":
        assert "sensitive_behavior" in reasons
        assert "independent review" in verify.details["completion_reason"]
        assert "stable file snapshot" not in verify.details["completion_reason"]
        final_request = str(execution[3][-1])
        assert "sensitive_behavior" in final_request
        assert "The current revision still requires independent review." in final_request
        assert "The required guide content still needs correction." not in final_request
    if collected_status == "blocked":
        assert verify.details["verification_route"]["gate_recovery_rounds"] == 1
        report = verify.details["reports"]["acceptance"]
        async with execution[0].database.engine.connect() as connection:
            source = await get_invocation(connection, report["invocation_id"])
        assert source.run_id == run.id
        assert source.kind == "main_agent"
        assert report["report"]["acceptance_items"][0]["status"] == "blocked"
        assert (
            report["report"]["acceptance_items"][0]["requirement"]
            == (outcome("blocked")["acceptance_items"][0]["requirement"])
        )
    assert verify.details["reports"]["acceptance"]["report"]["status"] == (
        "passed"
        if collected_status == "passed"
        else "blocked"
        if collected_status in {"blocked", "business_risk", "security_blocked"}
        else "failed"
    )
    if collected_status == "passed":
        item = verify.details["reports"]["acceptance"]["report"]["acceptance_items"][0]
        assert item["criterion_id"].startswith("criterion:")
        assert item["requirement"] == outcome("failed")["acceptance_items"][0]["requirement"]
    async with execution[0].database.engine.connect() as connection:
        development = await get_development(connection, run.development_id)
    assert development.status == ("completed" if collected_status == "passed" else "paused")
