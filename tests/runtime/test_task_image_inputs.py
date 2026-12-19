"""Task image projection respects explicit grants before consuming review admission."""

import base64
import json

import pytest

from tests.api.test_artifacts import PNG
from tests.runtime.test_delegation import invocation_records
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_forced_delegation import agent_requests, template_transport
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import TurnCreate


async def test_explicit_generated_image_reaches_the_task_as_original_pixels(execution):
    runs, driver, session, requests, *_ = execution
    image = await ArtifactService(runs.database, driver.settings).upload(
        PNG,
        "image/png",
        ArtifactUploadMetadata(purpose="evidence", session_id=session),
        "generated-image",
    )
    identifier = image.body["id"]

    async def respond(payload):
        if len(agent_requests(requests)) == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Inspect the supplied screenshot",
                            "purpose": "analysis",
                            "task": "Inspect the image for visible defects.",
                            "acceptance_criteria": [
                                "Report only observations from the original pixels."
                            ],
                            "input_artifact_ids": [identifier],
                            "images": [
                                {"type": "image", "artifact_id": identifier, "detail": "high"}
                            ],
                        },
                    )
                ]
            )
        from tests.runtime.task_responses import settle_tasks

        return await settle_tasks(execution, payload)

    template_transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Inspect the task."}]}),
        "generated-image-task",
    )
    await driver.execute(await runs.claim("image-task"))
    children = [
        item
        for item in await invocation_records(runs, accepted.body["run_id"])
        if item["kind"] == "subagent"
    ]
    assert len(children) == 1
    images = [
        block
        for request in agent_requests(requests)
        for message in request["messages"]
        if message["role"] == "user" and isinstance(message["content"], list)
        for block in message["content"]
        if block.get("type") == "image_url"
    ]
    assert images == [
        {
            "type": "image_url",
            "image_url": {
                "url": "data:image/png;base64," + base64.b64encode(PNG).decode(),
                "detail": "high",
            },
        }
    ]
    assert "not referenced" not in json.dumps(requests[-1]["messages"])


@pytest.mark.parametrize("case", ["ungranted", "foreign", "no_vision", "format", "bytes"])
async def test_rejected_image_input_does_not_create_a_verification_task(pipeline, case):
    parent = pipeline.parent
    service = ArtifactService(parent.journal.database, parent.settings)
    image = await service.upload(
        PNG,
        "image/png",
        ArtifactUploadMetadata(
            purpose="evidence",
            session_id=None if case == "foreign" else parent.run.session_id,
        ),
        "input-image",
    )
    identifier = image.body["id"]
    binding = parent.configuration.model_binding
    if case in {"no_vision", "format"}:
        profile = binding.profile.model_copy(
            update={"vision": False}
            if case == "no_vision"
            else {"image_media_types": ["image/jpeg"]}
        )
        parent.configuration = parent.configuration.model_copy(
            update={"model_binding": binding.model_copy(update={"profile": profile})}
        )
    if case == "bytes":
        parent.settings = parent.settings.model_copy(update={"max_request_bytes": 64})
    with pytest.raises(ServiceError) as caught:
        await pipeline.start(
            FileMutationCall("image-review", "image-review"),
            {
                "title": "Inspect evidence",
                "purpose": "verification",
                "task": "Inspect the original image.",
                "acceptance_criteria": ["The evidence is readable."],
                "input_artifact_ids": [] if case == "ungranted" else [identifier],
                "images": [{"type": "image", "artifact_id": identifier}],
            },
            baseline_snapshot_id=None,
            managed_by="verification",
        )
    assert (
        caught.value.status_code
        == {
            "ungranted": 403,
            "foreign": 403,
            "no_vision": 422,
            "format": 415,
            "bytes": 413,
        }[case]
    )
    assert await pipeline.repository.list() == []
