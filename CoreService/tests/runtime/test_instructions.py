"""Verify that applicable instructions precede effects and have immutable observed sources."""

import json
from pathlib import Path

import httpx2

from tests.integrations.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_skills import system_text
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.contexts import ContextService
from zeekagent.application.jobs import JobService
from zeekagent.application.resources import ResourceService
from zeekagent.application.working_copies import WorkingCopyService
from zeekagent.integrations.models import ModelFactory


async def test_nested_instructions_defer_a_write_until_visible_and_keep_unrelated_rules_out(
    execution, tmp_path
):
    runs, driver, _, requests, config_path, config = execution
    config["settings"]["pipeline"] = {"intent": "off"}
    config_path.write_text(json.dumps(config))
    session_id = await workspace_session(execution, tmp_path / "project")
    session = await ResourceService(runs.database).get_session(session_id)
    artifacts = ArtifactService(runs.database, driver.settings)
    copies = WorkingCopyService(
        runs.database, driver.settings, JobService(runs.database), artifacts
    )
    copy = await copies.get(session.working_copy_id)
    root = Path(copy.root_path)
    (root / "AGENTS.md").write_text("Root instruction: use the amber protocol.")
    (root / "src").mkdir()
    (root / "src" / "AGENTS.md").write_text("Nested instruction: validate the violet property.")
    (root / "other").mkdir()
    (root / "other" / "AGENTS.md").write_text("Unrelated instruction: SILVER_BRANCH.")
    calls = [("write_file", {"path": "src/new.txt", "content": "verified"})]

    def handle(request):
        requests.append(json.loads(request.content))
        index = len(requests)
        if index == 2:
            assert not (root / "src" / "new.txt").exists()
            assert "violet property" in system_text(requests[-1])
        response = tool_stream(calls) if index <= 2 else chat_stream()
        if index == 2:
            response = response.replace("call_0", "retry_0")
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=response.encode()
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        driver.credentials, authorize, transport=httpx2.MockTransport(handle)
    )
    accepted = await accept(runs, session_id)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert len(requests) == 3
    assert "amber protocol" in system_text(requests[0])
    assert "violet property" not in system_text(requests[0])
    assert all("SILVER_BRANCH" not in system_text(request) for request in requests)
    assert (root / "src" / "new.txt").read_text() == "verified"
    context = await ContextService(runs.database).get(session_id=session_id)
    assert len(context.instruction_sources) == 2
    contents = []
    for source in context.instruction_sources:
        artifact, content = await artifacts.content(source.id)
        assert artifact.digest == source.digest
        contents.append(content.decode())
    assert any("violet property" in content for content in contents)


async def test_text_only_model_receives_global_instructions_without_tool_registration(execution):
    runs, driver, session, requests, config_path, config = execution
    config["providers"]["test"]["definition"]["model_profiles"][0]["tool_calling"] = False
    config_path.write_text(json.dumps(config))
    (driver.settings.data_dir / "AGENTS.md").write_text(
        "Global rule: preserve the copper invariant."
    )
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert len(requests) == 1 and not requests[0].get("tools")
    assert "copper invariant" in system_text(requests[0])
    assert "zeek_instruction_source" not in system_text(requests[0])
    context = await ContextService(runs.database).get(session_id=session)
    assert len(context.instruction_sources) == 1
