"""Native bounded verification scheduling with snapshot-bound report reuse."""

import operator
from typing import Annotated, Any, NotRequired, Protocol, TypedDict, cast

from langchain_core.messages import ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Overwrite, Send
from pydantic import JsonValue

from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import (
    VerificationCheck,
    VerificationReport,
    enforce_check_requirement,
)
from zeekagent.modules.agent.internal.verification.behavior_coverage import coverage_checks
from zeekagent.modules.agent.internal.verification.validation_failures import pending_commands
from zeekagent.modules.agent.internal.verification.verification_evidence import invalidated
from zeekagent.modules.agent.internal.verification.verification_items import collected_report
from zeekagent.modules.agent.internal.verification.verification_recovery import (
    harness_only_failures,
    pending_recovery_keys,
    recovery_keys,
    report_protocol_failure,
    specialist_only_failures,
    unobserved_source_failure,
)
from zeekagent.modules.agent.internal.verification.verification_selection import expanded_checks
from zeekagent.modules.contracts.api.protection import MAX_STRATEGY_RECOVERIES
from zeekagent.modules.execution.api.graph_budgets import (
    MAX_COMMAND_ROUNDS,
    MAX_STABILIZATION_PASSES,
)


class VerificationState(TypedDict):
    baseline: dict[str, Any]
    snapshot: dict[str, Any]
    original_paths: list[str]
    empty_starting_trees: NotRequired[list[str]]
    absent_starting_trees: NotRequired[list[str]]
    changed_paths: list[str]
    checks: list[dict[str, Any]]
    reports: dict[str, dict[str, Any]]
    pending: list[str]
    collected: Annotated[list[dict[str, Any]], operator.add]
    repairs: int
    stabilization: int
    status: str
    messages: list[Any]
    repaired_evidence: NotRequired[str]
    execution_round: NotRequired[int]
    coordinated_requests: NotRequired[list[str]]
    recovery_round: NotRequired[int]
    recovered_failures: NotRequired[list[str]]
    review_observation: NotRequired[str | None]
    recovery_observation: NotRequired[str | None]
    recovery_added_tool_result: NotRequired[bool]
    verification_selection: NotRequired[dict[str, Any]]
    replay_invocation_ids: NotRequired[list[str]]
    completion_reason: NotRequired[str]
    main_finalized: NotRequired[bool]
    pending_review: NotRequired[dict[str, Any]]
    goal_obligations: NotRequired[dict[str, Any]]
    goal_remaining: NotRequired[list[str]]
    goal_stalled: NotRequired[int]
    goal_adjustment_used: NotRequired[bool]
    main_finalization: NotRequired[bool]
    primary_execution_gap: NotRequired[dict[str, Any]]
    primary_review_plan: NotRequired[dict[str, Any]]
    intent: NotRequired[dict[str, Any]]
    coverage_input_paths: NotRequired[list[str]]


def current_review_gap(state: VerificationState) -> dict[str, Any]:
    gap = state.get("pending_review")
    if (
        gap
        and state.get("main_finalized")
        and gap["digest"] == state["snapshot"]["digest"]
        and gap["capture_config_digest"] == state["snapshot"]["capture_config_digest"]
        and gap.get("input_paths") == state["snapshot"].get("input_paths")
    ):
        return gap
    return {}


class ReviewInput(VerificationState):
    check_name: str


class VerificationBackend(Protocol):
    max_repairs: int

    async def capture(self) -> dict[str, Any]: ...

    async def changed(self, before: dict[str, Any], after: dict[str, Any]) -> list[str]: ...

    async def check(self, check: VerificationCheck, state: VerificationState) -> dict[str, Any]: ...

    async def repair(self, state: VerificationState) -> list[Any]: ...

    async def coordinate(self, state: VerificationState) -> list[Any]: ...

    async def recover(self, state: VerificationState) -> list[Any]: ...

    async def publish(self, state: VerificationState) -> None: ...

    async def finalize(self, state: VerificationState) -> dict[str, Any]: ...


def build_verification_graph(
    backend: VerificationBackend,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    differences: dict[str, list[str]] = {}

    async def policy() -> dict[str, Any]:
        read = getattr(backend, "policy", None)
        return await read() if callable(read) else {}

    async def changed(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
        key = content_digest({"before": before, "after": after})
        if key not in differences:
            differences[key] = await backend.changed(before, after)
        return differences[key]

    async def task_changes(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
        paths = await changed(before, after)
        scope = getattr(backend, "task_changes", None)
        return await scope(paths) if callable(scope) else paths

    def evidence_identity(state: VerificationState) -> str:
        return content_digest(
            {
                "snapshot": state["snapshot"].get("digest"),
                "environment": state["snapshot"].get("capture_config_digest"),
                "checks": {
                    name: {
                        key: item["report"].get(key)
                        for key in (
                            "status",
                            "findings",
                            "process_ids",
                            "affected_paths",
                            "dependency_paths",
                        )
                    }
                    for name, item in state["reports"].items()
                },
            }
        )

    async def evidence_current(item: dict[str, Any], snapshot: dict[str, Any]) -> bool:
        validate = getattr(backend, "evidence_current", None)
        return await validate(item, snapshot) if callable(validate) else True

    async def observation(snapshot: dict[str, Any], checks: list[dict[str, Any]]) -> str | None:
        read = getattr(backend, "evidence_revision", None)
        if not callable(read):
            return None
        current_policy = await policy()
        return content_digest(
            {
                "snapshot": snapshot["digest"],
                "environment": snapshot["capture_config_digest"],
                "checks": cast(JsonValue, checks),
                "policy": {key: current_policy.get(key) for key in ("strategy", "revision")},
                "executions": await read(),
            }
        )

    async def select_pending(state: VerificationState) -> dict[str, Any]:
        snapshot = await backend.capture()
        changed_paths = await task_changes(state["baseline"], snapshot)
        definitions = expanded_checks(
            backend, state["checks"], sorted(set(state["original_paths"]) | set(changed_paths))
        )
        goal = (await policy()).get("strategy") == "goal"
        definitions = coverage_checks(
            definitions,
            state.get("intent", {}),
            sorted(
                set(state.get("coverage_input_paths", state["original_paths"])) | set(changed_paths)
            ),
            goal=goal,
        )
        checks = [VerificationCheck.model_validate(value) for value in definitions]
        pending = []
        decisions = {}
        unchanged_recovery = bool(state.get("recovery_observation")) and state.get(
            "recovery_observation"
        ) == await observation(snapshot, definitions)
        for check in checks:
            previous = state["reports"].get(check.name)
            if previous is None:
                pending.append(check.name)
                decisions[check.name] = "no_report"
                continue
            report = collected_report(previous["report"])
            difference = await changed(previous["snapshot"], snapshot)
            if goal and check.executor == "worker" and previous.get("policy_strategy") != "goal":
                reason = "goal_depth_required"
            elif goal and previous.get("verification_executor") == "main":
                reason = "goal_requires_independent_evidence"
            elif report.status in {"failed", "blocked"}:
                reason = (
                    "unchanged_recovery_evidence"
                    if unchanged_recovery
                    and check.executor == "worker"
                    and (
                        report.status == "blocked"
                        and not previous.get("failure")
                        or report_protocol_failure(previous)
                        or state.get("recovery_added_tool_result") is False
                        and unobserved_source_failure(previous)
                    )
                    and await evidence_current(previous, snapshot)
                    else "previous_failed"
                )
            elif check.required and report.status == "skipped":
                reason = "required_skipped"
            elif previous.get("check_digest") != content_digest(check.model_dump(mode="json")):
                reason = "definition_changed"
            elif previous["snapshot"]["capture_config_digest"] != snapshot["capture_config_digest"]:
                reason = "environment_changed"
            elif invalidated(report, difference):
                reason = "inputs_changed"
            elif not await evidence_current(previous, snapshot):
                reason = "receipt_unavailable"
            else:
                reason = "unchanged_evidence"
            decisions[check.name] = reason
            if reason not in {"unchanged_evidence", "unchanged_recovery_evidence"}:
                pending.append(check.name)
        selection = {"snapshot_digest": snapshot["digest"], "checks": decisions}
        await backend.publish(
            {
                **state,
                "checks": definitions,
                "snapshot": snapshot,
                "status": "started",
                "verification_selection": selection,
            }
        )
        return {
            "snapshot": snapshot,
            "checks": definitions,
            "pending": pending,
            "changed_paths": changed_paths,
            "verification_selection": selection,
            "collected": Overwrite([]),
        }

    def test_names(state: VerificationState) -> list[str]:
        if getattr(backend, "parallel_checks", False):
            return []
        return [
            value["name"]
            for value in state["checks"]
            if value["stage"] == "test" and value["name"] in state["pending"]
        ]

    async def test_one(state: VerificationState) -> dict[str, Any]:
        name = test_names(state)[0]
        check = next(
            VerificationCheck.model_validate(value)
            for value in state["checks"]
            if value["name"] == name
        )
        before = state["snapshot"]
        strategy = (await policy()).get("strategy")
        report = await backend.check(check, {**state, "snapshot": before})
        if strategy:
            report["policy_strategy"] = strategy
        after = await backend.capture()
        reports = {**state["reports"], name: report}
        return {
            "reports": reports,
            "snapshot": after,
            "pending": [value for value in state["pending"] if value != name],
        }

    async def dispatch_reviews(state: VerificationState) -> dict[str, Any]:
        return {"snapshot": await backend.capture(), "collected": Overwrite([])}

    def review_branches(state: VerificationState) -> list[Send] | str:
        names = [
            value["name"]
            for value in state["checks"]
            if (value["stage"] != "test" or getattr(backend, "parallel_checks", False))
            and value["name"] in state["pending"]
        ]
        return [Send("review_one", {**state, "check_name": name}) for name in names] or "assess"

    async def review_one(state: ReviewInput) -> dict[str, Any]:
        check = next(
            VerificationCheck.model_validate(value)
            for value in state["checks"]
            if value["name"] == state["check_name"]
        )
        strategy = (await policy()).get("strategy")
        report = await backend.check(check, cast(VerificationState, state))
        if strategy:
            report["policy_strategy"] = strategy
        return {"collected": [report]}

    async def assess(state: VerificationState) -> dict[str, Any]:
        current_policy = await policy()
        snapshot = await backend.capture()
        changed_paths = await task_changes(state["baseline"], snapshot)
        checks = expanded_checks(
            backend, state["checks"], sorted(set(state["original_paths"]) | set(changed_paths))
        )
        obligations_changed = checks != state["checks"]
        previous_definitions = {check["name"]: check for check in state["checks"]}
        reports = {**state["reports"], **{item["name"]: item for item in state["collected"]}}
        required_names = {check["name"] for check in checks if check.get("required", True)}
        reports = {
            name: {**entry, "required": name in required_names} for name, entry in reports.items()
        }
        goal_state = {}
        if current_policy.get("strategy") == "goal":
            from zeekagent.modules.agent.internal.planning.goal_progress import retain_obligations

            goal_state = await retain_obligations(
                backend, {**state, "reports": reports, "snapshot": snapshot}
            )
            reports = goal_state["reports"]
        for value in checks:
            check = VerificationCheck.model_validate(value)
            if check.name in reports:
                item = reports[check.name]
                checked = enforce_check_requirement(check, collected_report(item["report"]))
                reports[check.name] = {
                    **item,
                    "required": check.required,
                    "check_digest": item.get(
                        "check_digest", content_digest(previous_definitions[check.name])
                    ),
                    "report": checked.model_dump(mode="json"),
                }
        unstable = []
        definitions = {check["name"]: check for check in checks}
        for name, item in reports.items():
            difference = await changed(item["snapshot"], snapshot)
            stale = (
                (
                    current_policy.get("strategy") == "goal"
                    and definitions[name].get("executor") != "command"
                    and item.get("policy_strategy") != "goal"
                )
                or (
                    current_policy.get("strategy") == "goal"
                    and item.get("verification_executor") == "main"
                )
                or item["snapshot"]["capture_config_digest"] != snapshot["capture_config_digest"]
                or invalidated(VerificationReport.model_validate(item["report"]), difference)
                or not await evidence_current(item, snapshot)
                or item.get("check_digest") != content_digest(definitions[name])
            )
            reports[name] = {**item, "stale": stale}
            if stale and name in required_names:
                unstable.append(name)
        required_reports = [item for name, item in reports.items() if name in required_names]
        status = (
            "unstable"
            if unstable or obligations_changed
            else "failed"
            if any(item["report"]["status"] == "failed" for item in required_reports)
            else "blocked"
            if any(item["report"]["status"] == "blocked" for item in required_reports)
            or any(name not in reports for name in required_names)
            else "completed"
        )
        updated = cast(
            VerificationState,
            {
                **state,
                "checks": checks,
                "reports": reports,
                "snapshot": snapshot,
                "changed_paths": changed_paths,
                "status": status,
                "stabilization": state["stabilization"] + (status == "unstable"),
                "review_observation": await observation(snapshot, checks),
                **goal_state,
            },
        )
        if current_policy.get("strategy") == "goal":
            from zeekagent.modules.agent.internal.planning.goal_progress import progress_update

            updated = cast(VerificationState, {**updated, **progress_update(dict(updated))})
        await backend.publish(updated)
        return {
            "checks": checks,
            "reports": reports,
            "snapshot": snapshot,
            "changed_paths": changed_paths,
            "status": status,
            "stabilization": updated["stabilization"],
            "review_observation": updated["review_observation"],
            **{key: value for key, value in updated.items() if key.startswith("goal_")},
        }

    async def repair(state: VerificationState) -> dict[str, Any]:
        evidence = evidence_identity(state)
        return {
            "messages": await backend.repair(state),
            "repairs": state["repairs"] + 1,
            "repaired_evidence": evidence,
        }

    async def coordinate(state: VerificationState) -> dict[str, Any]:
        requests = pending_commands(dict(state))
        messages = await backend.coordinate(state)
        return {
            "messages": messages,
            "execution_round": state.get("execution_round", 0) + 1,
            "coordinated_requests": [
                *state.get("coordinated_requests", []),
                *(item["id"] for item in requests),
            ],
        }

    async def recover(state: VerificationState) -> dict[str, Any]:
        previous = {m.tool_call_id for m in state["messages"] if isinstance(m, ToolMessage)}
        messages = await backend.recover(state)
        return {
            "messages": messages,
            "recovery_added_tool_result": any(
                isinstance(m, ToolMessage) and m.tool_call_id not in previous for m in messages
            ),
            # Capture at assessment, not after an interrupted recovery has already produced effects.
            "recovery_observation": state.get("review_observation"),
            "recovery_round": state.get("recovery_round", 0) + 1,
            "recovered_failures": [
                *state.get("recovered_failures", []),
                *recovery_keys(dict(state)),
            ],
        }

    async def main_verify(state: VerificationState) -> dict[str, Any]:
        return {**await backend.finalize(state), "main_finalized": True, "collected": Overwrite([])}

    async def checkpoint_segment(state: VerificationState) -> dict[str, Any]:
        await backend.publish({**state, "status": "continuing"})
        return {"status": "continuing", "collected": Overwrite([])}

    async def goal_adjust(state: VerificationState) -> dict[str, Any]:
        return {
            "messages": await backend.repair({**state, "goal_adjustment_used": True}),
            "repairs": state["repairs"] + 1,
            "goal_adjustment_used": True,
        }

    async def after_work(state: VerificationState) -> str:
        return (
            "checkpoint_segment" if (await policy()).get("strategy") == "goal" else "select_pending"
        )

    async def finish_incomplete(state: VerificationState) -> dict[str, Any]:
        gap = current_review_gap(state)
        reason = (
            "The current changes still require independent review. The ordinary review "
            "limit was reached and the main agent's self-check cannot authorize acceptance "
            "(" + ", ".join(gap["reasons"]) + ")."
            if gap
            else "Goal made no further required-outcome progress after a strategy adjustment. "
            "Current evidence and checkpoint are preserved."
            if state.get("goal_stalled", 0) >= 2 and state.get("goal_adjustment_used")
            else "The verification specialist could not establish a valid report. "
            "Retained requirements remain unresolved; source changes are not justified by "
            "the report failure alone."
            if specialist_only_failures(dict(state))
            else "Verification could not obtain a stable file snapshot."
            if state["status"] == "unstable"
            else "The verification harness still cannot establish the required result after "
            "its bounded correction. Product changes and existing evidence are preserved."
            if harness_only_failures(dict(state))
            else "Verification remains unchanged after repair; no new input or evidence "
            "justifies another automatic repair."
            if state.get("repaired_evidence") == evidence_identity(state)
            else "Verification is blocked by missing or invalid evidence."
            if state["status"] == "blocked"
            else "Verification still fails after the configured automatic repair limit."
        )
        reasons = [
            name
            + ": "
            + " | ".join(item["report"].get("findings") or [str(item["report"]["summary"])])[:1024]
            for name, item in sorted(state["reports"].items())
            if not item.get("stale") and item["report"]["status"] in {"failed", "blocked"}
        ]
        if reasons:
            reason += " " + " | ".join(reasons[:4])
        await backend.publish({**state, "status": "incomplete", "completion_reason": reason})
        return {"status": "incomplete", "completion_reason": reason}

    async def after_assessment(state: VerificationState) -> str:
        if state["status"] == "completed":
            return END
        current_policy = await policy()
        if state.get("main_finalized") and current_policy.get("strategy") != "goal":
            return "pause"
        if (
            current_policy.get("strategy") == "standard"
            and current_policy.get("admissions_used", 0) >= 2
        ):
            return "main_verify"
        if state["status"] == "unstable" and state["stabilization"] < MAX_STABILIZATION_PASSES:
            return "select_pending"
        if state["status"] == "blocked" and any(
            entry.get("execution_requests") and entry["report"]["status"] == "blocked"
            for entry in state["reports"].values()
        ):
            if (
                callable(getattr(backend, "coordinate", None))
                and pending_commands(dict(state))
                and state.get("execution_round", 0) < MAX_COMMAND_ROUNDS
            ):
                return "coordinate"
            # An unchanged environment failure is not a code defect. Do not consume the
            # repair budget or repeatedly dispatch a denied/unavailable command.
            # Other independent gaps may still have a supported recovery path below.
        failures = recovery_keys(dict(state))
        if failures and (
            state["status"] == "blocked"
            or harness_only_failures(dict(state))
            or specialist_only_failures(dict(state))
        ):
            if (
                callable(getattr(backend, "recover", None))
                and state.get("recovery_round", 0) < MAX_STRATEGY_RECOVERIES
                and pending_recovery_keys(dict(state))
            ):
                return "recover"
            # Missing evidence is not a source defect. An unchanged blocker has already
            # had its bounded main-agent attempt; report it without another question.
            return "pause"
        if current_policy.get("strategy") == "goal" and state.get("goal_stalled", 0) >= 2:
            return (
                "pause"
                if state.get("goal_adjustment_used") or state["repairs"] >= backend.max_repairs
                else "goal_adjust"
            )
        if (
            state["status"] == "failed"
            and state["original_paths"]
            and state["repairs"] < backend.max_repairs
            and state.get("repaired_evidence") != evidence_identity(state)
        ):
            return "repair"
        return "pause"

    graph = StateGraph(VerificationState)
    graph.add_node("select_pending", select_pending)
    graph.add_node("test_one", test_one)
    graph.add_node("dispatch_reviews", dispatch_reviews)
    graph.add_node("review_one", review_one)
    graph.add_node("assess", assess)
    graph.add_node("repair", repair)
    graph.add_node("coordinate", coordinate)
    graph.add_node("recover", recover)
    graph.add_node("main_verify", main_verify)
    graph.add_node("checkpoint_segment", checkpoint_segment)
    graph.add_node("goal_adjust", goal_adjust)
    # Retain the persisted node address for checkpoint continuity; it no longer interrupts.
    graph.add_node("pause", finish_incomplete)
    graph.add_edge(START, "select_pending")
    for node in ("select_pending", "test_one"):
        graph.add_conditional_edges(
            node, lambda state: "test_one" if test_names(state) else "dispatch_reviews"
        )
    graph.add_conditional_edges("dispatch_reviews", review_branches)
    graph.add_edge("review_one", "assess")
    graph.add_conditional_edges("assess", after_assessment)
    for node in ("repair", "coordinate", "recover", "goal_adjust"):
        graph.add_conditional_edges(node, after_work)
    graph.add_edge("main_verify", "assess")
    graph.add_edge("checkpoint_segment", END)
    graph.add_edge("pause", END)
    return graph.compile(name="verification")
