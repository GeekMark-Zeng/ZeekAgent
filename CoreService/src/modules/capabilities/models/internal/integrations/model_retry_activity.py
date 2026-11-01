"""Apply scheduled waits around native retries while retaining dispatch and cleanup boundaries."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any, NoReturn
from uuid import uuid4

from langchain.agents.middleware import ModelRequest, ModelResponse, ModelRetryMiddleware
from langchain_core.messages import AIMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.provider_failures import (
    provider_failure_diagnostic,
)

type RetryObserver = Callable[[str, int, int, Exception | None], None]
type AsyncRetryObserver = Callable[[str, int, int, Exception], Awaitable[None]]
RETRY_DELAYS = (0, 10, 30, 60, 120)
_retry_attempt: ContextVar[tuple[int, Exception | None] | None] = ContextVar(
    "model_retry_attempt", default=None
)


def model_retry_attempt() -> tuple[int, Exception | None] | None:
    return _retry_attempt.get()


async def wait_for_retry(seconds: float) -> None:
    await asyncio.sleep(seconds)


def wait_for_retry_sync(seconds: float) -> None:
    time.sleep(seconds)


class ObservedModelRetry(ModelRetryMiddleware):
    def __init__(
        self,
        on_retry: RetryObserver | None,
        *,
        retry_on: Callable[[Exception], bool],
        on_retry_async: AsyncRetryObserver | None = None,
        **options: Any,
    ) -> None:
        super().__init__(retry_on=retry_on, **options)
        self.on_retry = on_retry
        self.on_retry_async = on_retry_async
        self.retryable = retry_on

    def _notify(self, key: str, attempt: int, error: Exception | None) -> None:
        if self.on_retry is not None:
            self.on_retry(key, attempt, self.max_retries, error)

    def _handle_failure(self, exc: Exception, attempts_made: int) -> NoReturn:
        if self.max_retries == 0:
            raise exc
        diagnostic = provider_failure_diagnostic(exc)
        message = diagnostic.message if diagnostic is not None else "The external request failed."
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            message + " All retries are exhausted. Work is stopping safely; progress is retained.",
            503,
            details={
                "external_request_exhausted": True,
                "retry_count": attempts_made - 1,
                "max_retries": self.max_retries,
                "resume_required": True,
                "cause": diagnostic.model_dump(mode="json") if diagnostic is not None else None,
            },
        ) from exc

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any] | AIMessage:
        key = uuid4().hex
        retries = 0
        previous_error: Exception | None = None

        def observed(current: ModelRequest[Any]) -> ModelResponse[Any]:
            nonlocal retries, previous_error
            if retries:
                wait_for_retry_sync(RETRY_DELAYS[min(retries - 1, len(RETRY_DELAYS) - 1)])
            token = _retry_attempt.set((retries, previous_error))
            try:
                return handler(current)
            except Exception as error:
                previous_error = error
                if retries < self.max_retries and self.retryable(error):
                    retries += 1
                    self._notify(key, retries, error)
                raise
            finally:
                _retry_attempt.reset(token)

        try:
            return super().wrap_model_call(request, observed)
        finally:
            self._notify(key, retries, None)

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any] | AIMessage:
        key = uuid4().hex
        retries = 0
        previous_error: Exception | None = None

        async def observed(current: ModelRequest[Any]) -> ModelResponse[Any]:
            nonlocal retries, previous_error
            if retries:
                await wait_for_retry(RETRY_DELAYS[min(retries - 1, len(RETRY_DELAYS) - 1)])
            token = _retry_attempt.set((retries, previous_error))
            try:
                return await handler(current)
            except Exception as error:
                previous_error = error
                if retries < self.max_retries and self.retryable(error):
                    retries += 1
                    self._notify(key, retries, error)
                    if self.on_retry_async is not None:
                        try:
                            await self.on_retry_async(key, retries, self.max_retries, error)
                        except Exception as notice_error:
                            # A local persistence failure must never replay external model I/O.
                            raise ServiceError(
                                ErrorCode.INTERNAL_ERROR,
                                "The scheduled retry could not be recorded; progress is retained.",
                                500,
                            ) from notice_error
                raise
            finally:
                _retry_attempt.reset(token)

        try:
            return await super().awrap_model_call(request, observed)
        finally:
            self._notify(key, retries, None)
