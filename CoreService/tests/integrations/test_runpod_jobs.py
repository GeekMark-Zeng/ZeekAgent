"""A worker cannot redirect RunPod job access outside its current attempt."""

import base64

import httpx2
import pytest
from pydantic import ValidationError

from tests.integrations.test_common_sdk_models import selected_sdk
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.runpod_jobs import RunPodAttempt


class RecordingChannel:
    def __init__(self):
        self.frames = []

    async def write(self, frame):
        self.frames.append(frame)


def test_runpod_configuration_rejects_endpoint_path_traversal():
    value = selected_sdk("chatrunpod", "sdk_" + "a" * 64).provider.model_dump(mode="json")
    value["model_profiles"][0]["name"] = "../another-endpoint"
    with pytest.raises(ValidationError, match="literal endpoint IDs"):
        ProviderDefinition.model_validate(value)


@pytest.mark.parametrize(
    "method,suffix",
    [
        ("POST", "/run"),
        ("GET", "/status/foreign"),
        ("POST", "/purge-queue"),
        ("GET", "/status/job-1?redirect=1"),
    ],
)
async def test_runpod_relay_rejects_duplicate_submission_and_foreign_operations(method, suffix):
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(200, json={"id": "job-1", "status": "IN_QUEUE"})

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as http:
        attempt = RunPodAttempt(http, "https://runpod.test/v2", "endpoint")
        channel = RecordingChannel()
        await attempt.relay(
            channel,
            {
                "method": "POST",
                "url": attempt.root + "/run",
                "body": base64.b64encode(b'{"input":{}}').decode(),
            },
        )
        with pytest.raises(ServiceError) as failure:
            await attempt.relay(
                channel, {"method": method, "url": attempt.root + suffix, "body": ""}
            )
        assert failure.value.code == ErrorCode.PERMISSION_DENIED and len(sent) == 1


@pytest.mark.parametrize("job_id", [None, "../foreign", "id?secret=1"])
async def test_runpod_invalid_job_id_cannot_enable_followup_requests(job_id):
    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(200, json={"id": job_id, "status": "IN_QUEUE"})
        )
    ) as http:
        attempt = RunPodAttempt(http, "https://runpod.test/v2", "endpoint")
        with pytest.raises(ServiceError) as failure:
            await attempt.relay(
                RecordingChannel(), {"method": "POST", "url": attempt.root + "/run", "body": ""}
            )
        assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
        assert attempt.job_id is None


async def test_runpod_unconfirmed_cancel_emits_diagnostic_without_claiming_completion(caplog):
    replies = iter(
        [{"id": "job-1", "status": "IN_QUEUE"}, {"id": "job-1", "status": "IN_PROGRESS"}]
    )
    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=next(replies)))
    ) as http:
        attempt = RunPodAttempt(http, "https://runpod.test/v2", "endpoint")
        await attempt.relay(
            RecordingChannel(), {"method": "POST", "url": attempt.root + "/run", "body": ""}
        )
        await attempt.close()
        assert not attempt.finished
    assert "remote cancellation was not confirmed" in caplog.text
