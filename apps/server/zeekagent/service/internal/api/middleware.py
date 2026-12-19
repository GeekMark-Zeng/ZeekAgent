"""Local-only HTTP access checks, request IDs, and bounded JSON validation."""

import json
import math
from urllib.parse import urlsplit
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.origins import is_loopback_host


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    value: dict[str, object] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON object key.")
        value[key] = item
    return value


def _reject_constant(value: str) -> None:
    raise ValueError("Non-finite JSON numbers are not supported.")


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON numbers are not supported.")
    return number


def apply_transport_headers(
    response: MutableHeaders, request: Headers, request_id: str, settings: AppSettings
) -> None:
    response["X-Request-ID"] = request_id
    response["X-Content-Type-Options"] = "nosniff"
    if request.get("origin") in settings.allowed_origins:
        response["Access-Control-Allow-Origin"] = request["origin"]
        response.add_vary_header("Origin")
        response["Access-Control-Expose-Headers"] = (
            "ETag, Location, X-Request-ID, Retry-After, "
            "Content-Disposition, Content-Range, Accept-Ranges, Allow"
        )


class LocalAccessMiddleware:
    def __init__(self, app: ASGIApp, settings: AppSettings) -> None:
        self.app = app
        self.settings = settings

    def _check_access(self, scope: Scope, headers: Headers) -> None:
        peer = scope.get("client")
        if not peer or not is_loopback_host(peer[0]):
            raise ServiceError(ErrorCode.LOCAL_ACCESS_REQUIRED, "Local access is required.", 403)
        hosts = headers.getlist("host")
        if len(hosts) != 1:
            raise ServiceError(ErrorCode.HOST_REJECTED, "The Host header is not allowed.", 403)
        try:
            host = urlsplit("//" + hosts[0])
            valid_host = (
                host.hostname is not None
                and is_loopback_host(host.hostname)
                and host.port in {None, self.settings.port}
                and host.username is None
                and host.password is None
                and not host.path
                and not host.query
                and not host.fragment
                and not any(character.isspace() for character in hosts[0])
            )
        except ValueError:
            valid_host = False
        if not valid_host:
            raise ServiceError(ErrorCode.HOST_REJECTED, "The Host header is not allowed.", 403)
        origins = headers.getlist("origin")
        if len(origins) > 1 or (origins and origins[0] not in self.settings.allowed_origins):
            raise ServiceError(ErrorCode.ORIGIN_REJECTED, "The browser origin is not allowed.", 403)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = "req_" + uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        headers = Headers(scope=scope)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                apply_transport_headers(
                    MutableHeaders(scope=message), headers, request_id, self.settings
                )
            await send(message)

        try:
            self._check_access(scope, headers)
            if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
                response = self._preflight(headers)
                await response(scope, receive, send_with_headers)
                return
            await self.app(scope, receive, send_with_headers)
        except ServiceError as exc:
            response = JSONResponse(
                exc.response(request_id).model_dump(mode="json"), status_code=exc.status_code
            )
            await response(scope, receive, send_with_headers)

    def _preflight(self, headers: Headers) -> Response:
        if headers.get("origin") not in self.settings.allowed_origins:
            raise ServiceError(ErrorCode.ORIGIN_REJECTED, "The browser origin is not allowed.", 403)
        methods = {"GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"}
        allowed_headers = {
            "content-type",
            "if-match",
            "idempotency-key",
            "last-event-id",
            "range",
            "x-request-id",
        }
        requested = {
            item.strip().lower()
            for item in headers.get("access-control-request-headers", "").split(",")
            if item.strip()
        }
        if headers["access-control-request-method"] not in methods or requested - allowed_headers:
            raise ServiceError(
                ErrorCode.ORIGIN_REJECTED, "The preflight request is not allowed.", 403
            )
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Methods": ", ".join(sorted(methods)),
                "Access-Control-Allow-Headers": ", ".join(sorted(allowed_headers)),
                "Access-Control-Max-Age": "600",
                "Vary": "Access-Control-Request-Method, Access-Control-Request-Headers",
            },
        )


class JSONBodyMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in {"POST", "PATCH", "PUT"}:
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        media_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        multipart = (
            scope["method"] == "POST"
            and scope["path"] == "/api/v1/artifacts"
            and media_type == "multipart/form-data"
        )
        if media_type != "application/json" and not multipart:
            raise ServiceError(
                ErrorCode.UNSUPPORTED_MEDIA_TYPE, "A JSON request body is required.", 415
            )
        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self.max_bytes:
                raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The request is too large.", 413)
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        try:
            if not multipart:
                json.loads(
                    body.decode("utf-8"),
                    object_pairs_hook=_unique_object,
                    parse_constant=_reject_constant,
                    parse_float=_finite_float,
                )
        except (ValueError, UnicodeDecodeError, RecursionError) as exc:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The request body is not valid JSON."
            ) from exc
        delivered = False

        async def replay_body() -> Message:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_body, send)
