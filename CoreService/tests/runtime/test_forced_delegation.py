"""Explicit user mentions route before the main model through native Send fan-out."""

import asyncio
import json

import pytest
from pydantic import ValidationError

from tests.api.test_artifacts import PNG
from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from zeekagent.application.agents import AgentService
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.contexts import ContextService
from zeekagent.application.history import HistoryService
from zeekagent.application.run_collections import RunCollectionService
from zeekagent.application.run_continuations import RunContinuationService
from zeekagent.application.run_inputs import RunInputService
from zeekagent.configuration.agent_mentions import visible_mentions
from zeekagent.domain.agents import AgentCreate
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import RunInputCreate, TurnCreate


@pytest.mark.parametrize(
    "source,tool_calling", [("metadata", True), ("text", True), ("metadata", False)]
)
async def test_forced_specialists_run_before_the_main_model_and_reports_are_durable(
    execution, source, tool_calling
):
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

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [
                    {
                        "type": "text",
                        "text": "@architect @code-reviewer Assess this task."
                        if source == "text"
                        else "Assess this task.",
                    }
                ],
                "mentioned_agents": ["architect", "code-reviewer"] if source == "metadata" else [],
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
    assert len(summaries[0]["source_ids"]) == 2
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
        ("Ask @architect and @code-reviewer.", ["architect", "code-reviewer"]),
        ("\u8bf7@architect \u5206\u6790", ["architect"]),
        ("Email person@architect and https://example.com/@architect", []),
        ('`@architect` and "@architect" and \\@architect', []),
        ("```text\n@architect\n```\n> @architect\n    @architect", []),
        ("@architect@example.org", []),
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


async def test_forced_question_resumes_same_specialist_and_publishes_one_report(execution):
    runs, driver, session, requests, *_ = execution
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "architect",
                    "type": "sub",
                    "extends": "builtin",
                    "tools": ["ask_user"],
                },
            }
        ),
        "question-specialist",
    )

    async def respond(payload):
        if "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        ) and not any(message["role"] == "tool" for message in payload["messages"]):
            return tool_stream([("ask_user", {"prompt": "Which storage?"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "@architect Choose storage"}]}
        ),
        "question",
    )
    run_id = accepted.body["run_id"]
    await driver.execute(await runs.claim("first"))
    current = await runs.get(run_id)
    assert current.status == "waiting_input", requests
    questions = await RunCollectionService(runs.database).page(
        run_id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    await RunInputService(runs.database).submit(
        run_id,
        RunInputCreate(
            kind="answer",
            question_id=questions.items[0]["id"],
            expected_generation=current.generation,
            input={"content_blocks": [{"type": "text", "text": "SQLite"}]},
        ),
        current.version,
        "answer",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(run_id)
    await driver.execute(await runs.claim("second"))
    assert (await runs.get(run_id)).status == "succeeded", requests
    children = [
        item for item in await invocation_records(runs, run_id) if item["kind"] == "subagent"
    ]
    assert len(children) == 1 and children[0]["status"] == "succeeded"
    assert len(requests) == 3


async def test_steering_mention_is_dispatched_at_the_next_generation(execution):
    runs, driver, session, requests, *_ = execution
    owner = {}

    async def respond(payload):
        if len(requests) == 1:
            current = await runs.get(owner["run_id"])
            await RunInputService(runs.database).submit(
                current.id,
                RunInputCreate(
                    kind="steer",
                    expected_generation=current.generation,
                    input={
                        "content_blocks": [
                            {"type": "text", "text": "@architect Analyze the updated task"}
                        ]
                    },
                ),
                current.version,
                "guide",
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Original task"}]}),
        "turn",
    )
    owner["run_id"] = accepted.body["run_id"]
    await driver.execute(await runs.claim("guide"))
    final = await runs.get(owner["run_id"])
    assert final.status == "succeeded" and final.generation == 2, requests
    children = [
        item for item in await invocation_records(runs, final.id) if item["kind"] == "subagent"
    ]
    assert len(children) == 1 and children[0]["generation"] == 2
    assert "Analyze the updated task" in json.dumps(requests[1]["messages"])


async def test_forced_specialist_receives_explicit_image_without_local_file_path(execution):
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

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [{"type": "image", "artifact_id": image["id"], "detail": "high"}],
                "mentioned_agents": ["architect"],
            }
        ),
        "image-task",
    )
    await driver.execute(await runs.claim("image"))
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded", requests
    supplied = requests[0]["messages"][1]["content"][1]
    assert supplied["image_url"]["detail"] == "high"
    assert supplied["image_url"]["url"].startswith("data:image/png;base64,")
    assert len(requests) == 2


@pytest.mark.parametrize("reference", ["unreferenced", "future_turn"])
async def test_model_delegate_cannot_read_an_unreferenced_image(execution, reference):
    runs, driver, session, requests, *_ = execution
    image = (
        await ArtifactService(runs.database, driver.settings).upload(
            PNG, "image/png", ArtifactUploadMetadata(filename="unreferenced.png"), "image"
        )
    ).body

    async def respond(payload):
        if len(requests) == 1:
            return tool_stream(
                [
                    (
                        "delegate_task",
                        {
                            "agent": "architect",
                            "task": "Analyze image",
                            "images": [{"type": "image", "artifact_id": image["id"]}],
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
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
    assert len(requests) == 2
    assert not any("data:image" in json.dumps(request) for request in requests)
    tool = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert "not referenced" in tool["content"]


@pytest.mark.parametrize("unsupported", ["vision", "format"])
async def test_required_images_are_not_silently_omitted_for_a_specialist(execution, unsupported):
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
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "architect",
                    "type": "sub",
                    "extends": "builtin",
                    "model_ref": "test/restricted-image-model",
                },
            }
        ),
        "restricted",
    )
    image = (
        await ArtifactService(runs.database, driver.settings).upload(
            PNG, "image/png", ArtifactUploadMetadata(session_id=session), "image"
        )
    ).body
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [{"type": "image", "artifact_id": image["id"]}],
                "mentioned_agents": ["architect"],
            }
        ),
        "required-image",
    )
    await driver.execute(await runs.claim("unsupported"))
    assert (await runs.get(accepted.body["run_id"])).status == "failed"
    assert requests == []


async def test_bare_reference_is_rejected_when_both_builtin_and_override_are_allowed(execution):
    runs, driver, session, _, *_ = execution
    service = AgentService(runs.database, driver.settings)
    for name, kind, fields in [
        ("architect", "sub", {}),
        ("build", "main", {"sub_agents": ["builtin:architect", "user:architect"]}),
    ]:
        await service.create(
            AgentCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "definition": {"name": name, "type": kind, "extends": "builtin", **fields},
                }
            ),
            name,
        )
    with pytest.raises(ServiceError) as error:
        await runs.create_turn(
            session,
            TurnCreate(input={"content_blocks": [{"type": "text", "text": "@architect Analyze"}]}),
            "ambiguous",
        )
    assert error.value.status_code == 409
    assert set(error.value.details["candidates"]) == {"builtin:architect", "user:architect"}


def test_question_answer_cannot_silently_request_a_new_specialist():
    with pytest.raises(ValidationError, match="steering input"):
        RunInputCreate.model_validate(
            {
                "kind": "answer",
                "question_id": "question",
                "expected_generation": 1,
                "input": {
                    "content_blocks": [{"type": "text", "text": "yes"}],
                    "mentioned_agents": ["architect"],
                },
            }
        )


async def test_plan_rejects_a_writable_specialist_before_accepting_the_turn(execution):
    runs, driver, session, requests, *_ = execution
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "plan",
                    "type": "main",
                    "extends": "builtin",
                    "sub_agents": ["devops"],
                },
            }
        ),
        "plan-override",
    )
    with pytest.raises(ServiceError) as error:
        await runs.create_turn(
            session,
            TurnCreate(
                mode="plan",
                input={"content_blocks": [{"type": "text", "text": "@devops Plan the release"}]},
            ),
            "invalid-plan-delegate",
        )
    assert error.value.status_code == 403
    assert not requests


async def test_legacy_delegation_schema_does_not_gain_image_arguments(execution):
    runs, driver, session, requests, *_ = execution
    original = runs.prepare_configuration

    async def prepare(session, request):
        prepared = await original(session, request)
        return prepared.model_copy(update={"file_tool_version": 11, "forced_agent_ids": []})

    runs.prepare_configuration = prepare
    accepted = await runs.create_turn(
        session, TurnCreate(input={"content_blocks": [{"type": "text", "text": "Hello"}]}), "legacy"
    )
    await driver.execute(await runs.claim("legacy"))
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    tool = next(
        item["function"]
        for item in requests[0]["tools"]
        if item["function"]["name"] == "delegate_task"
    )
    assert "images" not in tool["parameters"]["properties"]


async def test_specialist_image_expansion_obeys_the_projection_byte_limit(execution):
    from zeekagent.domain.resources import InputImageBlock
    from zeekagent.runtime.delegation_images import image_blocks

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
