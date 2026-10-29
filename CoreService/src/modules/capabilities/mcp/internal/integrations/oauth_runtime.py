"""Serialize refresh flows and rebuild native auth from current durable credentials."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing

import httpx2


class RefreshingOAuth(httpx2.Auth):
    def __init__(self, lock: asyncio.Lock, prepare: Callable[[], Awaitable[httpx2.Auth]]):
        self.lock, self.prepare = lock, prepare

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        async with self.lock:
            provider = await self.prepare()
            async with aclosing(provider.async_auth_flow(request)) as flow:
                outgoing = await anext(flow)
                while True:
                    response = yield outgoing
                    try:
                        outgoing = await flow.asend(response)
                    except StopAsyncIteration:
                        return
