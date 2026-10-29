"""RunPod jobs preserve identity, results, cancellation, and native request boundaries."""

import asyncio
import json

import httpx2
import pytest
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory

pytestmark = pytest.mark.parametrize("common_sdk", ["chatrunpod"], indirect=True)


async def authorize(binding):
    pass


async def test_runpod_submits_once_polls_same_job_and_preserves_full_input(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    sent = []

    def respond(request):
        sent.append(request)
        if request.method == "POST":
            return httpx2.Response(200, json={"id": "job-1", "status": "IN_QUEUE"})
        return httpx2.Response(
            200,
            json={
                "id": "job-1",
                "status": "COMPLETED",
                "output": {
                    "text": "Real answer",
                    "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
                },
            },
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    content = [
        {"type": "text", "text": "Describe"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
    ]
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        answer = await model.ainvoke([HumanMessage(content=content)])
    assert [(r.method, r.url.path) for r in sent] == [
        ("POST", "/v1/test-model/run"),
        ("GET", "/v1/test-model/status/job-1"),
    ]
    body = json.loads(sent[0].content)
    assert body["input"]["messages"][-1]["content"] == content
    assert body["input"]["prompt"] == "User: Describe"
    assert body["input"]["max_tokens"] == 128 and body["input"]["reasoning_effort"] == "high"
    assert body["policy"]["executionTimeout"] > 0
    assert answer.text == "Real answer" and answer.usage_metadata["total_tokens"] == 6
    assert answer.response_metadata["runpod_job_id"] == "job-1"


@pytest.mark.parametrize(
    "output",
    [
        "Plain",
        {"output": "Plain"},
        {"generated_text": "Plain"},
        [{"choices": [{"tokens": ["Pl", "ain"]}]}],
    ],
)
async def test_runpod_supported_complete_results_have_no_fabricated_usage(
    common_sdk, credentials, output
):
    root, identifier, runtime = common_sdk
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, json={"id": "job-1", "status": "COMPLETED", "output": output}
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Plain" and answer.usage_metadata is None


@pytest.mark.parametrize("status", ["FAILED", "CANCELLED", "TIMED_OUT"])
async def test_runpod_failed_jobs_cannot_become_success(common_sdk, credentials, status):
    root, identifier, runtime = common_sdk
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(
            200,
            json={"id": "job-1", "status": status, "error": "private failure", "output": "partial"},
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert "private failure" not in str(failure.value) and len(sent) == 1


async def test_runpod_cancel_targets_only_the_submitted_job(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    polling = asyncio.Event()
    sent = []

    async def respond(request):
        sent.append(request)
        if request.url.path.endswith("/run"):
            return httpx2.Response(200, json={"id": "job-1", "status": "IN_QUEUE"})
        if "/cancel/" in request.url.path:
            return httpx2.Response(200, json={"id": "job-1", "status": "CANCELLED"})
        polling.set()
        await asyncio.Event().wait()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        task = asyncio.create_task(model.ainvoke("Hello"))
        await asyncio.wait_for(polling.wait(), 20)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert [r.url.path for r in sent] == [
        "/v1/test-model/run",
        "/v1/test-model/status/job-1",
        "/v1/test-model/cancel/job-1",
    ]


async def test_runpod_changed_job_identity_is_rejected_and_original_cancelled(
    common_sdk, credentials
):
    root, identifier, runtime = common_sdk
    sent = []

    def respond(request):
        sent.append(request)
        if request.url.path.endswith("/run"):
            raw = {"id": "job-1", "status": "IN_QUEUE"}
        elif "/cancel/" in request.url.path:
            raw = {"id": "job-1", "status": "CANCELLED"}
        else:
            raw = {"id": "another-job", "status": "COMPLETED", "output": "Wrong result"}
        return httpx2.Response(200, json=raw)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        with pytest.raises(ServiceError):
            await model.ainvoke("Hello")
    assert sent[-1].url.path == "/v1/test-model/cancel/job-1"
    assert not any("another-job" in r.url.path for r in sent)


async def test_runpod_custom_chat_worker_returns_tools_to_the_agent_loop(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    sent = []

    def double(value: int) -> int:
        """Double a value."""
        return value * 2

    def respond(request):
        sent.append(json.loads(request.content))
        message = {"role": "assistant", "content": "Twelve"}
        if len(sent) == 1:
            message.update(
                content=None,
                tool_calls=[
                    {
                        "id": "tool-1",
                        "type": "function",
                        "function": {"name": "double", "arguments": '{"value":6}'},
                    }
                ],
            )
        return httpx2.Response(
            200,
            json={
                "id": f"job-{len(sent)}",
                "status": "COMPLETED",
                "output": {"choices": [{"message": message}]},
            },
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        answer = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content="Double six")]}
        )
    assert answer["messages"][-1].text == "Twelve" and len(sent) == 2
    assert sent[0]["input"]["tools"][0]["function"]["name"] == "double"
    output = next(m for m in sent[1]["input"]["messages"] if m["role"] == "tool")
    assert output["content"] == "12" and output["tool_call_id"] == "tool-1"
