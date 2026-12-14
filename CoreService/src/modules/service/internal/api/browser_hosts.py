"""Paired desktop-only browser control, excluded from the model and renderer catalogs."""

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import Field

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import StrictModel
from zeekagent.modules.capabilities.browser.api.desktop_host import DesktopBrowserHost

router = APIRouter(prefix="/api/v1", include_in_schema=False)


def paired(request: Request) -> DesktopBrowserHost:
    host: DesktopBrowserHost = request.app.state.browser_host
    keys = request.headers.getlist("x-zeek-browser-key")
    try:
        if request.headers.getlist("origin") or len(keys) != 1:
            raise PermissionError("Browser host control cannot be called by a web page.")
        host.authenticate(keys[0])
        return host
    except PermissionError as error:
        raise ServiceError(ErrorCode.PERMISSION_DENIED, str(error), 403) from error


def epoch(request: Request, host: DesktopBrowserHost) -> str:
    value = request.headers.get("x-zeek-browser-epoch", "")
    try:
        host.check_epoch(value)
    except PermissionError as error:
        raise ServiceError(ErrorCode.PERMISSION_DENIED, str(error), 403) from error
    return value


PairedHost = Annotated[DesktopBrowserHost, Depends(paired)]


@router.post("/browser-hosts/register")
async def register(request: Request, host: PairedHost) -> dict[str, Any]:
    try:
        value = host.register(await request.json())
        return {"host_id": value, "epoch": value}
    except ValueError as error:
        raise ServiceError(ErrorCode.INVALID_REQUEST, str(error), 409) from error


@router.get("/browser-hosts/{host_id}/events")
async def events(host_id: str, request: Request, host: PairedHost) -> StreamingResponse:
    current = epoch(request, host)
    if current != host_id:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The browser host identity does not match.", 403
        )
    try:
        queue = host.open_events(current)
    except ValueError as error:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, str(error), 409) from error

    async def stream() -> AsyncIterator[str]:
        try:
            while current == host.epoch:
                try:
                    event = await asyncio.wait_for(queue.get(), 5)
                except TimeoutError:
                    frame = ": heartbeat\n\n"
                else:
                    frame = "data: " + json.dumps(event) + "\n\n"
                if current == host.epoch:
                    yield frame
        finally:
            host.disconnected(current)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"}
    )


@router.post("/browser-hosts/reconnect")
async def reconnect(request: Request, host: PairedHost) -> dict[str, str]:
    previous = request.headers.getlist("x-zeek-browser-epoch")
    try:
        value = host.reconnect(previous[0] if len(previous) == 1 else "")
    except PermissionError as error:
        raise ServiceError(ErrorCode.PERMISSION_DENIED, str(error), 403) from error
    return {"host_id": value, "epoch": value}


@router.post("/browser-hosts/{host_id}/claims")
async def claim(host_id: str, request: Request, host: PairedHost) -> dict[str, Any]:
    current = epoch(request, host)
    body = await request.json()
    try:
        if current != host_id or set(body) != {"execution_id"}:
            raise ValueError("Invalid browser claim.")
        return host.claim(
            body["execution_id"], current, request.headers.get("x-zeek-browser-claim")
        )
    except (ValueError, PermissionError) as error:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, str(error), 409) from error


@router.post("/browser-executions/{execution_id}/claim-failure")
async def claim_failure(execution_id: str, request: Request, host: PairedHost) -> Any:
    current = epoch(request, host)
    try:
        return await host.claim_failure(
            execution_id, current, request.headers.get("x-zeek-browser-claim", "")
        )
    except PermissionError as error:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, str(error), 409) from error


@router.get("/browser-executions/{execution_id}/resources")
async def resource(execution_id: str, path: str, request: Request, host: PairedHost) -> Response:
    try:
        data = await host.resource(execution_id, epoch(request, host), path)
        return Response(
            data, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}
        )
    except (PermissionError, FileNotFoundError, ValueError) as error:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The fixed browser resource is unavailable.", 403
        ) from error


@router.post("/browser-executions/{execution_id}/reports")
async def report(execution_id: str, request: Request, host: PairedHost) -> Any:
    try:
        return await host.report(execution_id, epoch(request, host), await request.json())
    except (PermissionError, ValueError) as error:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, str(error), 409) from error


class ApplicationRequest(StrictModel):
    id: str = Field(max_length=36)
    method: str = Field(max_length=6)
    path: str = Field(max_length=4096)
    port: int = Field(strict=True, ge=1, le=65535)
    content_type: str = Field(max_length=256)
    body: str = Field(max_length=1398104)


@router.post("/browser-executions/{execution_id}/application")
async def application(execution_id: str, request: Request, host: PairedHost) -> dict[str, Any]:
    current = epoch(request, host)
    try:
        job = host.get(execution_id, current)
        if not job.claimed or job.application is None:
            raise PermissionError("The execution has no claimed service mount.")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 2 * 1024 * 1024:
                raise ValueError("The service request exceeds its transport boundary.")
            raw.extend(chunk)
        value = ApplicationRequest.model_validate_json(raw)
        reply = await job.application.exchange(
            value.id,
            value.method,
            value.path,
            value.content_type,
            base64.b64decode(value.body, validate=True),
            value.port,
        )
        host.get(execution_id, current)
        return {
            "status": reply.status,
            "content_type": reply.content_type,
            **({"location": reply.location} if reply.location else {}),
            "body": base64.b64encode(reply.body).decode("ascii"),
        }
    except PermissionError as error:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The browser service lease is unavailable.", 403
        ) from error
    except ValueError as error:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "The mounted service request is invalid.", 422
        ) from error
    except OSError as error:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The isolated application did not return a confirmed response.",
            503,
        ) from error
