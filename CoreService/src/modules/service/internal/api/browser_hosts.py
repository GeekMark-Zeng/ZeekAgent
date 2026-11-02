"""Paired desktop-only browser control, excluded from the model and renderer catalogs."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse

from zeekagent.domain.errors import ErrorCode, ServiceError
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

    async def stream() -> AsyncIterator[str]:
        try:
            while current == host.epoch:
                try:
                    event = await asyncio.wait_for(host.events.get(), 5)
                except TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                yield "data: " + json.dumps(event) + "\n\n"
        finally:
            host.disconnected(current)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"}
    )


@router.post("/browser-hosts/{host_id}/claims")
async def claim(host_id: str, request: Request, host: PairedHost) -> dict[str, Any]:
    current = epoch(request, host)
    body = await request.json()
    try:
        if current != host_id or set(body) != {"execution_id"}:
            raise ValueError("Invalid browser claim.")
        return host.claim(body["execution_id"], current)
    except (ValueError, PermissionError) as error:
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
