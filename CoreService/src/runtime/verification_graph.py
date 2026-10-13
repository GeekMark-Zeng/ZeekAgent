"""Native bounded verification scheduling with snapshot-bound report reuse."""

import operator
from typing import Annotated, Any, NotRequired, Protocol, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Overwrite, Send

from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.runtime.verification_evidence import invalidated


class VerificationState(TypedDict):
    baseline: dict[str, Any]
    snapshot: dict[str, Any]
    original_paths: list[str]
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


class ReviewInput(VerificationState):
    check_name: str


class VerificationBackend(Protocol):
    max_repairs: int

    async def capture(self) -> dict[str, Any]: ...

    async def changed(self, before: dict[str, Any], after: dict[str, Any]) -> list[str]: ...

    async def check(self, check: VerificationCheck, state: VerificationState) -> dict[str, Any]: ...

    async def repair(self, state: VerificationState) -> list[Any]: ...

    async def pause(self, state: VerificationState, reason: str) -> list[Any]: ...

    async def publish(self, state: VerificationState) -> None: ...


def build_verification_graph(
    backend: VerificationBackend,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    def evidence_identity(state: VerificationState) -> str:
        return content_digest(
            {
                "snapshot": state["snapshot"].get("digest"),
                "environment": state["snapshot"].get("capture_config_digest"),
                "checks": {
                    name: {
                        key: item["report"].get(key)
                        for key in ("status", "process_ids", "affected_paths", "dependency_paths")
                    }
                    for name, item in state["reports"].items()
                },
            }
        )

    async def select_pending(state: VerificationState) -> dict[str, Any]:
        snapshot = await backend.capture()
        checks = [VerificationCheck.model_validate(value) for value in state["checks"]]
        pending = []
        for check in checks:
            previous = state["reports"].get(check.name)
            if previous is None:
                pending.append(check.name)
                continue
            report = VerificationReport.model_validate(previous["report"])
            difference = await backend.changed(previous["snapshot"], snapshot)
            if (
                report.status in {"failed", "blocked"}
                or previous["snapshot"]["capture_config_digest"]
                != snapshot["capture_config_digest"]
                or invalidated(report, difference)
            ):
                pending.append(check.name)
        await backend.publish({**state, "snapshot": snapshot, "status": "started"})
        return {
            "snapshot": snapshot,
            "pending": pending,
            "changed_paths": await backend.changed(state["baseline"], snapshot),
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
        report = await backend.check(check, {**state, "snapshot": before})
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
        report = await backend.check(check, cast(VerificationState, state))
        return {"collected": [report]}

    async def assess(state: VerificationState) -> dict[str, Any]:
        snapshot = await backend.capture()
        reports = {**state["reports"], **{item["name"]: item for item in state["collected"]}}
        unstable = []
        for name, item in reports.items():
            changed = await backend.changed(item["snapshot"], snapshot)
            stale = item["snapshot"]["capture_config_digest"] != snapshot[
                "capture_config_digest"
            ] or (invalidated(VerificationReport.model_validate(item["report"]), changed))
            reports[name] = {**item, "stale": stale}
            if stale:
                unstable.append(name)
        status = (
            "unstable"
            if unstable
            else "blocked"
            if any(item["report"]["status"] == "blocked" for item in reports.values())
            else "failed"
            if any(item["report"]["status"] == "failed" for item in reports.values())
            else "completed"
        )
        updated: VerificationState = {
            **state,
            "reports": reports,
            "snapshot": snapshot,
            "status": status,
            "stabilization": state["stabilization"] + (status == "unstable"),
        }
        await backend.publish(updated)
        return {
            "reports": reports,
            "snapshot": snapshot,
            "status": status,
            "stabilization": updated["stabilization"],
        }

    async def repair(state: VerificationState) -> dict[str, Any]:
        evidence = evidence_identity(state)
        return {
            "messages": await backend.repair(state),
            "repairs": state["repairs"] + 1,
            "repaired_evidence": evidence,
        }

    async def pause(state: VerificationState) -> dict[str, Any]:
        reason = (
            "Verification could not obtain a stable file snapshot."
            if state["status"] == "unstable"
            else "Verification is blocked by missing or invalid evidence."
            if state["status"] == "blocked"
            else "Verification still fails after the configured automatic repair limit."
        )
        messages = await backend.pause(state, reason)
        return {"status": "incomplete", "messages": messages}

    def after_assessment(state: VerificationState) -> str:
        if state["status"] == "completed":
            return END
        if state["status"] == "unstable" and state["stabilization"] < 3:
            return "select_pending"
        if (
            state["status"] == "failed"
            and state["original_paths"]
            and state["repairs"] < backend.max_repairs
        ):
            return "repair"
        if (
            state["status"] == "blocked"
            and getattr(backend, "repair_blocked", False)
            and state["repairs"] < backend.max_repairs
            and state.get("repaired_evidence") != evidence_identity(state)
        ):
            # Only changed inputs or new evidence justify another bounded recovery.
            return "repair"
        return "pause"

    graph = StateGraph(VerificationState)
    graph.add_node("select_pending", select_pending)
    graph.add_node("test_one", test_one)
    graph.add_node("dispatch_reviews", dispatch_reviews)
    graph.add_node("review_one", review_one)
    graph.add_node("assess", assess)
    graph.add_node("repair", repair)
    graph.add_node("pause", pause)
    graph.add_edge(START, "select_pending")
    for node in ("select_pending", "test_one"):
        graph.add_conditional_edges(
            node, lambda state: "test_one" if test_names(state) else "dispatch_reviews"
        )
    graph.add_conditional_edges("dispatch_reviews", review_branches)
    graph.add_edge("review_one", "assess")
    graph.add_conditional_edges("assess", after_assessment)
    graph.add_edge("repair", "select_pending")
    graph.add_edge("pause", END)
    return graph.compile(name="verification")
