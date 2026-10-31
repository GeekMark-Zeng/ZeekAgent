"""Observe native async retries without changing retry or authorization semantics."""

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from langchain.agents.middleware import ModelRequest, ModelResponse, ModelRetryMiddleware
from langchain_core.messages import AIMessage

type RetryObserver = Callable[[str, int, int, Exception | None], None]


class ObservedModelRetry(ModelRetryMiddleware):
    def __init__(
        self,
        on_retry: RetryObserver,
        *,
        retry_on: Callable[[Exception], bool],
        **options: Any,
    ) -> None:
        super().__init__(retry_on=retry_on, **options)
        self.on_retry = on_retry
        self.retryable = retry_on

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any] | AIMessage:
        key = uuid4().hex
        retries = 0

        async def observed(current: ModelRequest[Any]) -> ModelResponse[Any]:
            nonlocal retries
            try:
                return await handler(current)
            except Exception as error:
                if retries < self.max_retries and self.retryable(error):
                    retries += 1
                    self.on_retry(key, retries, self.max_retries, error)
                raise

        try:
            return await super().awrap_model_call(request, observed)
        finally:
            self.on_retry(key, retries, self.max_retries, None)
