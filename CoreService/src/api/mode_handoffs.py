"""Switch the current development strategy through a durable execution handoff."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from zeekagent.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    ResourceVersion,
    mutation_response,
)
from zeekagent.application.mode_handoffs import ModeSwitchService
from zeekagent.domain.mode_handoffs import ModeSwitch, RunModeSwitch

router = APIRouter(prefix="/api/v1", tags=["Runs"])


def mode_switch_service(request: Request) -> ModeSwitchService:
    service: ModeSwitchService = request.app.state.mode_switches
    return service


Switches = Annotated[ModeSwitchService, Depends(mode_switch_service)]


@router.post(
    "/runs/{run_id}/switch-mode",
    operation_id="switchRunMode",
    response_model=ModeSwitch,
    status_code=202,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def switch_mode(
    run_id: str,
    body: RunModeSwitch,
    service: Switches,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(await service.request(run_id, body, version, key))


@router.get(
    "/runs/{run_id}/mode-switch", operation_id="getRunModeSwitch", response_model=ModeSwitch | None
)
async def get_switch(run_id: str, service: Switches) -> ModeSwitch | None:
    return await service.get(run_id)
