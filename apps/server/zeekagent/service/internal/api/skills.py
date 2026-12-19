"""Skill catalogs, strict validation, and coordinated source management."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import Field

from zeekagent.adapters.engines.runtime.execution.api.skills import SkillService
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.skills import Skill, SkillCreate, SkillPage, SkillPatch, SkillValidation
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Skills"])


class ValidationResult(StrictModel):
    valid: bool
    diagnostics: list[Diagnostic] = Field(default_factory=list)


def service(request: Request) -> SkillService:
    value: SkillService = request.app.state.skills
    return value


Skills = Annotated[SkillService, Depends(service)]


@router.get("/skills", operation_id="listSkills")
async def list_skills(service: Skills, page: Paging, workspace_id: str | None = None) -> SkillPage:
    return await service.list(
        workspace_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.post(
    "/skills",
    operation_id="createSkill",
    status_code=201,
    response_model=Skill,
    openapi_extra=IDEMPOTENT,
)
async def create_skill(body: SkillCreate, service: Skills, key: IdempotencyKey) -> JSONResponse:
    return mutation_response(await service.create(body, key))


@router.post("/skills/validations", operation_id="validateSkill")
async def validate_skill(body: SkillValidation) -> ValidationResult:
    if body.directory_name is not None and body.directory_name != body.definition.name:
        return ValidationResult(
            valid=False,
            diagnostics=[
                Diagnostic(
                    code="skill_directory_mismatch",
                    severity="error",
                    path="directory_name",
                    message="The skill name must match its containing directory.",
                )
            ],
        )
    return ValidationResult(valid=True)


@router.get("/skills/{skill_id}", operation_id="getSkill")
async def get_skill(skill_id: str, service: Skills, response: Response) -> Skill:
    value = await service.get(skill_id)
    response.headers["ETag"] = f'"{value.version}"'
    return value


@router.patch(
    "/skills/{skill_id}", operation_id="patchSkill", response_model=Skill, openapi_extra=VERSIONED
)
async def patch_skill(
    skill_id: str, body: SkillPatch, service: Skills, version: ResourceVersion
) -> JSONResponse:
    return mutation_response(await service.change(skill_id, body, version))


@router.delete(
    "/skills/{skill_id}", operation_id="deleteSkill", status_code=204, openapi_extra=VERSIONED
)
async def delete_skill(skill_id: str, service: Skills, version: ResourceVersion) -> Response:
    await service.change(skill_id, None, version)
    return Response(status_code=204)
