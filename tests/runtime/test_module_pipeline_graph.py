"""Run module tools, persistent specialist workers and final gates through the native graph."""

import asyncio
import tempfile

from sqlalchemy import select

from tests.integration.test_models import chat_stream
from tests.runtime.background_runs import finish_background_run
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.development_repository import get_development
from zeekagent.adapters.storage.internal.persistence.execution_tables import attempts
from zeekagent.adapters.storage.internal.persistence.file_ownership import records
from zeekagent.adapters.storage.internal.persistence.module_pipeline import load_pipeline


def documentation_plan():
    return {
        "design_summary": "Update the guide directly without introducing additional modules.",
        "requirements": {"guide": "The guide describes the current behavior."},
        "modules": [
            {
                "id": "guide",
                "owner_key": "main",
                "objective": "Update the guide.",
                "files": ["guide.md"],
                "acceptance_criteria": ["The guide contains the current behavior."],
                "parallel_notes": "One main writer; review begins after its fixed delivery.",
            }
        ],
        "scopes": [
            {
                "id": "guide-review",
                "level": "overall",
                "module_ids": ["guide"],
                "requirement_ids": ["guide"],
                "check": {
                    "name": "guide-review",
                    "stage": "review",
                    "instructions": "Read guide.md and confirm it describes the current behavior.",
                },
            }
        ],
    }


async def wait_for_check(database, development_id, scope_id):
    """Let the real service scheduler progress without generating model polling turns."""
    async with asyncio.timeout(12):
        while True:
            async with database.engine.connect() as connection:
                state = await load_pipeline(connection, development_id)
            record = state.checks.get(scope_id) if state else None
            if record and record.status in {"passed", "failed", "blocked"}:
                assert record.status == "passed", record.model_dump(mode="json")
                return
            await asyncio.sleep(0.02)


async def drive(execution, accepted):
    runs, driver, *_ = execution
    async with asyncio.timeout(60):
        await driver.execute(await runs.claim("module-graph"))
        if (await runs.get(accepted.id)).status == "running":
            await finish_background_run(runs, driver, accepted.id)
    return await runs.get(accepted.id)


async def diagnostics(execution, run):
    async with execution[0].database.engine.connect() as connection:
        values = list(await connection.scalars(select(attempts.c.snapshot_json)))
    return {
        "run_status": run.status,
        "attempt_errors": [value.get("error") for value in values if value.get("error")],
        "model_requests": len(execution[3]),
    }


async def test_main_delivery_corrects_rejected_plan_then_runs_one_durable_final_review(
    execution, tmp_path, monkeypatch
):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    session = await configure(execution, tmp_path, max_repairs=0)
    runs, _, *_ = execution
    accepted = await accept(runs, session)
    parent_calls, verifier_calls = 0, 0

    async def respond(payload):
        nonlocal parent_calls, verifier_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if schema_name(payload) == "VerificationReport":
            verifier_calls += 1
            if not any(item["role"] == "tool" for item in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            assert "Current documented behavior." in str(payload["messages"])
            return json_stream(report(dependencies=["guide.md"]))
        parent_calls += 1
        if parent_calls == 1:
            invalid = documentation_plan()
            invalid["design_summary"] = "private-design-not-for-error-feedback"
            invalid["scopes"][0]["input_paths"] = ["."]
            return tool_stream([("configure_module_pipeline", {"plan": invalid})])
        if parent_calls == 2:
            returned = next(
                item for item in reversed(payload["messages"]) if item["role"] == "tool"
            )
            assert "plan.scopes.0.input_paths.0" in returned["content"]
            assert "input_paths=[]" in returned["content"]
            assert "private-design-not-for-error-feedback" not in returned["content"]
            async with runs.database.engine.connect() as connection:
                assert await load_pipeline(connection, accepted.development_id) is None
            assert await AgentTaskRepository(runs.database, accepted.development_id).list() == []
        steps = {
            2: ("configure_module_pipeline", {"plan": documentation_plan()}),
            3: ("write_file", {"path": "guide.md", "content": "Current documented behavior."}),
            4: ("publish_module_delivery", {"module_id": "guide", "summary": "Guide updated."}),
            5: ("get_module_pipeline", {}),
            6: ("accept_module_delivery", {"module_id": "guide", "version": 1}),
        }
        if parent_calls == 6:
            await wait_for_check(runs.database, accepted.development_id, "guide-review")
        if parent_calls in steps:
            available = {item["function"]["name"] for item in payload.get("tools", [])}
            assert steps[parent_calls][0] in available
            return tool_stream([steps[parent_calls]])
        assert parent_calls <= 9, str(payload["messages"][-4:])
        return chat_stream()

    transport(execution, respond)
    run = await drive(execution, accepted)
    assert run.status == "succeeded", str(await diagnostics(execution, run))
    tasks = await AgentTaskRepository(runs.database, run.development_id).list()
    assert len(tasks) == 2 and all(task.managed_by == "verification" for task in tasks)
    assert {task.contract.title for task in tasks} == {"guide-review", "review"}
    assert verifier_calls == 4
    async with runs.database.engine.connect() as connection:
        state = await load_pipeline(connection, run.development_id)
        development = await get_development(connection, run.development_id)
    assert state.deliveries["guide"].status == "accepted"
    assert state.checks["guide-review"].status == "passed"
    assert development.status == "completed"
    phases = [phase for phase in run.phases if phase.phase == "verify"]
    assert phases[-1].status == "completed"
    assert phases[-1].details["required_checks"] == [
        "module-pipeline:guide-review",
        "module-pipeline:project_review",
    ]


async def test_without_module_plan_keeps_existing_document_verification(
    execution, tmp_path, monkeypatch
):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    session = await configure(execution, tmp_path, max_repairs=0)
    runs, _, *_ = execution
    accepted = await accept(runs, session)
    parent_calls, verifier_calls = 0, 0

    async def respond(payload):
        nonlocal parent_calls, verifier_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if schema_name(payload) == "VerificationReport":
            verifier_calls += 1
            if not any(item["role"] == "tool" for item in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(report(dependencies=["guide.md"]))
        parent_calls += 1
        if parent_calls == 1:
            available = {item["function"]["name"] for item in payload.get("tools", [])}
            assert {"configure_module_pipeline", "publish_module_delivery"} <= available
            return tool_stream([("write_file", {"path": "guide.md", "content": "Updated guide."})])
        return chat_stream()

    transport(execution, respond)
    run = await drive(execution, accepted)
    assert run.status == "succeeded", str(await diagnostics(execution, run))
    assert verifier_calls == 2
    async with runs.database.engine.connect() as connection:
        assert await load_pipeline(connection, run.development_id) is None
    verification = next(phase for phase in run.phases if phase.phase == "verify")
    assert verification.status == "completed"
    assert verification.details["reports"]["review"]["report"]["status"] == "passed"


async def test_standard_module_contract_reports_unmet_independent_scopes_without_a_third_worker(
    execution, tmp_path, monkeypatch
):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    session = await configure(execution, tmp_path, max_repairs=0)
    runs, _, *_ = execution
    accepted = await accept(runs, session)
    plan = documentation_plan()
    plan["scopes"].extend(
        [
            {**plan["scopes"][0], "id": name, "check": {**plan["scopes"][0]["check"], "name": name}}
            for name in ["second-review", "third-review"]
        ]
    )
    parent_calls = 0

    async def respond(payload):
        nonlocal parent_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if schema_name(payload) == "VerificationReport":
            if not any(item["role"] == "tool" for item in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(report(dependencies=["guide.md"]))
        parent_calls += 1
        steps = {
            1: ("configure_module_pipeline", {"plan": plan}),
            2: ("write_file", {"path": "guide.md", "content": "Current documented behavior."}),
            3: ("publish_module_delivery", {"module_id": "guide", "summary": "Guide saved."}),
        }
        if parent_calls in steps:
            return tool_stream([steps[parent_calls]])
        return chat_stream()

    transport(execution, respond)
    run = await drive(execution, accepted)
    assert run.status == "succeeded", str(await diagnostics(execution, run))
    tasks = await AgentTaskRepository(runs.database, run.development_id).list()
    assert len(tasks) == 2
    verify = next(phase for phase in reversed(run.phases) if phase.phase == "verify")
    assert verify.status == "failed"
    assert verify.details["reason"] == "independent_review_limit"
    async with runs.database.engine.connect() as connection:
        development = await get_development(connection, run.development_id)
    assert development.status == "paused"
    assert development.module_pipeline.deliveries["guide"].status == "delivered"
    from zeekagent.adapters.storage.api.verification_policy import VerificationPolicyRepository
    from zeekagent.domain.commands import GoalArguments

    selected = await VerificationPolicyRepository(runs.database).execute(
        run.session_id,
        GoalArguments(
            development_id=development.id,
            action="on",
            run_id=run.id,
            expected_generation=run.generation,
            expected_policy_revision=1,
        ),
        "next-explicit-task-goal",
    )
    assert selected["effective_at"] == "next_explicit_task"
    assert selected["policy"]["strategy"] == "goal"
    assert selected["admissions_used"] == 2
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(await AgentTaskRepository(runs.database, run.development_id).list()) == 2


async def test_original_developer_continues_second_module_during_first_module_review(
    execution, tmp_path, monkeypatch
):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    session = await configure(execution, tmp_path, max_repairs=0)
    runs, _, *_ = execution
    accepted = await accept(runs, session, verification_strategy="goal")
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    plan = documentation_plan()
    plan["modules"] = [
        {
            **plan["modules"][0],
            "id": name,
            "owner_key": "writer",
            "objective": "Write module " + name,
            "files": [name + ".md"],
            "parallel_notes": "The same owner writes sequentially while fixed checks overlap.",
        }
        for name in ("a", "b")
    ]
    plan["scopes"] = [
        {
            "id": name,
            "level": level,
            "module_ids": modules,
            "requirement_ids": ["guide"],
            "check": {
                "name": name,
                "stage": "review",
                "instructions": marker
                + ": read the assigned Markdown files and verify their text.",
            },
        }
        for name, level, modules, marker in (
            ("a-local", "module", ["a"], "CHECK_A_ONLY"),
            ("b-local", "module", ["b"], "CHECK_B_ONLY"),
            ("ab-group", "group", ["a", "b"], "CHECK_PAIR"),
            ("overall", "overall", ["a", "b"], "CHECK_OVERALL"),
        )
    ]
    review_started, second_written, overlap_confirmed = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    parent_calls, developer_calls = 0, 0
    overlap_observed = False

    async def owner_finished():
        async with asyncio.timeout(15):
            while True:
                owners = [task for task in await repository.list() if task.contract.owner_key]
                if owners and owners[0].status == "succeeded":
                    return owners[0]
                assert not owners or owners[0].status in {"queued", "running"}, owners
                await asyncio.sleep(0.02)

    async def respond(payload):
        nonlocal parent_calls, developer_calls, overlap_observed
        available = {item["function"]["name"] for item in payload.get("tools", [])}
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if "DeliveryReport" in available or schema_name(payload) == "DeliveryReport":
            developer_calls += 1
            assert "publish_module_delivery" in available
            steps = {
                1: ("write_file", {"path": "a.md", "content": "Stable A delivery."}),
                2: ("publish_module_delivery", {"module_id": "a", "summary": "A is ready."}),
                3: ("write_file", {"path": "b.md", "content": "Independent B delivery."}),
                4: ("publish_module_delivery", {"module_id": "b", "summary": "B is ready."}),
            }
            if developer_calls == 3:
                await asyncio.wait_for(review_started.wait(), 15)
            if developer_calls == 4:
                second_written.set()
                await asyncio.wait_for(overlap_confirmed.wait(), 15)
            if developer_calls in steps:
                return tool_stream([steps[developer_calls]])
            return tool_stream(
                [
                    (
                        "DeliveryReport",
                        {
                            "status": "ready",
                            "summary": "Both module files were written and published.",
                            "criteria": [
                                {
                                    "criterion_id": "criterion-1",
                                    "status": "passed",
                                    "evidence": [
                                        "Both write_file and publication calls succeeded."
                                    ],
                                }
                            ],
                            "process_ids": [],
                            "findings": [],
                            "risks": [],
                        },
                    )
                ]
            )
        if schema_name(payload) == "VerificationReport":
            context = str(payload["messages"])
            first = "CHECK_A_ONLY" in context
            paths = (
                ["a.md"] if first else ["b.md"] if "CHECK_B_ONLY" in context else ["a.md", "b.md"]
            )
            if not any(item["role"] == "tool" for item in payload["messages"]):
                if first:
                    review_started.set()
                    await asyncio.wait_for(second_written.wait(), 15)
                    owners = [task for task in await repository.list() if task.contract.owner_key]
                    assert len(owners) == 1 and owners[0].status == "running"
                    overlap_observed = True
                    overlap_confirmed.set()
                return tool_stream([("read_file", {"path": path}) for path in paths])
            if first:
                assert "Stable A delivery." in context
            return json_stream(
                {
                    **report(dependencies=paths),
                    "acceptance_items": [
                        {
                            "requirement": "The assigned guide text matches the declared behavior.",
                            "status": "passed",
                            "evidence": "Read the actual current module text.",
                            "dependency_paths": paths,
                            "process_ids": [],
                        }
                    ],
                }
            )
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream([("configure_module_pipeline", {"plan": plan})])
        if parent_calls == 2:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "owner_key": "writer",
                            "task": "Write and publish A and B with their assigned ownership.",
                            "acceptance_criteria": [
                                "Both assigned module files are written and published."
                            ],
                            "writable_paths": ["a.md", "b.md"],
                            "title": "developer",
                            "purpose": "implementation",
                        },
                    )
                ]
            )
        if parent_calls == 3:
            return tool_stream([("get_module_pipeline", {})])
        if parent_calls >= 4:
            # A model request may be interrupted by an asynchronous completion event.
            # Choose the next action from durable progress, not a consumed request number.
            async with runs.database.engine.connect() as connection:
                state = await load_pipeline(connection, accepted.development_id)
            for name in ("a", "b"):
                delivery = state.deliveries.get(name)
                if delivery is None or delivery.status != "accepted":
                    await wait_for_check(runs.database, accepted.development_id, name + "-local")
                    return tool_stream(
                        [("accept_module_delivery", {"module_id": name, "version": 1})]
                    )
            owners = [task for task in await repository.list() if task.contract.owner_key]
            owner = owners[0]
            if owner.status != "accepted":
                owner = await owner_finished()
                return tool_stream(
                    [
                        (
                            "reply_agent_task",
                            {
                                "task_id": owner.id,
                                "expected_revision": owner.revision,
                                "action": "accept",
                            },
                        )
                    ]
                )
            await wait_for_check(runs.database, accepted.development_id, "overall")
        return chat_stream()

    transport(execution, respond)
    run = await drive(execution, accepted)
    assert run.status == "succeeded", str(await diagnostics(execution, run))
    assert overlap_observed
    tasks = await repository.list()
    owners = [task for task in tasks if task.contract.owner_key]
    assert len(owners) == 1 and owners[0].status == "accepted"
    # Registered scopes are supplemented by the required project review.
    assert len([task for task in tasks if task.managed_by == "verification"]) == 5
    async with runs.database.engine.connect() as connection:
        ownership = await records(connection, run.development_id, tmp_path / "project")
    assert {row["task_id"] for row in ownership} == {owners[0].id}
    assert {row["path"] for row in ownership} == {"a.md", "b.md"}
    assert not any(row["active"] for row in ownership)
