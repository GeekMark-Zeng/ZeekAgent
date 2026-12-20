"""Task policies share one verifier and checkpoint progress between Goal segments."""

import pytest

from tests.runtime.test_verification_graph import Backend, execute, report
from zeekagent.adapters.engines.langgraph.verification.verification_graph import (
    build_verification_graph,
)
from zeekagent.domain.verification import VerificationCheck


class PolicyBackend(Backend):
    def __init__(self, check, strategy):
        super().__init__(check)
        self.strategy = strategy
        self.finalizations = 0
        self.max_repairs = 20

    async def policy(self):
        return {"strategy": self.strategy, "admissions_used": len(self.calls), "revision": 1}

    async def finalize(self, state):
        self.finalizations += 1
        self.write("app.py", "main-verified")
        snapshot = await self.capture()
        return {
            "snapshot": snapshot,
            "reports": {
                "review": {
                    "name": "review",
                    "report": report(),
                    "snapshot": snapshot,
                    "verification_executor": "main",
                },
            },
            "messages": state["messages"],
        }


async def test_standard_uses_two_reviews_then_main_verifies_repairs_without_a_third_worker():
    async def check(backend, selected, state):
        return report("failed")

    backend = PolicyBackend(check, "standard")
    result = await execute(backend, [("review", "review")])
    assert backend.calls == ["review", "review"]
    assert backend.finalizations == 1
    assert result["status"] == "completed"
    assert result["reports"]["review"]["verification_executor"] == "main"


async def test_goal_yields_after_repair_and_reuses_the_cursor_for_the_next_segment():
    async def check(backend, selected, state):
        return {
            **report("passed" if backend.repairs else "failed"),
            "acceptance_items": [
                {
                    "requirement": "The saved value survives reload.",
                    "status": "passed" if backend.repairs else "failed",
                    "evidence": "Observed the declared condition.",
                    "dependency_paths": ["app.py"],
                    "process_ids": [],
                }
            ],
        }

    backend = PolicyBackend(check, "goal")
    first = await execute(backend, [("review", "review")])
    assert first["status"] == "continuing"
    assert len(backend.calls) == 1
    assert first["repairs"] == 1
    result = await build_verification_graph(backend).ainvoke(first, {"recursion_limit": 100})
    assert result["status"] == "completed"
    assert result["repairs"] == 1
    assert len(backend.calls) == 2
    assert backend.finalizations == 0


async def test_goal_does_not_consider_rewritten_sources_alone_to_be_progress():
    async def check(backend, selected, state):
        return {
            **report("failed"),
            "acceptance_items": [
                {
                    "requirement": "The stored value survives a reload.",
                    "status": "failed",
                    "evidence": "Reload still loses the stored value.",
                    "dependency_paths": ["app.py"],
                    "process_ids": [],
                }
            ],
        }

    backend = PolicyBackend(check, "goal")
    state = await execute(backend, [("review", "review")])
    for _ in range(5):
        if state["status"] != "continuing":
            break
        state = await build_verification_graph(backend).ainvoke(state, {"recursion_limit": 100})
    assert state["status"] == "incomplete"
    assert backend.repairs <= 3
    assert "progress" in state["completion_reason"].lower()


@pytest.mark.parametrize("limit", [0, 1])
async def test_goal_strategy_adjustment_cannot_bypass_an_explicit_repair_limit(limit):
    async def check(backend, selected, state):
        return {
            **report("failed"),
            "acceptance_items": [
                {
                    "requirement": "The stored value survives a reload.",
                    "status": "failed",
                    "evidence": "The stored value is still missing after reload.",
                    "dependency_paths": ["app.py"],
                    "process_ids": [],
                }
            ],
        }

    backend = PolicyBackend(check, "goal")
    backend.max_repairs = limit
    state = await execute(backend, [("review", "review")])
    for _ in range(3):
        state = await build_verification_graph(backend).ainvoke(state, {"recursion_limit": 100})
    assert backend.repairs == limit
    assert state["status"] == "incomplete"
    assert not state.get("goal_adjustment_used", False)


async def test_goal_retains_an_omitted_failed_requirement_instead_of_accepting_a_smaller_report():
    async def check(backend, selected, state):
        if backend.repairs:
            return report()
        return {
            **report("failed"),
            "acceptance_items": [
                {
                    "requirement": "The saved value survives reload.",
                    "status": "failed",
                    "evidence": "Reload loses the value.",
                    "dependency_paths": ["app.py"],
                    "process_ids": [],
                }
            ],
        }

    backend = PolicyBackend(check, "goal")
    state = await execute(backend, [("review", "review")])
    state = await build_verification_graph(backend).ainvoke(state, {"recursion_limit": 100})
    assert state["status"] != "completed"
    assert state["reports"]["review"]["report"]["acceptance_items"][0]["status"] == "failed"


async def test_goal_cannot_pass_an_old_criterion_by_reusing_its_id_for_a_different_requirement():
    async def check(backend, selected, state):
        identity = next(
            iter(
                state.get("goal_obligations", {})
                .get("review", {})
                .get("report", {})
                .get("acceptance_items", [])
            ),
            {},
        ).get("criterion_id")
        return {
            **report("failed" if not backend.repairs else "passed"),
            "acceptance_items": [
                {
                    "requirement": "The saved value survives reload."
                    if not backend.repairs
                    else "A title exists.",
                    "status": "failed" if not backend.repairs else "passed",
                    "evidence": "Observed the declared condition.",
                    "dependency_paths": ["app.py"],
                    "process_ids": [],
                    **({"criterion_id": identity} if identity else {}),
                }
            ],
        }

    backend = PolicyBackend(check, "goal")
    state = await execute(backend, [("review", "review")])
    state = await build_verification_graph(backend).ainvoke(state, {"recursion_limit": 100})
    assert state["status"] != "completed"
    assert state["reports"]["review"]["report"]["acceptance_items"][0]["status"] == "failed"


async def test_turning_goal_on_requires_goal_depth_instead_of_reusing_a_standard_review():
    async def check(backend, selected, state):
        return report()

    backend = PolicyBackend(check, "standard")
    state = await execute(backend, [("review", "review")])
    assert state["status"] == "completed"
    assert backend.calls == ["review"]
    backend.strategy = "goal"
    state = await build_verification_graph(backend).ainvoke(state, {"recursion_limit": 100})
    assert backend.calls == ["review", "review"]
    assert state["status"] == "completed"
    assert state["reports"]["review"]["policy_strategy"] == "goal"


@pytest.mark.parametrize("strategy", ["standard", "goal"])
async def test_optional_preferences_do_not_trigger_another_quality_loop(strategy):
    async def check(backend, selected, state):
        return report("failed" if selected.name == "optional" else "passed")

    backend = PolicyBackend(check, strategy)
    snapshot = await backend.capture()
    checks = [
        VerificationCheck(
            name=name,
            stage="review",
            instructions="Check the declared scope.",
            required=name != "optional",
        ).model_dump(mode="json")
        for name in ["required", "optional"]
    ]
    result = await build_verification_graph(backend).ainvoke(
        {
            "baseline": snapshot,
            "snapshot": snapshot,
            "original_paths": ["app.py"],
            "changed_paths": [],
            "checks": checks,
            "reports": {},
            "pending": [],
            "collected": [],
            "repairs": 0,
            "stabilization": 0,
            "status": "started",
            "messages": [],
        },
        {"recursion_limit": 100},
    )
    assert result["status"] == "completed"
    assert result["reports"]["optional"]["report"]["status"] == "failed"
    assert backend.finalizations == backend.repairs == 0


async def test_two_independent_failures_do_not_reset_an_exhausted_product_repair_limit():
    async def check(backend, selected, state):
        return report("failed")

    backend = PolicyBackend(check, "standard")
    backend.max_repairs = 1
    state = await execute(backend, [("review", "review")])
    assert backend.calls == ["review", "review"] and backend.repairs == 1
    assert backend.finalizations == 0 and state["status"] == "incomplete"
    assert state["reports"]["review"]["report"]["status"] == "failed"
