"""Native Hugging Face chat over an explicitly selected remote inference endpoint."""

import importlib
from contextlib import asynccontextmanager
from math import ceil
from typing import Any

clients = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
    if __package__
    else "sdk_worker_clients"
)


class ObservedInference(clients.ObservedCompletions):  # type: ignore[misc,name-defined]
    async def observe(self, stream: Any) -> Any:
        async def normalized() -> Any:
            try:
                async for chunk in stream:
                    yield inference_value(chunk)
            finally:
                await stream.aclose()

        async for chunk in super().observe(normalized()):
            yield chunk

    async def chat_completion(self, **parameters: Any) -> Any:
        parameters = {
            key: value
            for key, value in parameters.items()
            if key != "strict" and not key.startswith("ls_")
        }
        stream = await self.resource.chat_completion(**parameters)
        return self.observe(stream) if parameters.get("stream") else stream


def inference_value(value: Any) -> Any:
    """Keep native dataclass extras that nested dataclasses.asdict() omits."""
    if isinstance(value, dict):
        return {
            key: inference_value(item)
            for key, item in {**value, **getattr(value, "__dict__", {})}.items()
        }
    if isinstance(value, list):
        return [inference_value(item) for item in value]
    return value


@asynccontextmanager
async def huggingface_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    broker: Any,
    reject: Any,
    timeout_seconds: float,
) -> Any:
    clients.verify_client_versions("chathuggingface")
    hub = importlib.import_module("huggingface_hub")
    http = importlib.import_module("httpx")
    integration = importlib.import_module("langchain_huggingface")

    async def read_error(response: Any) -> None:
        if response.status_code >= 400:
            await response.aread()

    # One isolated worker owns these native factories and every resulting HTTP request.
    hub.set_client_factory(lambda: http.Client(transport=reject, trust_env=False))
    hub.set_async_client_factory(
        lambda: http.AsyncClient(
            transport=broker, trust_env=False, event_hooks={"response": [read_error]}
        )
    )
    name, endpoint = parameters.pop("model"), parameters.pop("base_url")
    effort = parameters.pop("reasoning_effort", None)
    endpoint_model = integration.HuggingFaceEndpoint(
        repo_id=name,
        huggingfacehub_api_token="zeek-managed-credential",
        timeout=ceil(timeout_seconds),
        provider="hf-inference",
        max_new_tokens=parameters["max_tokens"],
    )
    # Endpoint validation creates lazy clients; replace them before any request.
    endpoint_model.client.close()
    await endpoint_model.async_client.close()
    arguments = {
        "base_url": endpoint,
        "api_key": "zeek-managed-credential",
        "timeout": timeout_seconds,
        "provider": "hf-inference",
    }
    async with hub.AsyncInferenceClient(**arguments) as async_client:
        with hub.InferenceClient(**arguments) as sync_client:
            observer = ObservedInference(async_client)
            endpoint_model.client = sync_client
            endpoint_model.async_client = observer
            yield clients.observed_model(model_class, observer)(
                **common,
                **parameters,
                llm=endpoint_model,
                stream_usage=True,
                model_kwargs={"extra_body": {"reasoning_effort": effort}}
                if effort is not None
                else {},
            )
