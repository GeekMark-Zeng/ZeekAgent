"""Exercise a real repair of a new unit after two separate independent findings."""

import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_harness_tools import names, replies
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_pipeline import configure, schema_name
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.domain.runs import TurnCreate

REQUEST = "Implement valid_hour in hours.py accepting exactly integer hours from 0 to 23."
TESTS = """import unittest
from hours import valid_hour


class Hours(unittest.TestCase):
    def test_ordinary(self):
        self.assertTrue(valid_hour(15))

    def test_bounds(self):
        self.assertFalse(valid_hour(24))
        self.assertFalse(valid_hour(-1))
        self.assertTrue(valid_hour(0))
        self.assertTrue(valid_hour(23))
"""
FILES = ["hours.py", "test_hours.py"]


def program(version: int) -> str:
    rule = ["hour <= 24", "hour < 24", "0 <= hour < 24"][version]
    return f"def valid_hour(hour):\n    return type(hour) is int and {rule}\n"


@pytest.mark.parametrize("require_fresh,decline", [(False, False), (True, False), (True, True)])
async def test_two_independent_findings_close_only_with_allowed_current_evidence(
    execution, tmp_path, require_fresh, decline
):
    runs, driver, *_ = execution
    driver.settings.working_copies.include = FILES
    session = await configure(execution, tmp_path, checks=[])
    (tmp_path / "project" / "test_hours.py").write_bytes(TESTS.encode())
    findings = []
    writes = 0
    last_edit = 0
    verified = set()
    latest = None
    plans = []
    reports = []
    final_checks = []

    async def respond(payload):
        nonlocal writes, last_edit, latest
        schema = schema_name(payload)
        available = names(payload) if payload.get("tools") else set()
        if schema == "IntentDecision":
            intent = decision()
            intent["independent_verification"] = require_fresh
            intent["acceptance_outcomes"][0]["requirement"] = REQUEST
            return json_stream(intent)
        closing = schema == "VerificationReport" and len(findings) == 2
        if closing:
            assert require_fresh and verified == {1, 2, 3}
            assert not available.intersection({"edit_file", "write_file", "run_shell"})
            if not replies(payload):
                return tool_stream(
                    [
                        (
                            "run_validation",
                            {
                                "program": "python",
                                "argv": ["-B", "-m", "unittest", "-v", "test_hours"],
                                "input_paths": FILES,
                            },
                        )
                    ]
                )
            current = replies(payload)[-1]
            assert current["exit_code"] == 0 and "test_bounds" in current["stderr"]
            final_checks.append(current["process_id"])
            if decline:
                return json_stream(
                    {
                        "status": "blocked",
                        "summary": "An independent condition remains unverified.",
                        "findings": [],
                        "affected_paths": [],
                        "dependency_paths": FILES,
                        "process_ids": final_checks,
                        "acceptance_items": [
                            {
                                "requirement": REQUEST,
                                "status": "blocked",
                                "evidence": "A boundary was not checked.",
                                "dependency_paths": FILES,
                                "process_ids": final_checks,
                            }
                        ],
                    }
                )
        if schema == "VerificationReport" and not closing:
            value = [24, -1][len(findings)]
            if not replies(payload):
                probe = f"from hours import valid_hour; print(valid_hour({value}))"
                return tool_stream(
                    [
                        (
                            "run_validation",
                            {
                                "program": "python",
                                "argv": ["-B", "-c", probe],
                                "input_paths": ["hours.py"],
                            },
                        )
                    ]
                )
            check = replies(payload)[-1]
            assert check["exit_code"] == 0 and check["stdout"].strip() == "True", check
            finding = f"The implementation accepted invalid hour {value}."
            findings.append(finding)
            item = {
                "requirement": REQUEST,
                "status": "failed",
                "evidence": finding,
                "process_ids": [check["process_id"]],
                "dependency_paths": ["hours.py"],
            }
            return json_stream(
                {
                    "status": "failed",
                    "summary": finding,
                    "findings": [finding],
                    "affected_paths": ["hours.py"],
                    "dependency_paths": ["hours.py"],
                    "process_ids": item["process_ids"],
                    "acceptance_items": [item],
                }
            )
        if (
            closing
            or schema == "PrimaryVerificationReport"
            or "PrimaryVerificationReport" in available
        ):
            assert latest and latest["exit_code"] == 0, latest
            assert "test_bounds" in latest["stderr"]
            if not closing:
                reports.append(latest["process_id"])
            proofs = final_checks if closing else reports
            item = {
                "requirement": REQUEST,
                "status": "passed",
                "evidence": "The current test_bounds rejects -1 and 24 and accepts 0 and 23.",
                "dependency_paths": FILES,
                "process_ids": proofs[:1],
                "scenario": {
                    "given": "The legal integers are 0 to 23 inclusive.",
                    "when": "Check both boundaries and both adjacent invalid values.",
                    "then": "Both endpoints are valid and the neighbors are invalid.",
                    "observed": "The four assertions all passed.",
                    "oracle": "Each integer belongs to the closed interval [0, 23] or is invalid.",
                    "assertions": [
                        {
                            "test_path": "test_hours.py",
                            "test_name": "test_hours.Hours.test_bounds",
                            "process_id": proofs[0],
                        }
                    ],
                },
            }
            return json_stream(
                {
                    "status": "passed",
                    "summary": "Both invalid hours now rejected.",
                    "findings": [],
                    "affected_paths": [],
                    "dependency_paths": FILES,
                    "process_ids": proofs[:1],
                    "acceptance_items": [item],
                }
            )
        if len(findings) == 2 and writes == 2:
            plans.append(str(payload["messages"]))
        if writes == len(findings) and writes < 3:
            args = {"path": "hours.py", "content": program(writes)}
            if writes:
                args["expected_digest"] = content_digest(program(writes - 1).encode())
            writes += 1
            return tool_stream([("write", args)])
        if writes > last_edit:
            last_edit = writes
            tests = "test_hours.Hours.test_ordinary" if writes < 3 else "test_hours"
            return tool_stream(
                [
                    (
                        "run",
                        {
                            "program": "python",
                            "argv": ["-B", "-m", "unittest", "-v", tests],
                            "input_paths": FILES,
                        },
                    )
                ]
            )
        if writes not in verified:
            latest = replies(payload)[-1]
            assert latest["exit_code"] == 0, latest
            verified.add(writes)
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": REQUEST}]},
            harness_mode="sim",
            development_action="new",
        ),
        "repair-closure",
    )
    await driver.execute(await runs.claim("repair-test"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", (run.reason, findings, writes, verified)
    assert len(findings) == 2 and len(plans) == 1
    assert '"fresh_independent_review_required":' + json.dumps(require_fresh) in plans[0]
    assert verified == {1, 2, 3}
    assert reports == [latest["process_id"]]
    phase = next(phase for phase in reversed(run.phases) if phase.phase == "verify")
    # Finalization must report the second actual correction in its durable phase history.
    assert phase.iteration == 2
    assert [(f.iteration, f.status) for f in run.phases if f.phase == "fix"] == [
        (1, "completed"),
        (2, "completed"),
    ]
    if require_fresh:
        assert len(final_checks) == 1 and final_checks[0] != reports[0]
        assert phase.status == ("failed" if decline else "completed"), phase.details.get(
            "completion_reason"
        )
        assert phase.details["verification_policy"]["admissions_used"] == 3
        assert phase.details["verification_route"]["executor"] == "independent_final"
        assert phase.details["verification_executor"] == "independent"
        assert phase.details["reports"]["acceptance"]["report"]["process_ids"] == final_checks
        return
    assert phase.details["verification_policy"]["admissions_used"] == 2
    assert phase.status == "completed", phase.details.get("completion_reason")
    assert phase.details["verification_route"]["reasons"] == ["review_limit_main_closure"]
    assert phase.details["reports"]["acceptance"]["report"]["process_ids"] == reports
