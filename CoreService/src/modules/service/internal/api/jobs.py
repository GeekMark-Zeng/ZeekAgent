"""Read durable background job outcomes without repeating the operation."""

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.domain.jobs import Job, JobAccepted, JobResume
from zeekagent.modules.service.internal.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    ResourceVersion,
    mutation_response,
)
from zeekagent.modules.storage.api.jobs import JobService

router = APIRouter(prefix="/api/v1", tags=["Jobs"])


@router.get("/jobs/{job_id}", operation_id="getJob")
async def get_job(job_id: str, request: Request, response: Response) -> Job:
    service: JobService = request.app.state.jobs
    job = await service.get(job_id)
    response.headers["ETag"] = f'"{job.version}"'
    return job


@router.post(
    "/jobs/{job_id}/resume",
    operation_id="resumeJob",
    status_code=202,
    response_model=JobAccepted,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def resume_job(
    job_id: str, body: JobResume, request: Request, key: IdempotencyKey, version: ResourceVersion
) -> JSONResponse:
    service: JobService = request.app.state.jobs
    result = await service.resume(job_id, body, version, key)
    if request.app.state.job_dispatcher is not None:
        request.app.state.job_dispatcher.notify()
    return mutation_response(result)
