"""Require separate risk outcomes backed by their own current execution references."""

from pathlib import PurePosixPath
from typing import Any

from pydantic import JsonValue

from zeekagent.domain.browser_tools import ASSERTION_TOOLS
from zeekagent.domain.verification import AcceptanceEvidence, VerificationCheck, VerificationReport
from zeekagent.domain.verification_coverage import AssertionReference, CoverageRequirement
from zeekagent.modules.agent.internal.verification.cli_transaction_evidence import (
    Witnesses,
    observed_unittests,
    plans_cli,
)
from zeekagent.modules.agent.internal.verification.regression_coverage import is_test_source
from zeekagent.modules.agent.internal.verification.saved_backup_coverage import (
    RECOVERY,
    backup_obligation,
    backup_witness,
    observed_saved_json_backup,
)

DATA_REQUIREMENTS = (
    CoverageRequirement(
        id="input_types",
        requirement="External input preserves numeric and other primitive types. Exercise wrong "
        "types and boundary values; accepted values retain correct types in subsequent actions.",
    ),
    CoverageRequirement(
        id="entity_identity",
        requirement="Entity identities remain unambiguous across create/import/update. Check "
        "duplicate "
        "or aliased identifiers separately from repeated references inside another record. If the "
        "scope has no entity identities, cite the inspected source proving inapplicability.",
        inspection_allowed=True,
    ),
    CoverageRequirement(
        id="relationship_integrity",
        requirement="Related records preserve identity, multiplicity and totals. For collections, "
        "exercise repeated, shared or dangling references in parent records. For scalar links, "
        "exercise distinct records sharing a target and verify references and totals after reload "
        "when persistent. Duplicate entity IDs alone are insufficient. Rejection preserves state; "
        "acceptance must support the next dependent action. If there are no related records, "
        "cite inspected source proving it.",
        inspection_allowed=True,
    ),
    CoverageRequirement(
        id="accepted_transition",
        requirement="Accept a valid boundary representation through the actual input entry, "
        "perform "
        "the next legitimate dependent operation, and assert resulting state/totals. Exercise real "
        "UI controls when provided and reload persisted state when applicable. Rejecting invalid "
        "or excessive input does not establish that valid remaining operations work.",
    ),
    CoverageRequirement(
        id="failure_recovery",
        requirement="A failed state-changing operation does not partially commit or falsely "
        "succeed. "
        "Exercise the next valid operation and, for persisted data, reload and assert consistency.",
    ),
)
GOAL_COMPOSITION = CoverageRequirement(
    id="independent_composition",
    requirement="Independently derive a high-risk combination from the public requirements and "
    "data "
    "contract before reading implementation test expectations. Compose accepted boundary data with "
    "a dependent action, repetition/order change or recovery; calculate the oracle independently. "
    "Cover a different case from the nominal checks. Reuse current execution if it actually covers "
    "this combination; do not merely relabel the same assertion.",
)

COVERAGE_INSTRUCTIONS = (
    "\nThe following service-selected behavior obligations are required for this review. Plan "
    "concrete inputs, actions and expected outcomes for each before executing missing checks. "
    "Inspect public input formats, not only the implementation's existing tests. Return one "
    "acceptance_items entry per coverage_id, with a scenario containing given/when/then/observed, "
    "an independent oracle and assertion references. Browser references use a zero-based index "
    "in the recorded run_browser calls array (browser_verify_* only); command references identify "
    "an executed named test and its current source path (both test_path and test_name). Inline "
    "command descriptions are not test files. Keep such observations in evidence text; cite an "
    "existing matching browser_step or snapshot test assertion, never invent a path. If no "
    "admissible assertion supports the outcome, keep that item blocked. One process can cover "
    "many obligations with different assertions: each executed obligation needs at least one "
    "distinct valid assertion; additional shared supporting citations may remain. "
    "Reuse sufficient current evidence; run only missing or invalidated "
    "cases. Never substitute top-level uniqueness for nested multiplicity, or rejection tests for "
    "accepted transitions. Inspection is allowed only where the listed obligation explicitly "
    "permits an inapplicability explanation with concrete source dependencies. Missing evidence "
    "is blocked, a reproduced product mismatch is failed, and neither can become passed by "
    "omission. This supplements the full user objective, not a replacement for it.\n"
)


def command_assertion_support(
    action: dict[str, Any], *, receipt: dict[str, JsonValue] | None = None
) -> dict[str, JsonValue]:
    """Describe possible citation sources without interpreting any test outcome."""
    paths = action.get("closed_input_paths") or []
    tests = [path for path in paths if is_test_source(path)]
    if not tests:
        return {
            "kind": "receipt_only",
            "reason": "No scoped test source. Cite the process in process_ids only, never as "
            "a scenario assertion. For required command coverage run a named test with its "
            "source in input_paths. If this measures a required outcome such as a benchmark, "
            "use a named test to run the real measurement and assert its parameters, completed "
            "work and measured result before handoff. Reuse matching evidence where available.",
        }
    support: dict[str, JsonValue] = {
        "kind": "named_test_inputs",
        "candidate_paths": [path for path in tests[:8] if len(path) <= 256],
        "source_count": len(tests),
        "required_fields": ["process_id", "test_path", "test_name"],
        "scope": "Only cite a named assertion actually executed by this command.",
    }
    if receipt and (observed := observed_unittests(action, receipt, tests)):
        support["observed_candidates"] = [dict(ref) for ref in observed]
    return support


def coverage_input_paths(changed: list[str], available: list[str]) -> list[str]:
    """Keep an existing local page entry visible when only its data implementation changed."""
    directories = {str(PurePosixPath(path).parent) for path in changed}
    entries = [
        path
        for path in available
        if PurePosixPath(path).name.lower() in {"index.html", "index.htm"}
        and (
            str(PurePosixPath(path).parent) == "." or str(PurePosixPath(path).parent) in directories
        )
    ]
    return sorted(set(changed) | set(entries))


def _data_requirements(intent: dict[str, Any]) -> list[CoverageRequirement]:
    risks = set(intent.get("verification_risks", []))
    if "data_integrity" in risks:
        return list(DATA_REQUIREMENTS)
    return [DATA_REQUIREMENTS[-1]] if "recovery" in risks else []


def implementation_contract(intent: dict[str, Any]) -> dict[str, Any]:
    """Plan the same service-selected data assertions before the first immutable review."""
    from zeekagent.modules.agent.internal.verification.outcome_coverage import (
        evidence_plan,
        outcome_requirements,
    )
    from zeekagent.modules.agent.internal.verification.verification_routes import independent_risks

    outcomes = outcome_requirements(intent)
    cli = plans_cli([row.requirement for row in outcomes])
    return {
        "outcomes": evidence_plan(outcomes, planning_cli=cli),
        **(
            {
                "native_cli_tests": "Use verbose unittest and subprocess with the CLI entry. "
                "For persistence, assert the result after relaunch in the same test."
            }
            if cli
            else {}
        ),
        "distinct_behavior_evidence": "Each behavior check needs a distinct named test "
        "or browser assertion. Multiple assertions or aliases of one method count only once.",
        "behavior_obligations": [
            {
                "coverage_id": item.id,
                "requirement": item.requirement,
                "inspection_allowed": item.inspection_allowed,
            }
            for item in _data_requirements(intent)
        ],
        "independent_review_risks": independent_risks(intent.get("verification_risks", [])),
    }


def coverage_checks(
    definitions: list[dict[str, Any]], intent: dict[str, Any], paths: list[str], *, goal: bool
) -> list[dict[str, Any]]:
    from zeekagent.modules.agent.internal.verification.outcome_coverage import outcome_requirements

    selected = _data_requirements(intent)
    if selected and goal:
        selected.append(GOAL_COMPOSITION)
    rendered = any(
        path.lower().endswith((".html", ".htm", ".jsx", ".tsx", ".vue")) for path in paths
    )
    backup = backup_obligation(intent, rendered)
    if backup is not None:
        selected.append(backup)
    result = []
    for value in definitions:
        check = VerificationCheck.model_validate(value)
        if check.executor == "worker" and check.required and check.stage == "review":
            outcomes = {item.id: item for item in check.outcome_requirements}
            outcomes.update({item.id: item for item in outcome_requirements(intent)})
            obligations = {item.id: item for item in check.coverage_requirements}
            for item in selected:
                old = obligations.get(item.id)
                browser = rendered and item.id in {"accepted_transition", "independent_composition"}
                obligations[item.id] = item.model_copy(
                    update={
                        "browser_required": item.browser_required
                        or browser
                        or bool(old and old.browser_required),
                        "inspection_allowed": item.inspection_allowed
                        and (old is None or old.inspection_allowed),
                    }
                )
            check = check.model_copy(
                update={
                    "coverage_requirements": list(obligations.values()),
                    "outcome_requirements": list(outcomes.values()),
                }
            )
        result.append(check.model_dump(mode="json"))
    return result


def _assertion_error(
    ref: AssertionReference,
    item: AcceptanceEvidence,
    action: dict[str, Any],
    browser_required: bool,
) -> str | None:
    browser = action.get("validation_backend") in {"playwright_mcp", "playwright_sdk"}
    if browser:
        calls = action.get("browser_scenario", {}).get("calls", [])
        if ref.browser_step is None or ref.browser_step >= len(calls):
            return "Reference an actual assertion index in this receipt's calls array."
        if calls[ref.browser_step].get("tool") not in ASSERTION_TOOLS:
            return "An observation or screenshot cannot replace an executed assertion."
        preceding = calls[: ref.browser_step]
        viewport_start = max(
            (
                index + 1
                for index, call in enumerate(preceding)
                if call.get("tool") == "browser_resize"
            ),
            default=0,
        )
        if browser_required and not any(
            call.get("tool")
            in {
                "browser_click",
                "browser_tap",
                "browser_press_key",
                "browser_press_keys",
                "browser_fill_form",
                "browser_type",
                "browser_select_option",
                "browser_upload",
                "browser_mouse_click_xy",
            }
            for call in preceding[viewport_start:]
        ):
            return (
                "The accepted transition needs a real UI action in the current viewport before "
                "its asserted outcome. Resize then operate; desktop input before resizing does "
                "not establish narrow-screen interaction."
            )
        return None
    if browser_required:
        return "Core or command tests cannot replace this required real-page transition."
    if ref.browser_step is not None or not ref.test_path:
        return "Reference an executed named test in this command's current input snapshot."
    if not is_test_source(ref.test_path):
        return (
            f"{ref.test_path[:200]!r} is not a test source. Standalone benchmarks and inline "
            "probes need an executed named test (e.g. test_*.py or *.test.js) asserting the "
            "result. Reuse a matching receipt or, if authorized, add and run only the missing "
            "test. Cite its path and name in that command's snapshot."
        )
    paths = action.get("closed_input_paths")
    if ref.test_path not in item.dependency_paths or paths is None or ref.test_path not in paths:
        return "The cited test is outside this item's dependencies or the command's input snapshot."
    return None


def assertion_identity(ref: AssertionReference) -> tuple[Any, ...]:
    # A repeated test on the same current input remains one check. Browser step indexes,
    # in contrast, are meaningful only inside the process that recorded the scenario.
    if ref.test_path and ref.test_name:
        return ("test", ref.test_path, ref.test_name)
    return ("browser", ref.process_id, ref.browser_step)


def _unassigned_outcomes(candidates: dict[int, list[tuple[Any, ...]]]) -> set[int]:
    """Assign one different validated assertion to each outcome without rewriting evidence."""
    assigned: dict[tuple[Any, ...], int] = {}

    def assign(index: int, visited: set[tuple[Any, ...]]) -> bool:
        for reference in candidates[index]:
            if reference in visited:
                continue
            visited.add(reference)
            previous = assigned.get(reference)
            if previous is None or assign(previous, visited):
                assigned[reference] = index
                return True
        return False

    return {index for index in candidates if not assign(index, set())}


def enforce_behavior_coverage(
    report: VerificationReport,
    check: VerificationCheck,
    actions: dict[str, dict[str, Any]],
    *,
    cli_witnesses: Witnesses | None = None,
    command_entry: str | None = None,
) -> VerificationReport:
    from zeekagent.modules.agent.internal.verification.outcome_coverage import (
        enforce_outcomes,
        paired_viewport_outcomes,
    )

    report = enforce_outcomes(
        report, check, actions, cli_witnesses=cli_witnesses, command_entry=command_entry
    )
    if report.status == "skipped":
        return report
    items = list(report.acceptance_items)
    errors: dict[int, str] = {}
    for index, item in enumerate(items):
        if item.status != "passed" or item.evidence_kind == "inspection":
            continue
        if check.requires_process and not item.process_ids:
            errors[index] = "This outcome lacks its own executed evidence."
        elif not set(item.process_ids) <= actions.keys():
            errors[index] = "This outcome cites unavailable or unsuccessful execution evidence."
        elif item.process_ids and all(
            actions.get(pid, {}).get("validation_backend") in {"playwright_mcp", "playwright_sdk"}
            and not actions.get(pid, {}).get("browser_assertions")
            for pid in item.process_ids
        ):
            errors[index] = "Browser observations alone do not prove this outcome."
    candidates: dict[int, list[tuple[Any, ...]]] = {}
    assigned: list[tuple[CoverageRequirement, int]] = []
    for obligation in check.coverage_requirements:
        matches = [index for index, item in enumerate(items) if item.coverage_id == obligation.id]
        if not matches:
            if len(items) >= 64:
                errors[63] = (
                    "The report has no room for required coverage; consolidate optional items."
                )
                continue
            items.append(
                AcceptanceEvidence(
                    coverage_id=obligation.id,
                    requirement=obligation.requirement,
                    status="blocked",
                    evidence="Required behavior coverage was not supplied.",
                    dependency_paths=[],
                )
            )
            errors[len(items) - 1] = "Required behavior coverage was not supplied."
            continue
        if len(matches) != 1 and not paired_viewport_outcomes(check, [items[i] for i in matches]):
            for index in matches:
                errors[index] = (
                    f"Provide one unambiguous outcome for coverage_id={obligation.id}; "
                    "multiple observations need distinct original desktop/narrow criterion IDs "
                    "for exactly the same frozen requirement. Correct the labels without "
                    "repeating execution."
                )
            continue
        assigned.extend((obligation, index) for index in matches)
    for obligation, index in assigned:
        item = items[index]
        if item.status != "passed":
            continue
        if item.evidence_kind == "inspection":
            if (
                not obligation.inspection_allowed
                or not item.dependency_paths
                or obligation.id == RECOVERY
                and observed_saved_json_backup(actions)
            ):
                errors[index] = (
                    "This obligation requires executed behavior, not an inspection waiver."
                )
            continue
        if item.scenario is None:
            errors[index] = (
                "Supply the concrete scenario, oracle, observed values and assertion references."
            )
            continue
        references: list[tuple[Any, ...]] = []
        for ref in item.scenario.assertions:
            if ref.process_id not in actions:
                errors[index] = "The assertion is not backed by an admitted current receipt."
                break
            error = _assertion_error(
                ref,
                item,
                actions[ref.process_id],
                obligation.browser_required and obligation.id != RECOVERY,
            )
            if error:
                errors[index] = error
                break
            references.append(assertion_identity(ref))
        if index not in errors and obligation.id == RECOVERY and not backup_witness(item, actions):
            errors[index] = (
                "Cite one current browser journey: original download, corrupt_saved_json, reload, "
                "verify_saved_json(protected), native upload of that unchanged download, "
                "verify_saved_json(restored), reload and verify_saved_json(restored) again."
            )
        if index not in errors:
            candidates[index] = list(dict.fromkeys(references))
    for index in _unassigned_outcomes(candidates):
        errors[index] = (
            "This assertion already covers a different obligation; cite the distinct check. "
            "Use a different executed method or browser assertion. Split independent cases "
            "combined in a single test into separate named tests if necessary."
        )
    if not errors:
        return report
    for index, reason in errors.items():
        if items[index].status != "failed":
            items[index] = items[index].model_copy(update={"status": "blocked", "evidence": reason})
    failed = report.status == "failed" or any(item.status == "failed" for item in items)
    return report.model_copy(
        update={
            "status": "failed" if failed else "blocked",
            "acceptance_items": items,
            "summary": (
                report.summary
                + "\nMissing behavior coverage: "
                + " ".join(
                    f"{items[index].requirement[:100]}: {reason}"
                    for index, reason in errors.items()
                )
            )[:32768],
            "user_answer": None,
            "findings": report.findings
            or [
                item.requirement + ": " + item.evidence for item in items if item.status == "failed"
            ],
        }
    )
