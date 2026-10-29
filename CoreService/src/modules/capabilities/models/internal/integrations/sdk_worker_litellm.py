"""Native LiteLLM chat with one explicit endpoint and authoritative provider usage."""

import importlib
from contextlib import asynccontextmanager
from typing import Any

clients = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
    if __package__
    else "sdk_worker_clients"
)


class RawResponse:
    def __init__(self, response: Any, observer: Any, streaming: bool) -> None:
        self.response, self.observer, self.streaming = response, observer, streaming

    @property
    def headers(self) -> Any:
        return self.response.headers

    def parse(self) -> Any:
        value = self.response.parse()
        return self.observer.observe(value) if self.streaming else value


class RawCompletions:
    def __init__(self, resource: Any, observer: Any) -> None:
        self.resource, self.observer = resource, observer

    async def create(self, **parameters: Any) -> Any:
        self.observer.require_model(parameters)
        response = await self.resource.create(**parameters)
        return RawResponse(response, self.observer, bool(parameters.get("stream")))


class ProviderCompletions(clients.ObservedCompletions):  # type: ignore[misc,name-defined]
    def __init__(self, resource: Any, model_name: str) -> None:
        super().__init__(resource)
        self.model_name = model_name
        self.identity_changed = False

    def require_model(self, parameters: dict[str, Any]) -> None:
        if parameters.get("model") != self.model_name:
            self.identity_changed = True
            raise ValueError("The routing SDK changed the explicit model identity.")

    @property
    def with_raw_response(self) -> Any:
        return RawCompletions(self.resource.with_raw_response, self)

    async def observe(self, stream: Any) -> Any:
        try:
            async for chunk in stream:
                usage = chunk.usage
                if usage is not None:
                    value = usage.model_dump()
                    if len(self.usage_records) < 2 and value not in self.usage_records:
                        self.usage_records.append(value)
                yield chunk
        finally:
            await stream.close()


def owned_litellm(model_class: Any, client: Any, observer: ProviderCompletions) -> Any:
    class OwnedLiteLLM(model_class):  # type: ignore[misc]
        async def acompletion_with_retry(self, *args: Any, **kwargs: Any) -> Any:
            try:
                return await super().acompletion_with_retry(
                    *args,
                    **kwargs,
                    client=client,
                    num_retries=0,
                    max_retries=0,
                    allowed_openai_params=["reasoning_effort"],
                    drop_params=False,
                    # Audited hook keeps protocol selection under service control.
                    _skip_responses_api_bridge=True,
                )
            except Exception:
                if observer.identity_changed:
                    raise ValueError(
                        "The routing SDK changed the explicit model identity."
                    ) from None
                raise

        async def _astream(self, *args: Any, **kwargs: Any) -> Any:
            try:
                async for result in super()._astream(*args, **kwargs):
                    # Only the underlying provider's usage is authoritative.
                    result.message = result.message.model_copy(update={"usage_metadata": None})
                    yield result
            except Exception:
                if observer.identity_changed:
                    raise ValueError(
                        "The routing SDK changed the explicit model identity."
                    ) from None
                raise

    return OwnedLiteLLM


@asynccontextmanager
async def litellm_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    async_http: Any,
    timeout_seconds: float,
) -> Any:
    clients.verify_client_versions("chatlitellm")
    sdk = importlib.import_module("openai")
    endpoint = parameters.pop("base_url")
    effort = parameters.pop("reasoning_effort", None)
    async with sdk.AsyncOpenAI(
        api_key="zeek-managed-credential",
        base_url=endpoint,
        timeout=timeout_seconds,
        max_retries=0,
        http_client=async_http,
    ) as client:
        observer = ProviderCompletions(client.chat.completions, parameters["model"])
        client.chat.completions = observer
        yield clients.observed_model(owned_litellm(model_class, client, observer), observer)(
            **parameters,
            **common,
            api_base=endpoint,
            api_key="zeek-managed-credential",
            custom_llm_provider="openai",
            streaming=True,
            request_timeout=timeout_seconds,
            max_retries=0,
            model_kwargs={"reasoning_effort": effort} if effort is not None else {},
        )
