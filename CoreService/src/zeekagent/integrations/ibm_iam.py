"""Acquire short-lived IBM IAM tokens without exposing API keys to SDK workers."""

import asyncio
import hashlib
import json

import httpx2

from zeekagent.domain.errors import ErrorCode, ServiceError


class IbmIAMToken:
    def __init__(
        self, url: str, timeout_seconds: float, transport: httpx2.AsyncBaseTransport | None
    ) -> None:
        self.url = url
        self.http = httpx2.AsyncClient(
            transport=transport, trust_env=False, follow_redirects=False, timeout=timeout_seconds
        )
        self.fingerprint: bytes | None = None
        self.token: str | None = None
        self.expires = 0.0
        self.lock = asyncio.Lock()

    async def get(self, api_key: str) -> str:
        fingerprint = hashlib.sha256(api_key.encode()).digest()
        async with self.lock:
            now = asyncio.get_running_loop().time()
            if self.fingerprint == fingerprint and self.token is not None and now < self.expires:
                return self.token
            try:
                async with self.http.stream(
                    "POST",
                    self.url,
                    data={
                        "grant_type": "urn:ibm:params:oauth:grant-type:apikey",
                        "apikey": api_key,
                    },
                    headers={"Accept": "application/json"},
                ) as response:
                    response.raise_for_status()
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > 65536:
                            raise ValueError("IAM response exceeds its bound.")
                    value = json.loads(data)
                token = value.get("access_token")
                lifetime = value.get("expires_in")
                if (
                    not isinstance(token, str)
                    or not token
                    or type(lifetime) is not int
                    or lifetime <= 0
                    or str(value.get("token_type", "Bearer")).lower() != "bearer"
                ):
                    raise ValueError("IAM did not return a usable bearer token.")
            except (httpx2.HTTPError, ValueError, TypeError, AttributeError) as error:
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE,
                    "IBM IAM token acquisition failed; check the selected credential and issuer.",
                    503,
                ) from error
            self.fingerprint = fingerprint
            self.token = token
            self.expires = now + max(0, lifetime - 30)
            return token

    async def close(self) -> None:
        self.token = None
        self.fingerprint = None
        await self.http.aclose()
