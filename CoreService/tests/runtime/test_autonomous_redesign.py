"""The main agent can redesign without a planning call or a weaker acceptance gate."""

import hashlib
import json

import pytest

from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_skills import system_text
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from tests.runtime.test_workflow_delivery import reply, text_history, workflow_view


@pytest.mark.parametrize("mode", ["standard", "sim"])
async def test_main_redesigns_and_new_source_is_verified_before_one_final_delivery(
    execution, tmp_path, mode
):
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "design",
                "stage": "review",
                "paths": ["*.md"],
                "instructions": "Inspect the documented design.",
            },
            {
                "name": "source",
                "stage": "review",
                "paths": ["*.js"],
                "instructions": "Inspect the newly introduced source.",
            },
        ],
        max_repairs=1,
    )
    document = json.loads(execution[4].read_text())
    document["settings"]["harness_mode"] = mode
    execution[4].write_text(json.dumps(document))
    phases = []
    reads = []
    stages = {"implementation": 0, "repair": 0, "delivery": 0}
    requirement = "Inspect the assigned design document or source declaration."

    async def respond(payload):
        if schema_name(payload) == "IntentDecision":
            return json_stream(
                {
                    **decision(),
                    "acceptance_outcomes": [
                        {
                            "requirement": requirement,
                            "kind": "documentation",
                            "viewports": [],
                            "persistent": False,
                        }
                    ],
                }
            )
        if schema_name(payload) == "VerificationReport":
            source = "Inspect the newly introduced source." in json.dumps(payload["messages"])
            path = "engine.js" if source else "guide.md"
            phases.append("source" if source else "design")
            if not any(message["role"] == "tool" for message in payload["messages"]):
                reads.append(path)
                return tool_stream([("read_file", {"path": path})])
            redesigned = (tmp_path / "project" / "engine.js").exists()
            if source:
                assert redesigned
                value = report(dependencies=[path])
            else:
                value = report("passed" if redesigned else "failed", dependencies=[path])
                value["affected_paths"] = [] if redesigned else [path]
            value["acceptance_items"] = [
                {
                    "requirement": "The implementation follows the documented design."
                    if source
                    else "The design delegates executable behavior to its own module.",
                    "status": value["status"],
                    "evidence": "Read the current source after the architecture decision.",
                    "dependency_paths": [path],
                    "process_ids": [],
                },
                {
                    "requirement": requirement,
                    "status": value["status"],
                    "evidence_kind": "inspection",
                    "evidence": "Inspected the assigned artifact's design and declarations.",
                    "dependency_paths": [path],
                    "process_ids": [],
                },
            ]
            return json_stream(value)
        view = workflow_view(payload)
        assert view["strategy_owner"] == "main_agent"
        stage = view["stage"]
        write = "write" if mode == "sim" else "write_file"
        stages[stage] += 1
        phases.append(stage)
        if stage == "implementation":
            assert not view["delivery_allowed"]
            if stages[stage] == 1:
                return tool_stream([(write, {"path": "guide.md", "content": "Draft."})])
            return reply("The initial design is ready for assessment.")
        if stage == "repair":
            prompt = system_text(payload)
            if mode == "standard":
                assert "Evidence of a design flaw can justify redesign" in prompt
            else:
                assert "justified redesign" in str(payload["messages"])
                assert all(t["function"]["name"] != "start_agent_task" for t in payload["tools"])
            assert "Only the primary agent or admitted developer" not in prompt
            if stages[stage] == 1:
                return tool_stream(
                    [
                        (
                            write,
                            {"path": "engine.js", "content": "export const ready = true;"},
                        ),
                        (
                            write,
                            {
                                "path": "guide.md",
                                "content": "Uses engine.js.",
                                "expected_digest": "sha256:"
                                + hashlib.sha256(b"Draft.").hexdigest(),
                            },
                        ),
                    ]
                )
            return reply("The design now has an executable module; relevant evidence is ready.")
        assert view["delivery_allowed"]
        assert view["verification_status"] == "completed"
        assert sorted(reads) == ["engine.js", "guide.md", "guide.md"]
        return reply("The revised design and source have passed the applicable checks.")

    transport(execution, respond)
    # This scenario needs three independent module checks, so select Goal explicitly.
    run = await start(execution, session, verification_strategy="goal")
    assert run.harness_mode == mode
    assert run.status == "succeeded", (run.reason, stages, phases)
    assert stages == {"implementation": 2, "repair": 2, "delivery": 1}
    assert len(phases) == 11
    verification = next(
        phase
        for phase in reversed(run.phases)
        if phase.phase == "verify" and phase.status == "completed"
    )
    assert verification.details["verification_selection"]["checks"] == {
        "design": "previous_failed",
        "source": "no_report",
    }
    assert (
        verification.details["verification_selection"]["snapshot_digest"]
        == (verification.details["snapshot"]["digest"])
    )
    assert (tmp_path / "project" / "engine.js").read_text() == "export const ready = true;"
    public = await text_history(execution, session)
    assert public.count("The revised design and source have passed the applicable checks.") == 1
    assert "The initial design is ready for assessment." not in public
