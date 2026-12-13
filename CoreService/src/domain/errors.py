"""Stable public errors without framework internals or sensitive inputs."""

from enum import StrEnum

from pydantic import Field, JsonValue

from zeekagent.domain.models import StrictModel


class ErrorCode(StrEnum):
    INVALID_REQUEST = "invalid_request"
    INVALID_WORKFLOW = "invalid_workflow"
    INVALID_TOOL_GROUP = "invalid_tool_group"
    NODE_TYPE_NOT_SUPPORTED = "node_type_not_supported"
    LOCAL_ACCESS_REQUIRED = "local_access_required"
    PERMISSION_DENIED = "permission_denied"
    ORIGIN_REJECTED = "origin_rejected"
    HOST_REJECTED = "host_rejected"
    RESOURCE_NOT_FOUND = "resource_not_found"
    SESSION_BUSY = "session_busy"
    APPROVAL_RESOLVED = "approval_resolved"
    RUN_GENERATION_CONFLICT = "run_generation_conflict"
    MERGE_CONFLICT = "merge_conflict"
    IDEMPOTENCY_CONFLICT = "idempotency_conflict"
    EVENT_CURSOR_EXPIRED = "event_cursor_expired"
    SNAPSHOT_EXPIRED = "snapshot_expired"
    CHECKPOINT_EXPIRED = "checkpoint_expired"
    PREVIEW_EXPIRED = "preview_expired"
    VERSION_CONFLICT = "version_conflict"
    VERSION_REQUIRED = "version_required"
    CAPACITY_EXCEEDED = "capacity_exceeded"
    DEPENDENCY_UNAVAILABLE = "dependency_unavailable"
    SYSTEM_KEYRING_UNAVAILABLE = "system_keyring_unavailable"
    ENV_MISSING = "env_missing"
    MODEL_CAPABILITY_UNSUPPORTED = "model_capability_unsupported"
    CREDENTIAL_UNAVAILABLE = "credential_unavailable"
    UNSUPPORTED_MEDIA_TYPE = "unsupported_media_type"
    PAYLOAD_TOO_LARGE = "payload_too_large"
    RANGE_NOT_SATISFIABLE = "range_not_satisfiable"
    OPERATION_RESULT_UNKNOWN = "operation_result_unknown"
    DEPENDENCY_CONFLICT = "dependency_conflict"
    INTERNAL_ERROR = "internal_error"


class ErrorDetail(StrictModel):
    code: ErrorCode
    message: str
    retryable: bool
    request_id: str
    details: dict[str, JsonValue] = Field(default_factory=dict)


class ErrorResponse(StrictModel):
    error: ErrorDetail


class ServiceError(Exception):
    def __init__(
        self,
        code: ErrorCode,
        message: str,
        status_code: int = 400,
        *,
        retryable: bool = False,
        details: dict[str, JsonValue] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retryable = retryable
        self.details = details or {}

    def response(self, request_id: str) -> ErrorResponse:
        return ErrorResponse(
            error=ErrorDetail(
                code=self.code,
                message=self.message,
                retryable=self.retryable,
                request_id=request_id,
                details=self.details,
            )
        )


class SteeringBoundary(ServiceError):
    def __init__(self) -> None:
        super().__init__(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Pending guidance requires a new execution boundary.",
            409,
        )
