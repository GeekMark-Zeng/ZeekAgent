"""Retained Goal outcomes require current receipts for their own input closure."""

from types import SimpleNamespace

import pytest

from tests.runtime.test_goal_scheduler import PolicyBackend
from tests.runtime.test_verification_graph import execute, report
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification import verification_stage
from zeekagent.adapters.engines.langgraph.verification.verification_graph import (
    build_verification_graph,
)


class FinalBackend(PolicyBackend):
    async def evidence_current(self, item, snapshot):
        stage = SimpleNamespace(parent=self.parent, snapshots=PipelineSnapshots(self.parent))
        return await verification_stage.VerificationStage.evidence_current(stage, item, snapshot)


class ModuleBackend(PolicyBackend, PipelineSnapshots):
    async def task_changes(self, paths):
        return paths


async def test_legacy_report_procedure_cannot_hide_two_independent_unresolved_findings():
    async def check(backend, selected, state):
        return {
            **report("failed"),
            "findings": ["The entry has no styles.", "Undo loses the passenger position."],
            "acceptance_items": [
                {
                    "requirement": "Return supported findings and actual verification evidence.",
                    "status": "failed",
                    "evidence": "Two observed defects.",
                    "dependency_paths": ["app.py"],
                    "process_ids": [],
                }
            ],
        }

    first = await execute(PolicyBackend(check, "goal"), [("review", "review")])
    tracked = first["goal_obligations"]["review"]["report"]["acceptance_items"]
    assert {item["evidence"] for item in tracked} == {
        "The entry has no styles.",
        "Undo loses the passenger position.",
    }
    assert len({item["criterion_id"] for item in tracked}) == 2


async def test_satisfying_only_a_report_procedure_cannot_close_a_goal():
    async def check(backend, selected, state):
        return {
            **report(),
            "acceptance_items": [
                {
                    "requirement": "Return supported findings and actual verification evidence.",
                    "status": "passed",
                    "evidence": "The report was submitted.",
                    "dependency_paths": ["app.py"],
                    "process_ids": [],
                }
            ],
        }

    result = await execute(PolicyBackend(check, "goal"), [("review", "review")])
    assert result["status"] != "completed"
    assert result["reports"]["review"]["report"]["status"] == "blocked"


@pytest.mark.parametrize("backend_type", [FinalBackend, ModuleBackend])
@pytest.mark.parametrize("receipt_current", [True, False])
async def test_retained_goal_item_requires_its_current_receipt(
    monkeypatch, backend_type, receipt_current
):
    async def reusable(parent, snapshot, *, identifiers):
        return {"stable-process": {}} if receipt_current else {}

    monkeypatch.setattr(verification_stage, "reusable_processes", reusable)
    from zeekagent.adapters.engines.langgraph.verification import verification_reuse

    monkeypatch.setattr(verification_reuse, "reusable_processes", reusable)

    async def check(backend, selected, state):
        items = [
            {
                "requirement": "The repaired application meets its assertion.",
                "status": "passed" if backend.repairs else "failed",
                "evidence": "Observed the current application.",
                "dependency_paths": ["app.py"],
                "process_ids": [],
            }
        ]
        if not backend.repairs:
            items.append(
                {
                    "requirement": "The separate stable module meets its assertion.",
                    "status": "passed",
                    "evidence": "Observed the stable module in its recorded process.",
                    "dependency_paths": ["other.py"],
                    "process_ids": ["stable-process"],
                }
            )
        return {
            **report("passed" if backend.repairs else "failed"),
            "dependency_paths": ["app.py"] if backend.repairs else ["app.py", "other.py"],
            "process_ids": ["stable-process"] if not backend.repairs else [],
            "acceptance_items": items,
        }

    backend = backend_type(check, "goal")
    backend.parent = backend.tools = SimpleNamespace()
    first = await execute(backend, [("review", "review")])
    result = await build_verification_graph(backend).ainvoke(first, {"recursion_limit": 100})
    retained = result["reports"]["review"]["report"]["acceptance_items"]
    stable = next(item for item in retained if item["dependency_paths"] == ["other.py"])
    assert stable["status"] == ("passed" if receipt_current else "blocked")
    assert (result["status"] == "completed") is receipt_current
    assert len(backend.calls) == 2
