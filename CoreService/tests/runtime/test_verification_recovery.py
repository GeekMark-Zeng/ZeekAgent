"""A resumed verifier cannot expand the original repair scope with its generated test files."""

import json
from pathlib import Path

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.application.agents import AgentService
from zeekagent.application.run_collections import RunCollectionService
from zeekagent.application.run_continuations import RunContinuationService
from zeekagent.application.run_inputs import RunInputService
from zeekagent.domain.agents import AgentCreate
from zeekagent.domain.runs import RunInputCreate
from zeekagent.persistence.blobs import content_digest


async def test_verifier_generated_files_do_not_enter_repair_scope_after_question_resume(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "test",
                "agent": "tester",
                "stage": "test",
                "instructions": "Write the requested test and inspect the current implementation.",
            }
        ],
    )
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "tester",
                    "type": "sub",
                    "extends": "builtin",
                    "tools": ["read_file", "write_file", "ask_user"],
                },
            }
        ),
        "asking-tester",
    )
    calls = 0
    generated = False
    repaired = False

    async def respond(payload):
        nonlocal calls, generated, repaired
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "app.py", "content": "broken\n"})])
        if schema_name(payload) == "VerificationReport":
            results = [message for message in payload["messages"] if message["role"] == "tool"]
            if not generated:
                generated = True
                return tool_stream(
                    [("write_file", {"path": "test_app.py", "content": "test evidence\n"})]
                )
            if len(results) == 1 and json.loads(results[0]["content"]).get("path") == "test_app.py":
                return tool_stream([("ask_user", {"prompt": "Confirm the expected behavior."})])
            if not any(
                json.loads(message["content"]).get("path") == "app.py" for message in results
            ):
                return tool_stream([("read_file", {"path": "app.py"})])
            return json_stream(report("passed" if repaired else "failed"))
        if (
            "Repair the demonstrated defects" in json.dumps(payload["messages"][0]["content"])
            and not repaired
        ):
            repaired = True
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "test_app.py",
                            "content": "erase evidence\n",
                            "expected_digest": content_digest(b"test evidence\n"),
                        },
                    ),
                    (
                        "write_file",
                        {
                            "path": "app.py",
                            "content": "fixed\n",
                            "expected_digest": content_digest(b"broken\n"),
                        },
                    ),
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "waiting_input", run
    questions = await RunCollectionService(runs.database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    await RunInputService(runs.database).submit(
        run.id,
        RunInputCreate(
            kind="answer",
            question_id=questions.items[0]["id"],
            expected_generation=run.generation,
            input={"content_blocks": [{"type": "text", "text": "Confirm the stated behavior."}]},
        ),
        run.version,
        "answer",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(run.id)
    await driver.execute(await runs.claim("continued-verification"))
    final = await runs.get(run.id)
    assert final.status == "succeeded", final
    copy, *_ = await services(execution, session)
    assert repaired
    assert (Path(copy.root_path) / "app.py").read_text() == "fixed\n"
    assert (Path(copy.root_path) / "test_app.py").read_text() == "test evidence\n"
    assert all(
        phase.details["original_paths"] == ["app.py"]
        for phase in final.phases
        if phase.phase in {"verify", "fix"}
    )
