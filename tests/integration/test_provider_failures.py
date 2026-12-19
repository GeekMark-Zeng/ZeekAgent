"""Provider failures identify local credentials and safe remote categories."""

import httpx2
import openai
import pytest
from langchain_core.exceptions import (
    ModelAuthenticationError,
    ModelConnectionError,
    ModelInvalidRequestError,
    ModelNotFoundError,
    ModelPermissionDeniedError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from langchain_core.messages import HumanMessage

from tests.integration.test_models import binding
from tests.integration.test_models import credentials as credentials
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.failure_diagnostics import (
    execution_failure_diagnostic,
)
from zeekagent.adapters.models.internal.integrations.models import (
    ModelFactory,
    transient_model_error,
)
from zeekagent.domain.errors import ErrorCode, ServiceError


async def test_missing_saved_credential_is_actionable_without_sending_a_request(credentials):
    sent = []

    async def respond(request):
        sent.append(request)
        return httpx2.Response(500)

    async def authorize(_):
        pass

    with pytest.raises(Exception) as caught:
        async with ModelFactory(
            credentials, authorize, transport=httpx2.MockTransport(respond)
        ).open(binding("openai_responses", "credential_missing")) as model:
            await model.ainvoke([HumanMessage(content="Check credentials")])
    diagnostic = execution_failure_diagnostic(caught.value)
    assert diagnostic.code == "credential_unavailable"
    assert "provider settings" in diagnostic.message
    assert diagnostic.details == {
        "reason": "credential_missing",
        "configuration_required": "credential_ref",
    }
    assert sent == []
    assert not transient_model_error(caught.value)


@pytest.mark.parametrize(
    "kind,expected",
    [
        (ModelAuthenticationError, "model_authentication_failed"),
        (ModelConnectionError, "model_connection_failed"),
        (ModelTimeoutError, "model_timeout"),
        (ModelNotFoundError, "model_not_found"),
        (ModelPermissionDeniedError, "model_permission_denied"),
        (ModelRateLimitError, "model_rate_limited"),
        (ModelInvalidRequestError, "model_request_invalid"),
    ],
)
def test_model_failure_category_does_not_echo_provider_payload(kind, expected):
    diagnostic = execution_failure_diagnostic(kind("private-secret-provider-payload"))
    assert diagnostic.code == expected
    assert "private" not in diagnostic.model_dump_json()


def test_sdk_server_failure_retains_only_public_status_metadata():
    error = openai.InternalServerError(
        "private-response",
        response=httpx2.Response(503, request=httpx2.Request("GET", "https://example.test")),
        body={"error": {"message": "private-key-value"}},
    )
    diagnostic = execution_failure_diagnostic(error)
    assert diagnostic.code == "model_service_unavailable"
    assert diagnostic.details == {"http_status": 503}
    assert "private" not in diagnostic.model_dump_json()


def test_wrapped_service_failure_retains_public_recovery_information():
    error = ModelConnectionError("private-sdk-payload")
    error.__cause__ = ServiceError(
        ErrorCode.ENV_MISSING, "The configured environment variable is missing.", 503
    )
    diagnostic = execution_failure_diagnostic(error)
    assert diagnostic.code == "env_missing"
    assert "environment variable" in diagnostic.message
    assert "private" not in diagnostic.model_dump_json()


def test_missing_continuation_metadata_identifies_protocol_history_without_echoing_provider_text():
    error = openai.BadRequestError(
        "private-response",
        response=httpx2.Response(400, request=httpx2.Request("POST", "https://example.test")),
        body={
            "error": {
                "message": "The reasoning_content in thinking mode must be passed back "
                "to the API. private-request-content"
            }
        },
    )
    diagnostic = execution_failure_diagnostic(error)
    assert diagnostic.details == {
        "http_status": 400,
        "parameter": "reasoning_content",
        "reason": "missing_native_history",
    }
    assert "history" in diagnostic.message
    assert "private" not in diagnostic.model_dump_json()
