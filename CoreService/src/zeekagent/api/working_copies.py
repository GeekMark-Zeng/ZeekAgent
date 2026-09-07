"""Read the actual preparation state and execution directory of a session copy."""

from fastapi import APIRouter, Request, Response

from zeekagent.domain.working_copies import WorkingCopy

router = APIRouter(prefix="/api/v1", tags=["Working copies"])


@router.get("/working-copies/{copy_id}", operation_id="getWorkingCopy")
async def get_working_copy(copy_id: str, request: Request, response: Response) -> WorkingCopy:
    result: WorkingCopy = await request.app.state.working_copies.get(copy_id)
    response.headers["ETag"] = f'"{result.version}"'
    return result
