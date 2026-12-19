"""Exercise policy admission and quality closure through the real Agent kernel and tools."""

import hashlib

import pytest
from sqlalchemy import select

from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.development_repository import get_development
from zeekagent.domain.runs import TurnCreate


@pytest.mark.parametrize("strategy,expected_reviews", [("standard", 2), ("goal", 5)])
async def test_real_kernel_preserves_quality_and_uses_the_selected_task_policy(
    execution,
    tmp_path,
    strategy,
    expected_reviews,
):
    session = await configure(execution, tmp_path, checks=[])
    reviews = 0
    writes = 0
    last_write_call = False
    submitted = False
    main_read = False

    async def respond(payload):
        nonlocal reviews, writes, last_write_call, submitted, main_read
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision("question"))
        if schema_name(payload) == "VerificationReport":
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            reviews += 1
            failed = reviews < 5
            value = report("failed" if failed else "passed", dependencies=["guide.md"])
            value["affected_paths"] = ["guide.md"] if failed else []
            if strategy == "goal":
                value["acceptance_items"] = [
                    {
                        "requirement": f"Document required outcome {index}.",
                        "status": "passed" if index < reviews else "failed",
                        "evidence": "Inspected the current source text.",
                        "dependency_paths": ["guide.md"],
                        "process_ids": [],
                    }
                    for index in range(1, 5)
                ]
            return json_stream(value)
        final_main = strategy == "standard" and reviews >= 2
        final_delivery = not payload.get("tools")
        if final_delivery:
            return chat_stream()
        if final_main and not submitted and last_write_call:
            if not main_read:
                main_read = True
                return tool_stream([("read_file", {"path": "guide.md"})])
            assert any(
                tool["function"]["name"] == "submit_verification" for tool in payload["tools"]
            )
            submitted = True
            return tool_stream([("submit_verification", submission(paths=["guide.md"]))])
        if last_write_call:
            last_write_call = False
            return chat_stream()
        writes += 1
        last_write_call = True
        return tool_stream(
            [
                (
                    "write_file",
                    {
                        "path": "guide.md",
                        "content": f"Required outcomes: revision {writes}.",
                        **(
                            {
                                "expected_digest": "sha256:"
                                + hashlib.sha256(
                                    f"Required outcomes: revision {writes - 1}.".encode()
                                ).hexdigest()
                            }
                            if writes > 1
                            else {}
                        ),
                    },
                )
            ]
        )

    transport(execution, respond)
    runs, driver, *_ = execution
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Complete the documentation."}]},
            verification_strategy=strategy,
        ),
        "goal-runtime",
    )
    await driver.execute(await runs.claim("goal-test"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", run.reason
    assert reviews == expected_reviews, [phase.model_dump() for phase in run.phases]
    verify = next(phase for phase in reversed(run.phases) if phase.phase == "verify")
    assert verify.status == "completed", verify.details
    assert all(
        entry["report"]["status"] == "passed" for entry in verify.details["reports"].values()
    )
    async with runs.database.engine.connect() as connection:
        development = await get_development(connection, run.development_id)
        tasks = list(
            await connection.scalars(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.development_id == run.development_id,
                )
            )
        )
    assert development.status == "completed"
    assert development.verification_policy.strategy == strategy
    assert len(tasks) == expected_reviews
    assert all(task["contract"]["purpose"] == "verification" for task in tasks)
    if strategy == "goal":
        assert writes == 5
        assert not submitted
        assert len(verify.details["reports"]["acceptance"]["report"]["acceptance_items"]) == 4
    else:
        assert submitted
        assert verify.details["verification_route"]["executor"] == "main"
