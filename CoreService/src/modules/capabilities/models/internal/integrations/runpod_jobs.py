"""Restrict a native RunPod attempt to its own submitted job and cancellation."""

import asyncio
import base64
import logging
import re
from typing import Any

import httpx2

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.sdk_wire import Channel

logger = logging.getLogger(__name__)


class RunPodAttempt:
    def __init__(self, http: httpx2.AsyncClient, base_url: str, endpoint_id: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", endpoint_id):
            raise ValueError("RunPod model names must identify literal endpoint IDs.")
        self.http = http
        self.root = base_url.rstrip("/") + "/" + endpoint_id
        self.submitted = False
        self.job_id: str | None = None
        self.finished = False

    async def relay(self, channel: Channel, frame: dict[str, Any]) -> None:
        url, method = frame.get("url"), frame.get("method")
        if method == "POST" and url == self.root + "/run" and not self.submitted:
            self.submitted = True
            body = base64.b64decode(frame["body"], validate=True)
        elif (
            method == "GET"
            and self.job_id is not None
            and url == self.root + "/status/" + self.job_id
            and not self.finished
        ):
            body = None
        else:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "RunPod job target is not allowed.", 403
            )
        response = await self.http.request(
            method, url, content=body, headers={"Content-Type": "application/json"}
        )
        if response.is_success:
            raw = response.json()
            job_id = raw.get("id") if isinstance(raw, dict) else None
            if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", job_id):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "RunPod did not return a valid job ID.", 503
                )
            if self.job_id is not None and self.job_id != job_id:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "RunPod changed the job ID during polling.",
                    503,
                )
            self.job_id = job_id
            self.finished = raw.get("status") in {"COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"}
        await channel.write(
            {
                "kind": "http_response",
                "status": response.status_code,
                "headers": [["content-type", "application/json"]],
            }
        )
        for offset in range(0, len(response.content), 65536):
            await channel.write(
                {
                    "kind": "http_chunk",
                    "data": base64.b64encode(response.content[offset : offset + 65536]).decode(),
                }
            )
        await channel.write({"kind": "http_end"})

    async def close(self) -> None:
        if self.job_id is None or self.finished:
            return
        try:
            async with asyncio.timeout(5):
                response = await self.http.post(self.root + "/cancel/" + self.job_id)
                response.raise_for_status()
                raw = response.json()
                if raw.get("id") != self.job_id or raw.get("status") != "CANCELLED":
                    raise ValueError("RunPod cancellation was not confirmed.")
                self.finished = True
        except Exception:
            logger.warning("RunPod remote cancellation was not confirmed; check the endpoint jobs.")
