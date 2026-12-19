"""Architectural repairs expand evidence obligations without repeating unaffected work."""

from types import SimpleNamespace

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from tests.runtime.test_verification_graph import Backend, execute, report
from zeekagent.adapters.engines.langgraph.verification.verification_graph import (
    VerificationState,
    build_verification_graph,
)
from zeekagent.adapters.engines.langgraph.verification.verification_stage import VerificationStage
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import VerificationCheck, VerificationSettings


class AdaptiveBackend(Backend):
    def __init__(self, check, settings):
        super().__init__(check)
        self.settings = settings

    def checks_for(self, changed):
        return VerificationStage.checks_for(self, changed)

    async def repair(self, state):
        self.repairs += 1
        self.write("app.py", "imported implementation")
        self.write("engine.js", "extracted implementation")
        return state["messages"]


def settings():
    return VerificationSettings(
        checks=[
            VerificationCheck(name="tests", stage="test", instructions="Check Python."),
            VerificationCheck(
                name="review", stage="review", instructions="Check unchanged dependencies."
            ),
            VerificationCheck(
                name="javascript", stage="test", instructions="Check JavaScript.", paths=["*.js"]
            ),
        ]
    )


async def test_redesign_adds_new_checks_and_reuses_unaffected_reports():
    async def check(backend, selected, state):
        if selected.name == "tests":
            return report("passed" if backend.repairs else "failed")
        return report(dependencies=["engine.js" if selected.name == "javascript" else "other.py"])

    backend = AdaptiveBackend(check, settings())
    selections = []

    async def publish(state):
        if state["status"] == "started":
            selections.append(state.get("verification_selection"))

    backend.publish = publish
    result = await execute(backend, [("tests", "test"), ("review", "review")])
    assert result["status"] == "completed"
    assert backend.repairs == 1
    assert backend.calls == ["tests", "review", "tests", "javascript"]
    assert set(result["reports"]) == {"tests", "review", "javascript"}
    assert result["changed_paths"] == ["app.py", "engine.js"]
    assert not backend.limitations
    assert selections[-1]["checks"] == {
        "tests": "previous_failed",
        "review": "unchanged_evidence",
        "javascript": "no_report",
    }


async def test_new_check_failure_cannot_be_hidden_by_a_redesign():
    async def check(backend, selected, state):
        failed = selected.name == "javascript" or not backend.repairs
        return report("failed" if failed else "passed")

    backend = AdaptiveBackend(check, settings())
    backend.max_repairs = 1
    result = await execute(backend, [("tests", "test")])
    assert result["status"] == "incomplete"
    assert result["reports"]["javascript"]["report"]["status"] == "failed"
    assert backend.repairs == 1
    assert len(backend.limitations) == 1


def test_automatic_documentation_check_upgrades_after_source_is_added():
    backend = SimpleNamespace(settings=VerificationSettings())
    before = VerificationStage.checks_for(backend, ["README.md"])
    after = VerificationStage.checks_for(backend, ["README.md", "engine.js"])
    assert len(before) == len(after) == 1
    assert not before[0].requires_process
    assert after[0].requires_process


async def test_resumed_redesign_keeps_prior_effects_and_expanded_obligations():
    effects = []

    async def check(backend, selected, state):
        if selected.name == "review":
            return report(dependencies=["other.py"])
        if selected.name == "javascript":
            answer = interrupt({"kind": "missing_dependency"})
            assert answer == "dependency-ready"
        return report(
            "passed" if backend.repairs else "failed",
            dependencies=["engine.js" if selected.name == "javascript" else "app.py"],
        )

    backend = AdaptiveBackend(check, settings())
    original_repair = backend.repair

    async def repair(state):
        effects.append("redesign")
        return await original_repair(state)

    backend.repair = repair
    graph = build_verification_graph(backend)

    builder = StateGraph(VerificationState)
    builder.add_node("verify", graph)
    builder.add_edge(START, "verify")
    builder.add_edge("verify", END)
    parent = builder.compile(checkpointer=InMemorySaver())
    baseline = await backend.capture()
    backend.write("app.py", "implemented")
    config = {"configurable": {"thread_id": "adaptive-repair"}}
    state = {
        "baseline": baseline,
        "snapshot": await backend.capture(),
        "original_paths": ["app.py"],
        "changed_paths": ["app.py"],
        "checks": [settings().checks[0].model_dump(mode="json")],
        "reports": {},
        "pending": [],
        "collected": [],
        "repairs": 0,
        "stabilization": 0,
        "status": "started",
        "messages": [],
    }
    paused = await parent.ainvoke(state, config)
    assert paused["__interrupt__"][0].value == {"kind": "missing_dependency"}
    assert effects == ["redesign"]
    before_resume = list(backend.calls)

    result = await parent.ainvoke(
        Command(resume={paused["__interrupt__"][0].id: "dependency-ready"}), config
    )
    assert not result.get("__interrupt__"), (backend.calls, effects, result.get("__interrupt__"))
    assert result["status"] == "completed"
    assert effects == ["redesign"]
    assert backend.calls == [*before_resume, "javascript"]
    assert set(result["reports"]) == {"tests", "review", "javascript"}
    assert result["reports"]["javascript"]["check_digest"] == content_digest(
        settings().checks[-1].model_dump(mode="json")
    )


async def test_new_dependency_before_assessment_is_checked_before_completion():
    async def check(backend, selected, state):
        if selected.name == "tests" and "engine.js" not in backend.tree:
            backend.write("engine.js", "a new dependency")
        return report(dependencies=["engine.js" if selected.name == "javascript" else "app.py"])

    backend = AdaptiveBackend(check, settings())
    result = await execute(backend, [("tests", "test"), ("review", "review")])
    assert result["status"] == "completed"
    assert backend.calls == ["tests", "review", "javascript"]
    assert result["changed_paths"] == ["app.py", "engine.js"]
    assert backend.repairs == 0
    assert not backend.limitations


async def test_reselecting_checks_cannot_waive_an_existing_required_obligation():
    async def check(backend, selected, state):
        assert selected.required
        return report("skipped")

    backend = AdaptiveBackend(
        check,
        VerificationSettings(
            checks=[
                VerificationCheck(
                    name="tests", stage="test", instructions="Check Python.", required=False
                )
            ]
        ),
    )
    result = await execute(backend, [("tests", "test")])
    assert result["status"] == "incomplete"
    assert result["reports"]["tests"]["report"]["status"] == "blocked"
    assert backend.repairs == 0


async def test_stronger_execution_requirement_invalidates_the_previous_source_only_report():
    verified_requirements = []

    class Strengthened(Backend):
        def checks_for(self, changed):
            return [
                VerificationCheck(
                    name="review",
                    stage="review",
                    instructions="Verify the assignment.",
                    requires_process="engine.js" in changed,
                )
            ]

    async def check(backend, selected, state):
        verified_requirements.append(selected.requires_process)
        if not selected.requires_process:
            backend.write("engine.js", "new source code")
        return report()

    backend = Strengthened(check)
    result = await execute(backend, [("review", "review")])
    assert result["status"] == "completed"
    assert verified_requirements == [False, True]
    assert result["checks"][0]["requires_process"] is True
    assert backend.repairs == 0


async def test_pause_explains_the_remaining_gap_before_long_receipt_proofs():
    blocker = "The required 320px rendered layout cannot be checked without a browser."

    async def check(backend, selected, state):
        return {
            **report("blocked"),
            "summary": "The process receipt and its input digests were validated. " * 30,
            "findings": [blocker],
        }

    backend = Backend(check)
    result = await execute(backend, [("review", "review")])
    assert result["status"] == "incomplete"
    assert len(backend.limitations) == 1
    assert blocker in backend.limitations[0]
    assert "input digests were validated" not in backend.limitations[0]
