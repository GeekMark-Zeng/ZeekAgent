"""Single-attempt GitHub Gist creation against a fixed endpoint with bounded responses."""

import json
from urllib.parse import urlsplit

import httpx

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import ShareJobResult
from zeekagent.domain.shares import SharePreview


class GistRejected(ServiceError):
    """A documented client rejection did not create a Gist."""


class GistClient:
    endpoint = "https://api.github.com/gists"

    def __init__(
        self, max_response_bytes: int, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.max_response_bytes = max_response_bytes
        self.transport = transport

    async def create(self, preview: SharePreview, token: str) -> ShareJobResult:
        async with httpx.AsyncClient(
            transport=self.transport, trust_env=False, follow_redirects=False, timeout=30
        ) as client:
            async with client.stream(
                "POST",
                self.endpoint,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2026-03-10",
                    "Accept-Encoding": "identity",
                },
                json={
                    "description": preview.description,
                    "public": preview.visibility == "public",
                    "files": {file.name: {"content": file.content} for file in preview.files},
                },
            ) as response:
                if response.status_code in {400, 401, 403, 404, 413, 422, 429}:
                    raise GistRejected(
                        ErrorCode.PERMISSION_DENIED
                        if response.status_code in {401, 403}
                        else ErrorCode.DEPENDENCY_CONFLICT,
                        "GitHub rejected the publication request.",
                        403 if response.status_code in {401, 403} else 409,
                        details={"upstream_status": response.status_code},
                    )
                if (
                    response.status_code != 201
                    or response.headers.get("content-encoding", "identity") != "identity"
                ):
                    raise ValueError("The publication outcome requires reconciliation.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > self.max_response_bytes:
                        raise ValueError("The publication response exceeded its bound.")
        value = json.loads(body)
        identifier, url, public = value.get("id"), value.get("html_url"), value.get("public")
        if (
            not isinstance(identifier, str)
            or not identifier
            or not isinstance(url, str)
            or type(public) is not bool
        ):
            raise ValueError("The publication receipt is incomplete.")
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.netloc != "gist.github.com"
            or parsed.query
            or parsed.fragment
            or parsed.path.rstrip("/").rsplit("/", 1)[-1] != identifier
            or public != (preview.visibility == "public")
        ):
            raise ValueError("The publication receipt does not match the requested visibility.")
        return ShareJobResult(
            gist_id=identifier, gist_url=url, visibility="public" if public else "secret"
        )
