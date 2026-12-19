"""Passing evidence for one outcome must not silently cover an unexecuted outcome."""

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run
from zeekagent.domain.verification import AcceptanceEvidence, VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    command_assertion_support,
    coverage_checks,
    coverage_input_paths,
    enforce_behavior_coverage,
)
from zeekagent.modules.agent.internal.verification.verification_evidence import validate_receipts
from zeekagent.modules.agent.internal.verification.verification_reuse import reusable_processes


def test_command_citation_candidates_exclude_implementation_and_standalone_benchmark():
    source = "checks/test_booking.py"
    support = command_assertion_support(
        {"closed_input_paths": ["booking.py", source, "benchmark.py", "README.md"]}
    )
    assert support["kind"] == "named_test_inputs"
    assert support["candidate_paths"] == [source]
    assert support["required_fields"] == ["process_id", "test_path", "test_name"]


def test_command_catalog_indexes_only_unambiguous_successful_named_unittest_observations():
    support = command_assertion_support(
        {
            "tool": "run_validation",
            "execution_scope": "readonly_snapshot",
            "argv": ["python", "-m", "unittest", "-v"],
            "closed_input_paths": [
                "room/test_load.py",
                "one/test_room.py",
                "two/test_room.py",
                "booking.py",
            ],
        },
        receipt={
            "id": "measured",
            "exit_code": 0,
            "stderr": (
                "test_rate (test_load.Check.test_rate) ... ok\n"
                "test_gap (test_load.Check.test_gap) ... skipped 'offline'\n"
                "test_id (test_room.Check.test_id) ... ok\n"
                "test_other (test_other.Check.test_other) ... ok\n"
            ),
        },
    )
    assert support["observed_candidates"] == [
        {
            "process_id": "measured",
            "test_path": "room/test_load.py",
            "test_name": "test_load.Check.test_rate",
        }
    ]


@pytest.mark.parametrize("flags", [[], ["-B"]])
def test_verbose_unittest_docstring_keeps_the_named_benchmark_in_the_candidate_index(flags):
    support = command_assertion_support(
        {
            "tool": "run_validation",
            "execution_scope": "readonly_snapshot",
            "argv": ["python", *flags, "-m", "unittest", "-v"],
            "closed_input_paths": ["room/test_load.py"],
        },
        receipt={
            "id": "measured",
            "exit_code": 0,
            "stderr": (
                "test_rate (test_load.Check.test_rate)\r\r\n"
                "Run a fixed-seed workload. ... ok\r\r\n"
                "test_skip (test_load.Check.test_skip)\n"
                "test_next (test_load.Check.test_next) ... ok\n"
                "test_other (test_load.Check.test_other)\nWorkload. ... skipped 'offline'\n"
            ),
        },
    )
    assert [r["test_name"] for r in support["observed_candidates"]] == [
        "test_load.Check.test_rate",
        "test_load.Check.test_next",
    ]


def test_inline_probe_rejection_identifies_the_missing_snapshot_test_source():
    from zeekagent.domain.verification_coverage import AssertionReference

    with pytest.raises(ValueError, match="test_path") as rejected:
        AssertionReference.model_validate(
            {"process_id": "process-inline", "test_name": "Inline Node probe checks stored types"}
        )
    assert "browser_step" in str(rejected.value)
    assert "invent" in str(rejected.value)


async def test_executed_check_cannot_borrow_another_items_receipt(execution, tmp_path, monkeypatch):
    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    candidates = await reusable_processes(parent, snapshot)
    identifier = next(iter(candidates))
    report = VerificationReport(
        status="passed",
        summary="All required behavior passed.",
        findings=[],
        affected_paths=[],
        dependency_paths=["file.txt"],
        process_ids=[identifier],
        acceptance_items=[
            AcceptanceEvidence(
                requirement="Reject invalid input.",
                status="passed",
                evidence="The invalid input check passed.",
                dependency_paths=["file.txt"],
                process_ids=[identifier],
            ),
            AcceptanceEvidence(
                requirement="Accepted input supports the next state transition.",
                status="passed",
                evidence="No separate execution was recorded for this outcome.",
                dependency_paths=["file.txt"],
            ),
        ],
    )
    checked, _ = await validate_receipts(
        parent.journal.database,
        report,
        VerificationCheck(
            name="acceptance", stage="review", instructions="Check behavior.", requires_process=True
        ),
        run_id=parent.run.id,
        generation=parent.run.generation,
        invocation_id="verifier",
        reusable_process_ids=frozenset(candidates),
        expected_snapshot_digest=snapshot["digest"],
        expected_capture_config_digest=snapshot["capture_config_digest"],
        snapshot_store=parent.mutations.writes.store,
    )
    assert checked.status == "blocked"
    assert "Accepted input" in checked.summary
    assert checked.acceptance_items[0].status == "passed"
    assert checked.acceptance_items[1].status == "blocked"


def contract(*, goal=False, rendered=True):
    definitions = [
        VerificationCheck(
            name="acceptance",
            stage="review",
            instructions="Check the requested behavior.",
            requires_process=True,
        ).model_dump(mode="json")
    ]
    return VerificationCheck.model_validate(
        coverage_checks(
            definitions,
            {"verification_risks": ["data_integrity"]},
            ["index.html", "core.js"] if rendered else ["core.py"],
            goal=goal,
        )[0]
    )


def covered_report(check):
    calls = [{"tool": "browser_click", "arguments": {"target": "button#submit"}}]
    items = []
    for obligation in check.coverage_requirements:
        calls.append({"tool": "browser_verify_expression", "arguments": {"function": "() => true"}})
        items.append(
            {
                "coverage_id": obligation.id,
                "requirement": obligation.requirement,
                "status": "passed",
                "evidence": "The identified state assertion passed.",
                "dependency_paths": ["core.js", "index.html"],
                "process_ids": ["browser"],
                "scenario": {
                    "given": "Three units in two related rows; one unit already reversed.",
                    "when": "Import, reverse the valid remainder through the form, then reload.",
                    "then": "The remaining quantity is two; the final total includes both rows.",
                    "observed": "The asserted quantities and totals matched after reload.",
                    "oracle": "Sum the accepted quantities and subtract the recorded reversals.",
                    "assertions": [{"process_id": "browser", "browser_step": len(calls) - 1}],
                },
            }
        )
    return VerificationReport.model_validate(
        {
            "status": "passed",
            "summary": "Checked required outcomes.",
            "findings": [],
            "affected_paths": [],
            "dependency_paths": ["core.js", "index.html"],
            "process_ids": ["browser"],
            "acceptance_items": items,
        }
    ), {
        "browser": {
            "validation_backend": "playwright_sdk",
            "browser_assertions": len(items),
            "browser_scenario": {"calls": calls},
        }
    }


def test_goal_adds_composition_without_weakening_shared_integrity_requirements():
    normal, goal = contract(), contract(goal=True)
    assert [item.id for item in normal.coverage_requirements] == [
        "input_types",
        "entity_identity",
        "relationship_integrity",
        "accepted_transition",
        "failure_recovery",
    ]
    assert goal.coverage_requirements[:-1] == normal.coverage_requirements
    assert goal.coverage_requirements[-1].id == "independent_composition"
    assert {item.id for item in goal.coverage_requirements if item.browser_required} == {
        "accepted_transition",
        "independent_composition",
    }


def test_general_passing_receipt_cannot_replace_missing_risk_outcomes():
    check = contract(goal=True)
    report, actions = covered_report(check)
    report = report.model_copy(update={"acceptance_items": []})
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "blocked"
    assert {item.coverage_id for item in checked.acceptance_items} == {
        item.id for item in check.coverage_requirements
    }
    assert all(item.status == "blocked" for item in checked.acceptance_items)


@pytest.mark.parametrize(
    "missing", ["entity_identity", "relationship_integrity", "accepted_transition"]
)
def test_distinct_integrity_dimensions_cannot_be_omitted(missing):
    check = contract()
    report, actions = covered_report(check)
    report = report.model_copy(
        update={
            "acceptance_items": [
                item for item in report.acceptance_items if item.coverage_id != missing
            ],
        }
    )
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "blocked"
    assert [item.coverage_id for item in checked.acceptance_items if item.status == "blocked"] == [
        missing
    ]


@pytest.mark.parametrize("substitute", ["snapshot", "command", "core_only", "wrong_index"])
def test_real_page_transition_requires_its_executed_ui_assertion(substitute):
    check = contract()
    report, actions = covered_report(check)
    index = next(
        i
        for i, item in enumerate(report.acceptance_items)
        if item.coverage_id == "accepted_transition"
    )
    step = report.acceptance_items[index].scenario.assertions[0].browser_step
    action = actions["browser"]
    if substitute == "snapshot":
        action["browser_scenario"]["calls"][step]["tool"] = "browser_take_screenshot"
    elif substitute == "command":
        action.pop("validation_backend")
    elif substitute == "core_only":
        action["browser_scenario"]["calls"][0]["tool"] = "browser_evaluate"
    else:
        report.acceptance_items[index].scenario.assertions[0].browser_step = 99
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "blocked"
    assert checked.acceptance_items[index].status == "blocked"


def test_distinct_assertions_can_share_one_current_execution_without_rerunning():
    check = contract(goal=True)
    report, actions = covered_report(check)
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "passed"
    assert checked.process_ids == ["browser"]
    assert checked.model_dump() == report.model_dump()


def test_same_assertion_cannot_be_relabelled_as_relationship_and_identity_coverage():
    check = contract()
    report, actions = covered_report(check)
    report.acceptance_items[2].scenario.assertions = report.acceptance_items[1].scenario.assertions
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "blocked"
    assert checked.acceptance_items[1].status == "passed"
    assert checked.acceptance_items[2].status == "blocked"


def test_missing_coverage_never_hides_an_observed_product_failure():
    check = contract()
    report, actions = covered_report(check)
    failure = report.acceptance_items[3].model_copy(
        update={
            "status": "failed",
            "evidence": "A valid remaining quantity of two is incorrectly capped at one.",
            "failure_origin": "product",
        }
    )
    report = report.model_copy(
        update={
            "status": "failed",
            "findings": [failure.evidence],
            "acceptance_items": [failure],
        }
    )
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "failed"
    assert checked.findings == [failure.evidence]
    assert checked.acceptance_items[0] == failure
    assert len([item for item in checked.acceptance_items if item.status == "blocked"]) == 4


@pytest.mark.parametrize(
    "coverage_id,allowed", [("entity_identity", True), ("accepted_transition", False)]
)
def test_only_explicitly_inapplicable_dimensions_allow_documented_source_inspection(
    coverage_id, allowed
):
    check = contract()
    report, actions = covered_report(check)
    index = next(
        i for i, item in enumerate(report.acceptance_items) if item.coverage_id == coverage_id
    )
    report.acceptance_items[index] = report.acceptance_items[index].model_copy(
        update={
            "evidence_kind": "inspection",
            "scenario": None,
            "process_ids": [],
            "evidence": "The inspected input schema is a scalar with no entity identifiers.",
        }
    )
    assert enforce_behavior_coverage(report, check, actions).status == (
        "passed" if allowed else "blocked"
    )


async def test_selected_coverage_precedes_review_and_missing_cases_prevent_completion():
    from tests.runtime.test_verification_graph import Backend
    from zeekagent.modules.agent.internal.verification.verification_graph import (
        build_verification_graph,
    )

    received = []

    async def check(backend, selected, state):
        received.extend(item.id for item in selected.coverage_requirements)
        report, actions = covered_report(selected)
        report = report.model_copy(update={"acceptance_items": report.acceptance_items[:2]})
        return enforce_behavior_coverage(report, selected, actions).model_dump(mode="json")

    backend = Backend(check)
    backend.max_repairs = 0
    baseline = await backend.capture()
    backend.write("index.html", "Application entry")
    result = await build_verification_graph(backend).ainvoke(
        {
            "baseline": baseline,
            "snapshot": await backend.capture(),
            "original_paths": ["index.html"],
            "changed_paths": ["index.html"],
            "checks": [
                contract().model_copy(update={"coverage_requirements": []}).model_dump(mode="json")
            ],
            "reports": {},
            "pending": [],
            "collected": [],
            "repairs": 0,
            "stabilization": 0,
            "status": "started",
            "messages": [],
            "intent": {"verification_risks": ["data_integrity"]},
        }
    )
    assert received == [item.id for item in contract().coverage_requirements]
    assert result["status"] == "incomplete"
    assert backend.calls == ["acceptance"]
    assert result["checks"][0]["coverage_requirements"][3]["browser_required"] is True


async def test_citation_typo_repair_preserves_scenario_and_assertion_position():
    from zeekagent.modules.agent.internal.verification.report_receipt_guard import (
        ReportReceiptGuard,
    )

    async def lookup(identifiers, passing):
        return identifiers & {"correct-browser"}

    report, _ = covered_report(contract())
    guard = ReportReceiptGuard(lookup)
    assert await guard.check(report)
    corrected = guard.patch(
        {
            "replacements": [{"unavailable_id": "browser", "process_ids": ["correct-browser"]}],
        }
    )
    assert await guard.check(corrected) is None
    for original, item in zip(report.acceptance_items, corrected.acceptance_items, strict=True):
        assert item.scenario.given == original.scenario.given
        assert item.scenario.then == original.scenario.then
        assert (
            item.scenario.assertions[0].browser_step == original.scenario.assertions[0].browser_step
        )
        assert item.scenario.assertions[0].process_id == "correct-browser"


def test_scenario_citation_repair_rejects_one_assertion_becoming_two_receipts():
    from zeekagent.modules.agent.internal.verification.report_citation_patch import (
        apply_citation_patch,
    )

    report, _ = covered_report(contract())
    with pytest.raises(ValueError, match="one-to-one"):
        apply_citation_patch(
            report,
            frozenset({"browser"}),
            {
                "replacements": [{"unavailable_id": "browser", "process_ids": ["first", "second"]}],
            },
        )


def test_removed_sole_assertions_keep_all_coverage_requirements_unverified():
    from zeekagent.modules.agent.internal.verification.report_citation_patch import (
        apply_citation_patch,
    )

    check = contract()
    report, actions = covered_report(check)
    original = report.model_dump()
    corrected = apply_citation_patch(
        report,
        frozenset({"browser"}),
        {"replacements": [{"unavailable_id": "browser", "process_ids": []}]},
    )
    checked = enforce_behavior_coverage(corrected, check, actions)
    assert checked.status == "blocked"
    assert checked.process_ids == []
    assert len(checked.acceptance_items) == len(report.acceptance_items)
    for retained, prior in zip(checked.acceptance_items, report.acceptance_items, strict=True):
        assert retained.status == "blocked"
        assert retained.requirement == prior.requirement
        assert retained.coverage_id == prior.coverage_id
        assert retained.dependency_paths == prior.dependency_paths
        assert retained.evidence == prior.evidence
        assert retained.scenario is None
        assert retained.process_ids == []
    assert report.model_dump() == original


@pytest.mark.parametrize("strategy", ["standard", "goal"])
async def test_real_pipeline_does_not_complete_data_task_from_source_only_review(
    execution, tmp_path, strategy
):
    import json

    from tests.integrations.test_models import chat_stream
    from tests.runtime.test_delegation import transport
    from tests.runtime.test_file_tools import tool_stream
    from tests.runtime.test_intent_pipeline import decision, json_stream
    from tests.runtime.test_verification_graph import report as basic_report
    from tests.runtime.test_verification_pipeline import configure, schema_name, start
    from zeekagent.modules.agent.internal.verification.outcome_coverage import outcome_requirements
    from zeekagent.modules.storage.api.development_repository import get_development

    session = await configure(
        execution,
        tmp_path,
        max_repairs=0,
        checks=[
            {
                "name": "acceptance",
                "stage": "review",
                "instructions": "Check data behavior.",
            }
        ],
    )
    document = json.loads(execution[4].read_text())
    document["settings"]["pipeline"]["intent"] = "always"
    execution[4].write_text(json.dumps(document))
    implementation_calls = 0

    async def respond(payload):
        nonlocal implementation_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream({**decision(), "verification_risks": ["data_integrity"]})
        if schema_name(payload) == "VerificationReport":
            assert "accepted_transition" in str(payload["messages"])
            assert "relationship_integrity" in str(payload["messages"])
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "index.html"})])
            return json_stream(basic_report(dependencies=["index.html"]))
        implementation_calls += 1
        if implementation_calls == 1:
            return tool_stream(
                [("write_file", {"path": "index.html", "content": "<p>Data app</p>"})]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session, verification_strategy=strategy)
    phase = next(phase for phase in run.phases if phase.phase == "verify")
    checked = phase.details["reports"]["acceptance"]["report"]
    assert checked["status"] == "blocked"
    assert {
        item["coverage_id"] for item in checked["acceptance_items"] if item.get("coverage_id")
    } == {item.id for item in contract(goal=strategy == "goal").coverage_requirements}
    frozen = outcome_requirements({**decision(), "verification_risks": ["data_integrity"]})
    submitted = {item.get("criterion_id"): item for item in checked["acceptance_items"]}
    for outcome in frozen:
        assert submitted[outcome.id]["requirement"] == outcome.requirement
        assert submitted[outcome.id]["status"] == "blocked"
    async with execution[0].database.engine.connect() as connection:
        development = await get_development(connection, run.development_id)
    assert development.status == "paused"


def test_existing_page_keeps_ui_coverage_when_only_its_data_code_changes():
    paths = coverage_input_paths(["core.js"], ["core.js", "index.html", "docs/index.html"])
    assert paths == ["core.js", "index.html"]
    assert coverage_input_paths(["src/core.py"], ["src/core.py", "docs/index.html"]) == [
        "src/core.py"
    ]


@pytest.mark.parametrize(
    "test_path,expected",
    [
        ("tests/core.test.js", "passed"),
        ("tests/foreign.test.js", "blocked"),
        ("bench_sundial.py", "blocked"),
    ],
)
def test_command_assertion_must_belong_to_the_recorded_snapshot(test_path, expected):
    check = contract(rendered=False)
    report, actions = covered_report(check)
    value = report.model_dump(mode="json")
    value["process_ids"].append("command")
    value["dependency_paths"].append(test_path)
    item = value["acceptance_items"][0]
    item["process_ids"] = ["command"]
    item["dependency_paths"].append(test_path)
    item["scenario"]["assertions"] = [
        {
            "process_id": "command",
            "test_path": test_path,
            "test_name": "preserves numeric types",
        }
    ]
    actions["command"] = {
        "closed_input_paths": ["core.js", "tests/core.test.js", "bench_sundial.py"]
    }
    checked = enforce_behavior_coverage(VerificationReport.model_validate(value), check, actions)
    assert checked.status == expected
    if test_path == "bench_sundial.py":
        error = checked.acceptance_items[0].evidence
        assert "bench_sundial.py" in error and "test_*.py" in error
        assert "tests/core.test.js" not in error


def test_scenario_report_and_frozen_check_match_the_published_contract():
    from tests.api.contracts import assert_design_schema

    check = contract(goal=True)
    report, _ = covered_report(check)
    assert_design_schema("VerificationCheck", check.model_dump(mode="json"))
    assert_design_schema("VerificationReport", report.model_dump(mode="json"))


async def test_unscoped_command_cannot_claim_a_test_absent_from_its_actual_snapshot(
    execution, tmp_path, monkeypatch
):
    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    candidates = await reusable_processes(parent, snapshot)
    identifier = next(iter(candidates))
    check = contract(rendered=False).model_copy(
        update={
            "coverage_requirements": contract().coverage_requirements[:1],
        }
    )
    value = covered_report(check)[0].model_dump(mode="json")
    value["process_ids"] = [identifier]
    value["dependency_paths"] = ["file.txt", "tests/absent.test.js"]
    item = value["acceptance_items"][0]
    item["dependency_paths"] = value["dependency_paths"]
    item["process_ids"] = [identifier]
    item["scenario"]["assertions"] = [
        {
            "process_id": identifier,
            "test_path": "tests/absent.test.js",
            "test_name": "retains types",
        }
    ]
    checked, _ = await validate_receipts(
        parent.journal.database,
        VerificationReport.model_validate(value),
        check,
        run_id=parent.run.id,
        generation=parent.run.generation,
        invocation_id="verifier",
        reusable_process_ids=frozenset(candidates),
        expected_snapshot_digest=snapshot["digest"],
        expected_capture_config_digest=snapshot["capture_config_digest"],
        snapshot_store=parent.mutations.writes.store,
    )
    assert checked.status == "blocked"
    assert "snapshot" in checked.acceptance_items[0].evidence
