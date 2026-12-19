"""Explicit user mentions route before the main model through native Send fan-out."""

import asyncio
import json

import pytest
from pydantic import ValidationError

from tests.api.test_artifacts import PNG
from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.agents import AgentCreate
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import RunInputCreate, TurnCreate
from zeekagent.security.agent_mentions import visible_mentions


def template_transport(execution, respond):
    from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering
    from tests.runtime.test_verification_pipeline import schema_name

    async def handle(payload):
        if schema_name(payload) == "IntentDecision":
            return json_stream(with_steering(payload, decision("question")))
        return await respond(payload)

    transport(execution, handle)


def agent_requests(requests):
    from tests.runtime.test_verification_pipeline import schema_name

    return [request for request in requests if schema_name(request) != "IntentDecision"]


async def task_templates(execution):
    runs, driver, *_ = execution
    service = AgentService(runs.database, driver.settings)
    for name in ("domain-analysis", "interface-check"):
        await service.create(
            AgentCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "definition": {
                        "name": name,
                        "type": "sub",
                        "description": "Custom bounded analysis",
                        "system_prompt": "Inspect only the assigned evidence.",
                        "tools": ["read_file"],
                    },
                }
            ),
            "template:" + name,
        )
    await service.create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "zeekagent",
                    "type": "main",
                    "extends": "builtin",
                    "delegation": {
                        "enabled": True,
                        "template_refs": ["user:domain-analysis", "user:interface-check"],
                    },
                },
            }
        ),
        "template-parent",
    )


@pytest.mark.parametrize(
    "source,tool_calling", [("metadata", True), ("text", True), ("metadata", False)]
)
async def test_forced_specialists_run_before_the_main_model_and_reports_are_durable(
    execution, source, tool_calling
):
    await task_templates(execution)
    runs, driver, session, requests, path, document = execution
    document["providers"]["test"]["definition"]["model_profiles"][0]["tool_calling"] = tool_calling
    path.write_text(json.dumps(document))
    pair = asyncio.Barrier(2)
    seen = []

    async def respond(payload):
        child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        seen.append("child" if child else "main")
        if child:
            await asyncio.wait_for(pair.wait(), 5)
        return chat_stream()

    template_transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [
                    {
                        "type": "text",
                        "text": "@domain-analysis @interface-check Assess this task."
                        if source == "text"
                        else "Assess this task.",
                    }
                ],
                "mentioned_agents": ["domain-analysis", "interface-check"]
                if source == "metadata"
                else [],
            }
        ),
        "forced",
    )
    run_id = accepted.body["run_id"]
    await driver.execute(await runs.claim("forced"))
    assert (await runs.get(run_id)).status == "succeeded", requests
    assert seen == ["child", "child", "main"]
    records = await invocation_records(runs, run_id)
    assert len(records) == 3 and all(item["status"] == "succeeded" for item in records)
    history = await HistoryService(runs.database).list_messages(
        session, role=None, invocation_id=None, limit=50, cursor=None, snapshot_cursor=None
    )
    summaries = [
        item
        for item in history.items
        if any(
            isinstance(block.get("data"), dict)
            and block["data"].get("kind") == "delegation_summary"
            for block in item["content_blocks"]
        )
    ]
    assert len(summaries) == 1
    child_ids = {item["id"] for item in records if item["kind"] == "subagent"}
    child_sources = {
        item["id"]
        for item in history.items
        if item["invocation_id"] in child_ids
        and item["role"] == "assistant"
        and item["status"] == "completed"
    }
    assert len(child_sources) == 4
    assert set(summaries[0]["source_ids"]) == child_sources
    context = await ContextService(runs.database).get(session_id=session)
    assert summaries[0]["id"] in context.message_ids
    assert "Delegated specialist reports" in json.dumps(requests[-1]["messages"])
    assert any(
        phase.phase == "intent" and phase.status == "completed"
        for phase in (await runs.get(run_id)).phases
    )
    if not tool_calling:
        assert all(not request.get("tools") for request in requests)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Ask @domain-analysis and @interface-check.", ["domain-analysis", "interface-check"]),
        ("\u8bf7@domain-analysis \u5206\u6790", ["domain-analysis"]),
        ("Email person@domain-analysis and https://example.com/@domain-analysis", []),
        ('`@domain-analysis` and "@domain-analysis" and \\@domain-analysis', []),
        ("```text\n@domain-analysis\n```\n> @domain-analysis\n    @domain-analysis", []),
        ("@domain-analysis@example.org", []),
    ],
)
def test_only_unquoted_explicit_mention_tokens_are_recognized(text, expected):
    assert visible_mentions(text) == expected


async def test_unknown_explicit_mention_is_rejected_before_creating_a_run(execution):
    runs, _, session, requests, *_ = execution
    with pytest.raises(ServiceError) as error:
        await runs.create_turn(
            session,
            TurnCreate(
                input={
                    "content_blocks": [{"type": "text", "text": "Assess"}],
                    "mentioned_agents": ["missing-agent"],
                }
            ),
            "invalid-mention",
        )
    assert error.value.status_code == 403
    assert requests == []


@pytest.mark.parametrize("steer", [False, True])
async def test_sim_rejects_template_dispatch_in_the_original_or_steering_input(execution, steer):
    await task_templates(execution)
    runs, _, session, requests, *_ = execution
    selection = {"content_blocks": [{"type": "text", "text": "@domain-analysis Check the facts"}]}
    if steer:
        admitted = await runs.create_turn(
            session,
            TurnCreate(
                input={"content_blocks": [{"type": "text", "text": "Check the facts."}]},
                harness_mode="sim",
            ),
            "original",
        )
        run = await runs.claim("sim")
        assert run.id == admitted.body["run_id"]
    with pytest.raises(ServiceError, match="Standard") as error:
        if steer:
            await RunInputService(runs.database).submit(
                run.id,
                RunInputCreate(kind="steer", expected_generation=run.generation, input=selection),
                run.version,
                "guide",
            )
        else:
            await runs.create_turn(
                session, TurnCreate(input=selection, harness_mode="sim"), "first"
            )
    assert error.value.details["reason"] == "sim_single_agent"
    assert not requests


async def test_steering_mention_keeps_the_existing_execution_identity(execution):
    await task_templates(execution)
    runs, driver, session, requests, *_ = execution
    owner = {}

    async def respond(payload):
        if len(agent_requests(requests)) == 1:
            current = await runs.get(owner["run_id"])
            await RunInputService(runs.database).submit(
                current.id,
                RunInputCreate(
                    kind="steer",
                    expected_generation=current.generation,
                    input={
                        "content_blocks": [
                            {"type": "text", "text": "@domain-analysis Analyze the updated task"}
                        ]
                    },
                ),
                current.version,
                "guide",
            )
        return chat_stream()

    template_transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Original task"}]}),
        "turn",
    )
    owner["run_id"] = accepted.body["run_id"]
    await driver.execute(await runs.claim("guide"))
    final = await runs.get(owner["run_id"])
    assert final.status == "succeeded" and final.generation == 1, requests
    children = [
        item for item in await invocation_records(runs, final.id) if item["kind"] == "subagent"
    ]
    assert len(children) == 1 and children[0]["generation"] == final.generation
    assert "Analyze the updated task" in json.dumps(agent_requests(requests)[1]["messages"])


async def test_forced_specialist_receives_explicit_image_without_local_file_path(execution):
    await task_templates(execution)
    runs, driver, session, requests, *_ = execution
    image = (
        await ArtifactService(runs.database, driver.settings).upload(
            PNG,
            "image/png",
            ArtifactUploadMetadata(session_id=session, filename="input.png"),
            "image",
        )
    ).body

    async def respond(payload):
        return chat_stream()

    template_transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [{"type": "image", "artifact_id": image["id"], "detail": "high"}],
                "mentioned_agents": ["domain-analysis"],
            }
        ),
        "image-task",
    )
    await driver.execute(await runs.claim("image"))
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded", requests
    supplied = agent_requests(requests)[0]["messages"][1]["content"][1]
    assert supplied["image_url"]["detail"] == "high"
    assert supplied["image_url"]["url"].startswith("data:image/png;base64,")
    assert len(agent_requests(requests)) == 2


@pytest.mark.parametrize("reference", ["unreferenced", "future_turn"])
async def test_model_delegate_cannot_read_an_unreferenced_image(execution, reference):
    runs, driver, session, requests, *_ = execution
    image = (
        await ArtifactService(runs.database, driver.settings).upload(
            PNG, "image/png", ArtifactUploadMetadata(filename="unreferenced.png"), "image"
        )
    ).body

    async def respond(payload):
        if len(agent_requests(requests)) == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Analyze image",
                            "images": [{"type": "image", "artifact_id": image["id"]}],
                            "title": "domain-analysis",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        from tests.runtime.task_responses import settle_tasks

        return await settle_tasks(execution, payload)

    template_transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Analyze the task"}]}),
        "no-image-scope",
    )
    if reference == "future_turn":
        await runs.create_turn(
            session,
            TurnCreate(input={"content_blocks": [{"type": "image", "artifact_id": image["id"]}]}),
            "future-image",
        )
    await driver.execute(await runs.claim("read-boundary"))
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    assert len(agent_requests(requests)) >= 2
    assert not any("data:image" in json.dumps(request) for request in requests)
    assert "not referenced" in json.dumps(requests[-1]["messages"])


@pytest.mark.parametrize("unsupported", ["vision", "format"])
async def test_required_images_are_not_silently_omitted_for_a_specialist(execution, unsupported):
    await task_templates(execution)
    runs, driver, session, requests, path, document = execution
    profiles = document["providers"]["test"]["definition"]["model_profiles"]
    profile = {**profiles[0], "name": "restricted-image-model"}
    profile.update(
        {"vision": False, "image_media_types": []}
        if unsupported == "vision"
        else {"image_media_types": ["image/jpeg"]}
    )
    profiles.append(profile)
    path.write_text(json.dumps(document))
    service = AgentService(runs.database, driver.settings)
    candidates = await service.catalog.available(None)
    selected = next(
        item for item in candidates if item.source.qualified_name == "user:domain-analysis"
    )
    from zeekagent.domain.agents import AgentPatch

    await service.change(
        selected.id,
        AgentPatch(
            definition={
                **selected.definition.model_dump(mode="json"),
                "model_ref": "test/restricted-image-model",
            }
        ),
        selected.version,
    )
    image = (
        await ArtifactService(runs.database, driver.settings).upload(
            PNG, "image/png", ArtifactUploadMetadata(session_id=session), "image"
        )
    ).body

    async def respond(payload):
        return chat_stream()

    template_transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [{"type": "image", "artifact_id": image["id"]}],
                "mentioned_agents": ["domain-analysis"],
            }
        ),
        "required-image",
    )
    await driver.execute(await runs.claim("unsupported"))
    assert (await runs.get(accepted.body["run_id"])).status == "waiting_input"
    assert all(request["model"] != "restricted-image-model" for request in agent_requests(requests))
    from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
        AgentTaskRepository,
    )

    run = await runs.get(accepted.body["run_id"])
    task = (await AgentTaskRepository(runs.database, run.development_id).list())[0]
    assert task.status == "failed"
    assert task.result["error"]["code"] == (
        "dependency_unavailable" if unsupported == "vision" else "unsupported_media_type"
    )


def test_question_answer_cannot_silently_request_a_new_specialist():
    with pytest.raises(ValidationError, match="steering input"):
        RunInputCreate.model_validate(
            {
                "kind": "answer",
                "question_id": "question",
                "expected_generation": 1,
                "input": {
                    "content_blocks": [{"type": "text", "text": "yes"}],
                    "mentioned_agents": ["domain-analysis"],
                },
            }
        )


async def test_specialist_image_expansion_obeys_the_projection_byte_limit(execution):
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_images import image_blocks
    from zeekagent.domain.resources import InputImageBlock

    runs, driver, session, requests, *_ = execution
    artifacts = ArtifactService(runs.database, driver.settings)
    image = (
        await artifacts.upload(
            PNG, "image/png", ArtifactUploadMetadata(session_id=session), "image"
        )
    ).body
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "image", "artifact_id": image["id"]}]}),
        "bounded-image",
    )
    run = await runs.get(accepted.body["run_id"])
    with pytest.raises(ServiceError) as error:
        await image_blocks(
            artifacts,
            run,
            [InputImageBlock(type="image", artifact_id=image["id"])],
            await runs.configuration(run.id),
            max_bytes=64,
        )
    assert error.value.status_code == 413
    assert requests == []


@pytest.mark.parametrize(
    "name", ["architect", "developer", "tester", "code-reviewer", "researcher", "devops"]
)
async def test_retired_builtin_mentions_never_start_a_run(execution, name):
    runs, _, session, requests, *_ = execution
    with pytest.raises(ServiceError, match="retired"):
        await runs.create_turn(
            session,
            TurnCreate(
                input={
                    "content_blocks": [{"type": "text", "text": "Inspect"}],
                    "mentioned_agents": ["builtin:" + name],
                }
            ),
            "retired:" + name,
        )
    assert requests == []
