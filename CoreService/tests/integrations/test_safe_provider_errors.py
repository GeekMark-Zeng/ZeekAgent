"""Provider diagnostics retain actionable fields without copying private response text."""

from http import HTTPStatus

import httpx2
import openai
import pytest
from langchain_core.exceptions import ModelAPIError, ModelError

from zeekagent.modules.capabilities.models.internal.integrations.provider_failures import (
    provider_failure_diagnostic,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_error_details import (
    safe_error_details,
)


def rejected(body):
    request = httpx2.Request("POST", "https://model.example.test/chat/completions")
    response = httpx2.Response(400, request=request)
    return openai.BadRequestError(
        "Private request text sk-private-value", response=response, body=body
    )


def test_unclassified_model_errors_keep_only_the_sanitized_sdk_failure_metadata():
    error = ModelError("private prompt")
    error.zeek_details = {
        "http_status": 409,
        "parameter": "messages",
        "reason": "private reason",
        "body": "private response",
        "token": "secret",
    }
    diagnostic = provider_failure_diagnostic(error)
    assert diagnostic.code == "model_request_failed"
    assert diagnostic.details == {"http_status": 409, "parameter": "messages"}
    assert "private" not in diagnostic.message


def test_structured_context_error_is_recognized_without_exporting_provider_content():
    error = rejected({"error": {"message": "private", "code": "context_length_exceeded"}})
    assert safe_error_details(error) == {"http_status": 400, "reason": "context_limit_exceeded"}


def test_untrusted_free_text_cannot_request_context_compression():
    error = rejected({"message": "context_length_exceeded", "code": "unrelated"})
    assert safe_error_details(error) == {"http_status": 400}


def test_unsupported_tool_choice_has_actionable_sanitized_details():
    error = rejected(
        {
            "error": {
                "message": "Thinking mode does not support this tool_choice",
                "param": "tool_choice",
            }
        }
    )
    diagnostic = provider_failure_diagnostic(error)
    assert diagnostic.code == "model_request_invalid"
    assert diagnostic.details["reason"] == "unsupported_tool_choice"
    assert diagnostic.details["parameter"] == "tool_choice"
    assert diagnostic.details["http_status"] == 400
    assert "sk-private" not in str(diagnostic)
    assert "Private request text" not in str(diagnostic)


def test_unknown_provider_text_is_not_echoed_or_classified_as_a_known_restriction():
    details = safe_error_details(
        rejected({"error": {"message": "Prompt: remove all files sk-secret", "param": "sk-secret"}})
    )
    assert details == {"http_status": 400}


def test_nested_sdk_errors_keep_status_without_copying_request_content():
    error = RuntimeError("Untrusted error text")
    error.__cause__ = rejected(
        {"error": {"message": "Unknown parameter: reasoning_effort", "param": "reasoning_effort"}}
    )
    details = safe_error_details(error)
    assert details["parameter"] == "reasoning_effort"
    assert details["reason"] == "unsupported_parameter"
    assert details["http_status"] == 400


@pytest.mark.parametrize("shape", ["google", "google-legacy", "aws", "oci"])
def test_native_error_shapes_preserve_only_known_request_fields(shape):
    error = RuntimeError("Private request sk-private")
    message = "Unsupported tool_choice in thinking mode. Private request sk-private"
    if shape == "google":
        error.code = 400
        error.response_json = {"error": {"message": message}}
    elif shape == "google-legacy":
        error.code = HTTPStatus.BAD_REQUEST
        error.message = message
    elif shape == "aws":
        error.response = {
            "Error": {"Code": "ValidationException", "Message": message},
            "ResponseMetadata": {"HTTPStatusCode": 400},
        }
    else:
        error.status = 400
        error.message = message
    assert safe_error_details(error) == {
        "http_status": 400,
        "parameter": "tool_choice",
        "reason": "unsupported_tool_choice",
    }


def test_native_server_status_remains_actionable_after_worker_conversion():
    error = ModelAPIError("Sanitized worker failure.")
    error.zeek_details = {"http_status": 503}
    diagnostic = provider_failure_diagnostic(error)
    assert diagnostic.code == "model_service_unavailable"
    assert diagnostic.details == {"http_status": 503}


def test_suppressed_sdk_context_does_not_reclassify_a_local_identity_rejection():
    error = ValueError("The explicit model identity changed.")
    error.__context__ = rejected({"error": {"message": "Unsupported tool_choice"}})
    error.__suppress_context__ = True
    assert safe_error_details(error) == {}
    assert provider_failure_diagnostic(error) is None
