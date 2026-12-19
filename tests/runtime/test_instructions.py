"""Verify that applicable instructions precede effects and have immutable observed sources."""

import json
from pathlib import Path

import httpx2

from tests.integration.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_skills import system_text
from zeekagent.adapters.engines.langgraph.execution.internal.application.workspace_files import (
    WorkspaceFileService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.jobs import JobService


async def test_nested_instructions_defer_a_write_until_visible_and_keep_unrelated_rules_out(
    execution, tmp_path
):
    runs, driver, _, requests, config_path, config = execution
    config["settings"]["pipeline"] = {"intent": "off"}
    config_path.write_text(json.dumps(config))
    session_id = await workspace_session(execution, tmp_path / "project")
    session = await ResourceService(runs.database).get_session(session_id)
    artifacts = ArtifactService(runs.database, driver.settings)
    copies = WorkspaceFileService(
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


async def test_directory_delete_loads_descendant_rules_before_any_effect(execution, tmp_path):
    from sqlalchemy import select

    from tests.runtime.test_file_mutations import services
    from zeekagent.adapters.storage.internal.persistence.context_tables import contexts
    from zeekagent.domain.contexts import Context

    runs, driver, _, requests, *_ = execution
    session_id = await workspace_session(execution, tmp_path / "project")
    copy, _, _ = await services(execution, session_id)
    root = Path(copy.root_path)
    (root / "remove/deep").mkdir(parents=True)
    (root / "remove/AGENTS.md").write_text("Deletion rule: preserve the amber decision.")
    (root / "remove/deep/AGENTS.md").write_text("Nested deletion rule: verify violet first.")
    (root / "remove/deep/file.txt").write_text("original data")
    (root / "unrelated").mkdir()
    (root / "unrelated/AGENTS.md").write_text("Do not inject UNRELATED_RULE.")

    def handle(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 2:
            assert (root / "remove/deep/file.txt").read_text() == "original data"
            assert "verify violet first" in system_text(payload)
            assert "preserve the amber decision" in system_text(payload)
        assert "UNRELATED_RULE" not in system_text(payload)
        response = (
            tool_stream([("delete_directory", {"path": "remove"})])
            if len(requests) <= 2
            else chat_stream()
        )
        if len(requests) == 2:
            response = response.replace("call_0", "reviewed_delete")
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=response.encode()
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        driver.credentials, authorize, transport=httpx2.MockTransport(handle)
    )
    run = await accept(runs, session_id)
    await driver.execute(await runs.claim("directory-rules"))
    assert (await runs.get(run.id)).status == "succeeded", requests
    assert len(requests) == 3
    assert not (root / "remove").exists()
    assert (root / "unrelated/AGENTS.md").exists()
    async with runs.database.engine.connect() as connection:
        observed = [
            Context.model_validate(value)
            for value in await connection.scalars(
                select(contexts.c.snapshot_json).where(contexts.c.session_id == session_id)
            )
        ]
    before_delete = next(context for context in observed if len(context.instruction_sources) == 2)
    artifacts = ArtifactService(runs.database, driver.settings)
    contents = []
    for source in before_delete.instruction_sources:
        artifact, data = await artifacts.content(source.id)
        assert (artifact.version, artifact.digest) == (source.version, source.digest)
        contents.append(data.decode())
    assert set(contents) == {
        "Deletion rule: preserve the amber decision.",
        "Nested deletion rule: verify violet first.",
    }
