"""Expose safe provider failure categories while preserving local recovery errors."""

import sys

from langchain_core.exceptions import (
    ModelAPIError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelError,
    ModelInvalidRequestError,
    ModelNotFoundError,
    ModelPermissionDeniedError,
    ModelRateLimitError,
    ModelTimeoutError,
)

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.modules.capabilities.models.internal.integrations.sdk_error_details import (
    safe_error_details,
    visible_cause,
)


def _loaded_sdk_errors(name: str) -> tuple[type[BaseException], ...]:
    """SDK errors exist only after their SDK is loaded; diagnostics must not load providers."""
    classes = (getattr(sys.modules.get(module), name, None) for module in ("openai", "anthropic"))
    return tuple(cls for cls in classes if isinstance(cls, type) and issubclass(cls, BaseException))


def truncated_response_errors() -> tuple[type[BaseException], ...]:
    """Return native truncation errors without initializing an unused provider SDK."""
    return _loaded_sdk_errors("LengthFinishReasonError")


def provider_failure_diagnostic(error: BaseException) -> Diagnostic | None:
    """Never expose SDK exception text, HTTP bodies, headers, or request content."""
    chain: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and len(chain) < 16 and all(current is not item for item in chain):
        chain.append(current)
        if isinstance(current, ServiceError):
            return Diagnostic(
                code=current.code,
                message=current.message,
                severity="error",
                details=current.details,
            )
        current = visible_cause(current)
    details = safe_error_details(error)
    for item in chain:
        if not isinstance(item, (ModelError, *_loaded_sdk_errors("APIError"))):
            continue
        status = getattr(item, "status_code", None)
        if type(status) is not int:
            status = details.get("http_status")
        if isinstance(item, ModelAuthenticationError) or status == 401:
            code, message = (
                "model_authentication_failed",
                "The provider rejected the API key. Update authentication in provider settings.",
            )
        elif status == 402:
            code, message = (
                "model_payment_required",
                "The provider requires payment. Check the account balance or billing "
                "before continuing from the checkpoint.",
            )
        elif isinstance(item, ModelPermissionDeniedError) or status == 403:
            code, message = (
                "model_permission_denied",
                "The provider denied access. Check the account and model permissions.",
            )
        elif isinstance(item, ModelNotFoundError) or status == 404:
            code, message = (
                "model_not_found",
                "The provider could not find the model or API route. "
                "Check the model, protocol, and base URL.",
            )
        elif isinstance(item, ModelRateLimitError) or status == 429:
            code, message = (
                "model_rate_limited",
                "The provider reported a rate or quota limit. "
                "Check account limits before retrying.",
            )
        elif isinstance(item, ModelTimeoutError) and details.get("reason") == "sdk_worker_inactive":
            code, message = (
                "sdk_worker_timeout",
                "The SDK worker stopped responding. Progress is retained; check the "
                "connection before continuing.",
            )
        elif (
            isinstance(item, ModelConnectionError)
            and details.get("reason") == "sdk_worker_disconnected"
        ):
            code, message = (
                "sdk_worker_connection_failed",
                "The SDK worker disconnected before completing the response. Progress is retained.",
            )
        elif (
            isinstance(item, (ModelTimeoutError, *_loaded_sdk_errors("APITimeoutError")))
            or status == 408
        ):
            code, message = (
                "model_timeout",
                "The provider request timed out. Check connectivity and retry.",
            )
        elif isinstance(item, (ModelConnectionError, *_loaded_sdk_errors("APIConnectionError"))):
            code, message = (
                "model_connection_failed",
                "Could not connect to the provider. "
                "Check the base URL, network, and TLS configuration.",
            )
        elif isinstance(item, ModelInvalidRequestError) or status in {400, 422}:
            code, message = (
                "model_request_invalid",
                "The provider rejected the request parameters. "
                "Check the protocol and model capabilities or limits.",
            )
        elif isinstance(item, ModelAPIError) or isinstance(status, int) and 500 <= status <= 599:
            code, message = (
                "model_service_unavailable",
                "The provider reported a server error. Try again later.",
            )
        else:
            continue
        reason = details.get("reason")
        if code == "model_request_invalid":
            if reason == "missing_native_history":
                message = (
                    "The provider requires saved continuation metadata that is missing from "
                    "the request history. Progress is retained; "
                    "restore the history before retrying."
                )
            elif reason == "unsupported_tool_choice":
                message = (
                    "The provider does not support the requested forced tool choice in this "
                    "configuration. Use a compatible structured-output strategy while preserving "
                    "result validation and the selected reasoning settings."
                )
            elif reason == "invalid_json_schema":
                message = (
                    "The provider rejected the JSON schema. Check its supported schema dialect."
                )
            elif reason == "unsupported_parameter":
                message = (
                    "The provider does not support a requested parameter. "
                    "See failure details for the parameter name."
                )
        return Diagnostic(
            code=code,
            message=message,
            severity="error",
            details=details,
        )
    if any(isinstance(item, (ModelError, *_loaded_sdk_errors("APIError"))) for item in chain):
        return Diagnostic(
            code="model_request_failed",
            message="The model request failed.",
            severity="error",
            details=details,
        )
    return None
