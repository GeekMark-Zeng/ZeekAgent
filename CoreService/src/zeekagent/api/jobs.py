"""Read durable background job outcomes without repeating the operation."""

from fastapi import APIRouter, Request, Response

from zeekagent.application.jobs import JobService
from zeekagent.domain.jobs import Job

router = APIRouter(prefix="/api/v1", tags=["Jobs"])


@router.get("/jobs/{job_id}", operation_id="getJob")
async def get_job(job_id: str, request: Request, response: Response) -> Job:
    service: JobService = request.app.state.jobs
    job = await service.get(job_id)
    response.headers["ETag"] = f'"{job.version}"'
    return job
