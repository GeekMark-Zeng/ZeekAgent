"""Native SDK workers must execute tools before producing their delivery report."""

import asyncio
import json

import httpx2

from tests.integrations.test_sdk_models import sdk_runtime as sdk_runtime
from tests.runtime.delivery_streams import delivery_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.storage.internal.persistence.agent_task_repository import AgentTaskRepository


async def test_native_implementation_worker_writes_a_candidate_and_returns_its_report(
    execution, tmp_path, sdk_runtime
):
    runs, driver, _, _, config_path, document = execution
    sdk_root, reference = sdk_runtime
    provider = document["providers"]["test"]["definition"]
    provider.update(integration_id="chatdeepseek", sdk_runtime_ref=reference)
    provider["model_profiles"][0].update(structured_output=False, reasoning=True)
    config_path.write_text(json.dumps(document))
    project = tmp_path / "project"
    session = await workspace_session(execution, project)
    run = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, run.development_id)
    child_calls = parent_calls = 0

    async def respond(request):
        nonlocal child_calls, parent_calls
        payload = json.loads(request.content)
        if "Classify the user's current goal" in json.dumps(payload["messages"][0]):
            stream = json_stream(decision())
        elif "Complete this one admitted assignment" in json.dumps(payload["messages"][0]):
            child_calls += 1
            stream = (
                tool_stream([("write_file", {"path": "logic.py", "content": "value = 42\n"})])
                if child_calls == 1
                else delivery_stream()
            )
        else:
            parent_calls += 1
            if parent_calls > 1:
                await asyncio.Event().wait()
            stream = tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Implement the value",
                            "purpose": "implementation",
                            "task": "Create logic.py with value 42.",
                            "writable_paths": ["logic.py"],
                            "acceptance_criteria": ["The value equals 42."],
                        },
                    )
                ]
            )
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    driver.factory_builder = lambda authorize: ModelFactory(
        driver.credentials, authorize, transport=httpx2.MockTransport(respond), data_dir=sdk_root
    )
    running = asyncio.create_task(driver.execute(await runs.claim("native-implementation")))
    try:
        async with asyncio.timeout(40):
            while True:
                tasks = await repository.list()
                if tasks and tasks[0].status not in {"queued", "running"}:
                    break
                await asyncio.sleep(0.05)
        assert tasks[0].status == "succeeded", tasks[0].result
        assert tasks[0].result["delivery"]["snapshot_id"]
        assert child_calls == 2
        assert not (project / "logic.py").exists()
    finally:
        control = driver.controls.get(run.id)
        if control is not None:
            await control.stop("shutdown")
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
