"""Joint provenance acceptance across memory, skills, scoped rules, and delegation."""

import json
from pathlib import Path

from tests.api.contracts import assert_design_schema
from tests.integration.test_models import chat_stream
from tests.runtime.task_responses import settle_tasks
from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import messages, tool_stream, workspace_session
from tests.runtime.test_skills import create_skill
from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.domain.memories import MemoryCreate
from zeekagent.domain.serialization import content_digest


async def test_main_and_child_contexts_report_only_their_actual_inputs(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    driver.settings.working_copies.include = ["file.txt", "child.txt", "AGENTS.md"]
    session = await workspace_session(execution, tmp_path / "project")
    copy, _, _ = await services(execution, session)
    root = Path(copy.root_path)
    (root / "AGENTS.md").write_text("Root scope contract: preserve the violet rule.")
    (root / "child.txt").write_text("CHILD_TOOL_PRIVATE_DETAIL")
    driver.memories = MemoryService(runs.database, driver.connections.store)
    await driver.memories.initialize()
    memory = await driver.memories.create(
        MemoryCreate(
            scope="user",
            content="Hello tasks must preserve the copper constraint.",
            category="constraint",
        ),
        "context-memory",
    )
    _, skill = await create_skill(driver)
    root_calls, child_calls = [], []

    async def respond(payload):
        system = json.dumps([item for item in payload["messages"] if item["role"] == "system"])
        if "Do not assume access to the parent conversation" in system:
            child_calls.append(payload)
            if len(child_calls) == 1:
                return tool_stream([("read_file", {"path": "child.txt"})])
            return chat_stream().replace('"content": "Hello"', '"content": "CHILD_PUBLIC_SUMMARY"')
        root_calls.append(payload)
        if len(root_calls) == 1:
            return tool_stream([("use_skill", {"name": "example"})])
        if len(root_calls) == 2:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Hello: read child.txt and return a short summary.",
                            "title": "code-reviewer",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            ).replace("call_0", "delegate_0")
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("provenance"))
    final = await runs.get(accepted.id)
    assert final.status == "succeeded", requests
    assert len(root_calls) >= 3 and len(child_calls) == 2
    assert "CHILD_TOOL_PRIVATE_DETAIL" in json.dumps(child_calls[-1]["messages"])
    assert "CHILD_TOOL_PRIVATE_DETAIL" not in json.dumps(root_calls[-1]["messages"])
    assert "CHILD_PUBLIC_SUMMARY" in json.dumps(root_calls[-1]["messages"])
    assert "amber invariant" not in json.dumps(root_calls[0]["messages"])
    assert "amber invariant" in json.dumps(root_calls[-1]["messages"])
    assert memory.body["content"] in json.dumps(root_calls[-1]["messages"])
    assert memory.body["content"] in json.dumps(child_calls[-1]["messages"])

    invocations = await invocation_records(runs, final.id)
    main = next(item for item in invocations if item["kind"] == "main_agent")
    child = next(item for item in invocations if item["kind"] == "subagent")
    assert child["parent_id"] == main["id"] and child["summary"] == "CHILD_PUBLIC_SUMMARY"
    service = ContextService(runs.database)
    observed = await service.get(session_id=session)
    child_context = await service.get(invocation_id=child["id"])
    assert observed == await service.get(invocation_id=main["id"])
    assert observed.skill_names == ["example"]
    assert [(source.id, source.version, source.digest) for source in observed.skill_sources] == [
        (skill["id"], skill["version"], skill["source"]["digest"])
    ]
    assert child_context.skill_sources == []
    assert len(observed.agent_sources) == 1
    assert child_context.agent_sources == []
    from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
        AgentTaskRepository,
    )

    task = (await AgentTaskRepository(runs.database, final.development_id).list())[0]
    assert task.invocation_id == child["id"]
    assert task.execution_binding["parent"]["id"] == observed.agent_sources[0].id
    artifacts = ArtifactService(runs.database, driver.settings)
    for context in (observed, child_context):
        assert_design_schema("Context", context.model_dump(mode="json"))
        assert [
            (source.id, source.version, source.digest) for source in context.memory_sources
        ] == [(memory.body["id"], memory.body["version"], content_digest(memory.body["content"]))]
        assert len(context.instruction_sources) == 1
        source = context.instruction_sources[0]
        artifact, content = await artifacts.content(source.id)
        assert (artifact.version, artifact.digest) == (source.version, source.digest)
        assert content == b"Root scope contract: preserve the violet rule."
        estimate = next(
            item for item in context.diagnostics if item.code == "context_token_estimate"
        )
        assert context.estimated_input_tokens == sum(
            estimate.details[key]
            for key in ("message_tokens", "tool_tokens", "response_format_tokens")
        )
        assert context.usage.source == "provider" and context.usage.input_tokens == 4
        assert context.estimated_input_tokens > context.usage.input_tokens
    history = {item["id"]: item for item in await messages(runs, session)}
    assert observed.message_sources
    for source in observed.message_sources:
        record = history[source.id]
        assert record["invocation_id"] != child["id"]
        assert (record["version"], record["content_digest"]) == (source.version, source.digest)
    assert any(item["invocation_id"] == child["id"] for item in history.values())
