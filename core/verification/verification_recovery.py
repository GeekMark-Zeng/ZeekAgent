"""Bound parent strategy adjustments independently of source defect repairs."""

from typing import Any

from zeekagent.domain.serialization import content_digest
from zeekagent.ports.api.protection import (
    MAX_STRATEGY_RECOVERIES as MAX_STRATEGY_RECOVERIES,
)

SOURCE_INSPECTION_TOOLS = frozenset({"read_file", "search_content", "read_artifact"})

SIM_RECOVERY = (
    "The failed reviewer did not establish a product defect. Inspect prior errors, assertions "
    "and receipts before changing the approach. Never edit sources just to format a report. "
    "Distinguish failed probes from product failures. Leave independent review to the service. "
)

SIM_REPAIR = (
    "Resolve the demonstrated gaps yourself within the existing contract. Complete missing "
    "behavior. Choose a focused fix or justified redesign. Preserve scope, ownership, user "
    "changes and every required assertion. Test affected behavior, reuse current receipts and "
    "reconcile unknown effects before acting. Use normal scoped tools. Never bypass a denial "
    "or isolation. Report remaining blockers and evidence rather than repeating failed actions. "
)

RECOVERY_INSTRUCTIONS = (
    "Recover a failed verification specialist as the MAIN agent. The child exhausted its "
    "local recovery or could not complete its model response; this does not establish a code "
    "defect. Review its sanitized error, invocation and task identities, saved artifacts, "
    "and existing command receipts before choosing a different strategy. Narrow or split the "
    "remaining investigation, inspect the relevant sources yourself, or provide the missing "
    "evidence through your normal controlled tools. A child failure alone does not justify "
    "restarting implementation; independent evidence of a design flaw can justify redesign "
    "within the existing objective. Do not repeat completed effects. Reconcile any unknown "
    "result before another execution. Preserve user "
    "permissions, sandbox isolation and original developer file ownership. Do not edit source "
    "solely to fix report formatting. Do not claim that the failed child passed. "
    "If a verdict was rejected by receipt validation, inspect the listed receipt identities "
    "and results. Distinguish a corrected test harness from an unresolved product failure; "
    "return supported evidence and its limits without changing source just to satisfy a report. "
    "Keep superseded harness failures explained separately from evidence supporting a pass. "
    "Finish with a concise handoff explaining what changed in the approach, evidence to reuse, "
    "and the remaining checks. The service will reassess only failed or invalidated checks. "
    "Return an unchanged blocker for a final result with limitations instead of another cycle. "
    "Tasks marked managed_by=verification belong to the pipeline and retain their captured "
    "input files. Do not accept, resume or take over them through reply_agent_task. Inspect "
    "their reports and return your strategy or repaired evidence so the pipeline schedules "
    "the required checks on a fresh snapshot. Do not create a separate review or testing "
    "consultation for those same verification duties, or wait for fresh independent reviews "
    "inside this recovery step. Choose useful analysis or implementation collaboration for "
    "unresolved design or dependency questions. Return the resulting evidence and blockers "
    "to the pipeline without adding unrelated acceptance requirements. "
)

ENVIRONMENT_INSTRUCTIONS = (
    "Resolve missing verification evidence as the MAIN agent before final delivery. "
    "First inspect available tools, existing runtimes, configuration and reusable evidence. "
    "Use a supported safe check in the existing environment when it proves the actual requirement. "
    "Distinguish an explicit delivery-entry obligation from a reviewer's preferred protocol. "
    "Do not silently erase retained requirements; explain what the actual entry promises and "
    "obtain the missing supported evidence. A second reviewer with the same sources, environment "
    "and no new execution observation cannot resolve an unchanged gap. Complete useful supported "
    "checks for the remaining substantive risks before returning; a missing method does not "
    "make other available checks unnecessary. "
    "If a necessary operation needs elevated access, request sandbox_permissions=require_escalated "
    "with its exact command and reason through normal approval; never self-grant permissions. "
    "Do not bypass isolation or a hard denial, install unrelated infrastructure, or substitute "
    "a mock for required real-environment behavior. Respect rejected approvals and do not repeat "
    "completed or unknown operations. If no safe supported path remains, return the specific "
    "missing check and blocker. The service will deliver a concise incomplete result directly; "
    "do not ask the user whether to end the run. Preserve quality requirements and file ownership. "
)

HARNESS_INSTRUCTIONS = (
    "Correct diagnosed verification-harness failures as the MAIN agent. The failed items "
    "identify an incorrect fixture, selector or probe, not an established product defect. "
    "Inspect their exact prior arguments and observations; correct only that verification "
    "method, retaining the original requirement and meaningful assertions. Use the existing "
    "scenario revision or existing test entry when applicable; do not rebuild a whole test "
    "suite or rerun unrelated checks. Preserve product sources unless new direct evidence "
    "demonstrates a real defect. Do not turn expected values into observed values merely to "
    "pass, remove assertions, or reset state that the requirement needs to retain. Return "
    "corrected evidence for independent assessment; the old failure is not a passing receipt. "
    "If the method still cannot establish the requirement, keep its specific blocker. "
)


REPAIR_INSTRUCTIONS = (
    "Resolve the verification gaps for the existing task. Assess whether they "
    "need a local fix or expose a design flaw; choose the effective approach. "
    "Prefer the least complex complete correction that preserves required behavior. "
    "Optional cleanup is not a failed requirement; do not expand product semantics "
    "or add machinery merely to address it. "
    "A justified redesign may change modules and dependencies within authorized "
    "scope. Implement necessary tests and execute affected checks, including newly "
    "affected behavior. Keep the original acceptance requirements. "
    "If a required page, entry point or feature has not been implemented yet, "
    "complete that remaining work before returning. An unfinished implementation "
    "is not an unavailable environment or a reason to hand off the same partial unit. "
    "If the immutable helper snapshot lacks required dependencies or permits no "
    "project-local test output, run the missing checks through the main agent's "
    "normal scoped commands after writers settle. Request exact-command approval "
    "only for a real external dependency; do not retry an unchanged denial. "
    "Preserve the user's changes and keep the original requirements and permissions. "
    "Do not repeat unaffected checks. If the remaining blocker is only an "
    "unavailable environment or denied capability, return that blocker without "
    "more file edits or repeated commands. Do not build a custom browser/DevTools "
    "client or another framework to work around a sandbox limitation or rejected "
    "execution request. Delegated files retain their original owner: "
    "resume that task for repairs, or explicitly take over settled work before "
    "editing it. Never give those files to a different child. "
    "Source writes retain their existing task scope and file ownership. Formal "
    "acceptance checks belong to the verification pipeline. Specific analysis or "
    "implementation collaboration is allowed when useful; do not duplicate the "
    "pipeline's same fixed-input check. Return the result, relevant evidence and "
    "remaining blockers when ready. "
)


def repair_instructions(state: dict[str, Any], *, single_agent: bool) -> str:
    guidance = SIM_REPAIR if single_agent else REPAIR_INSTRUCTIONS
    if harness_only_failures(state):
        return HARNESS_INSTRUCTIONS + guidance
    if state.get("status") != "blocked":
        return guidance
    if failure_keys(state):
        return (SIM_RECOVERY if single_agent else RECOVERY_INSTRUCTIONS) + guidance
    return ENVIRONMENT_INSTRUCTIONS + guidance


def harness_failure(report: dict[str, Any]) -> bool:
    """Only explicit diagnoses can select evidence repair; old/unknown reports stay conservative."""
    if report.get("status") != "failed":
        return False
    failed = [item for item in report.get("acceptance_items", []) if item.get("status") == "failed"]
    return bool(failed) and all(item.get("failure_origin") == "test_harness" for item in failed)


def harness_only_failures(state: dict[str, Any]) -> bool:
    reports = [
        item["report"] for item in state["reports"].values() if item["report"]["status"] == "failed"
    ]
    return bool(reports) and all(harness_failure(report) for report in reports)


def specialist_only_failures(state: dict[str, Any]) -> bool:
    """A retained product failure cannot turn a rejected follow-up into a new code diagnosis."""
    failed = [
        item
        for item in state["reports"].values()
        if item.get("required") is not False and item["report"]["status"] == "failed"
    ]
    return bool(failed) and all(item.get("failure") for item in failed)


def collect_before_repair(state: dict[str, Any]) -> bool:
    """A current blocked judgment alone does not warrant changing the product."""
    if state.get("status") != "blocked":
        return False
    snapshot = state["snapshot"]
    blocked = False
    for check in state["checks"]:
        if not check.get("enabled", True) or not check.get("required", True):
            continue
        entry = state["reports"].get(check["name"], {})
        report = entry.get("report", {})
        if (
            check.get("executor", "worker") != "worker"
            or not entry.get("invocation_id")
            or entry.get("verification_executor") == "main"
            or entry.get("execution_requests")
            or entry.get("stale")
            or any(
                entry.get("snapshot", {}).get(key) != snapshot.get(key)
                for key in ("digest", "capture_config_digest", "input_paths")
            )
            or report.get("status") not in {"passed", "blocked"}
            or report.get("findings")
            or any(item.get("status") == "failed" for item in report.get("acceptance_items", []))
        ):
            return False
        blocked |= report.get("status") == "blocked"
    return blocked


def report_binding_gap(gap: dict[str, Any]) -> bool:
    """Recognize only service-computed omissions; stale or absent executions may need work."""
    match gap.get("reason"):
        case "prior_requirements_missing_from_main_closure":
            return bool(gap.get("missing_requirements"))
        case "assigned_source_gap":
            return bool(gap.get("missing_criteria"))
        case "uncovered_changed_inputs":
            return bool(gap.get("missing_dependencies") and not gap.get("unavailable_paths"))
        case _:
            return False


def unchanged_review_blocker(item: dict[str, Any], *, source_read: bool) -> bool:
    """Only repeat a service-rejected decision with evidence that can affect it."""
    if item.get("stale"):
        return False
    failure = item.get("failure")
    blocked: bool = item.get("report", {}).get("status") == "blocked"
    if not failure:
        return blocked
    issue = failure.get("error") or {}
    if issue.get("code") == "verification_report_invalid":
        return True
    if not blocked or issue.get("code") != "verification_evidence_invalid":
        # Infrastructure failures can be transient even with identical inputs.
        return False
    details = issue.get("details") or {}
    if details.get("unobserved_source") is True:
        return not source_read
    return details.get("reason") == "unsupported_verdict"


def recovery_keys(state: dict[str, Any]) -> list[str]:
    """Try each unchanged evidence gap once, independently of source repair limits."""
    return [key for group in _recovery_groups(state) for key in group]


def pending_recovery_keys(state: dict[str, Any]) -> list[str]:
    """Either full or scoped identity can prove this input gap was already attempted."""
    recovered = set(state.get("recovered_failures", []))
    return [
        key
        for group in _recovery_groups(state)
        if not recovered.intersection(group)
        for key in group
    ]


def failure_keys(state: dict[str, Any]) -> list[str]:
    return [key for group in _recovery_groups(state, failures_only=True) for key in group]


def _recovery_groups(
    state: dict[str, Any], *, failures_only: bool = False
) -> list[tuple[str, ...]]:
    groups = []
    for name, item in sorted(state["reports"].items()):
        harness = not failures_only and harness_failure(item["report"])
        failure = item.get("failure")
        if item.get("required") is False or (
            item["report"]["status"] != "blocked" and not harness and not failure
        ):
            continue
        if not failure and (failures_only or item.get("execution_requests") or item.get("stale")):
            continue
        identity = (
            {
                "check": name,
                "check_digest": item.get("check_digest"),
                "environment": item["snapshot"].get("capture_config_digest"),
                "error": failure.get("error"),
            }
            if failure
            else {
                "check": name,
                "definition": item.get("check_digest"),
                "environment": item["snapshot"].get("capture_config_digest"),
                **({"failure_origin": "test_harness"} if harness else {}),
            }
        )
        # Receipt IDs and more precise report shape do not replenish an unchanged gap.
        snapshots = {item["snapshot"].get("digest")}
        if item.get("dependency_digest"):
            snapshots.add(item["dependency_digest"])
        groups.append(
            tuple(sorted(content_digest({**identity, "snapshot": value}) for value in snapshots))
        )
    return groups
