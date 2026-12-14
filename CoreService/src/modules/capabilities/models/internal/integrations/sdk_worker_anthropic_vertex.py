"""Native Anthropic Vertex streaming with explicit project, region, and owned clients."""

import importlib
from contextlib import asynccontextmanager
from typing import Any

clients = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
    if __package__
    else "sdk_worker_clients"
)


def remote_images(value: Any) -> Any:
    if isinstance(value, list):
        return [remote_images(item) for item in value]
    if isinstance(value, dict):
        if value.get("type") == "image_url":
            image = value["image_url"]
            url = image if isinstance(image, str) else image["url"]
            if url.startswith(("http://", "https://")):
                return {"type": "image", "source": {"type": "url", "url": url}}
            if not url.startswith("data:"):
                raise ValueError("Anthropic Vertex images must be inline data or HTTP URLs.")
        return {key: remote_images(item) for key, item in value.items()}
    return value


@asynccontextmanager
async def vertex_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: Any,
    http: Any,
    sync_http: Any,
    timeout_seconds: float,
) -> Any:
    clients.verify_client_versions("chatanthropicvertex")
    native = importlib.import_module("langchain_google_vertexai._anthropic_utils")
    outputs = importlib.import_module("langchain_core.outputs")
    messages = importlib.import_module("langchain_core.messages")
    translator = importlib.import_module("langchain_core.messages.block_translators.anthropic")
    target = parameters.pop("vertex")
    endpoint = parameters.pop("base_url").rstrip("/") + "/" + target["api_version"]
    effort = parameters.pop("reasoning_effort", None)

    class OwnedVertex(model_class):  # type: ignore[misc]
        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            values = [
                value.model_copy(update={"content": remote_images(value.content)})
                for value in values
            ]
            params = self._format_params(
                messages=values,
                stop=stop,
                **{key: value for key, value in kwargs.items() if not key.startswith("ls_")},
            )
            if effort is not None:
                params.setdefault("output_config", {})["effort"] = effort
            raw_usage = []
            initial = {}
            final = {}
            complete = False
            identity = None
            async with await self.async_client.messages.create(**params, stream=True) as stream:
                async for event in stream:
                    if event.type == "message_start":
                        if identity is not None:
                            raise ValueError("Anthropic Vertex emitted multiple message starts.")
                        identity = event.message.id
                        initial = event.message.usage.model_dump(exclude_none=True)
                        raw_usage.append(initial)
                    elif event.type == "message_delta":
                        final = event.usage.model_dump(exclude_none=True)
                    elif event.type == "message_stop":
                        complete = True
                    chunk = native._make_message_chunk_from_anthropic_event(
                        event, stream_usage=False, coerce_content_to_string=False
                    )
                    if chunk is not None:
                        chunk.content = translator.translate_content_chunk(chunk)
                        yield outputs.ChatGenerationChunk(message=chunk)
            if not complete or identity is None:
                raise ValueError("Anthropic Vertex stream ended before message completion.")
            if final:
                raw_usage.append(final)
            counts: list[Any] = [
                final.get("input_tokens", initial.get("input_tokens")),
                final.get("output_tokens"),
                final.get("cache_read_input_tokens", initial.get("cache_read_input_tokens", 0)),
                final.get(
                    "cache_creation_input_tokens", initial.get("cache_creation_input_tokens", 0)
                ),
            ]
            known = all(type(value) is int and value >= 0 for value in counts)
            usage = (
                {
                    "input_tokens": counts[0] + counts[2] + counts[3],
                    "output_tokens": counts[1],
                    "total_tokens": sum(counts),
                    "input_token_details": {
                        key: counts[index]
                        for index, key in ((2, "cache_read"), (3, "cache_creation"))
                        if key + "_input_tokens" in initial or key + "_input_tokens" in final
                    },
                }
                if known
                else None
            )
            yield outputs.ChatGenerationChunk(
                message=messages.AIMessageChunk(
                    content="",
                    usage_metadata=usage,
                    response_metadata={"id": identity, "raw_usage": raw_usage},
                )
            )

    model = OwnedVertex(
        **parameters,
        **common,
        project=target["project"],
        location=target["location"],
        api_endpoint=endpoint,
        access_token="zeek-managed-credential",
        http_client=sync_http,
        async_http_client=http,
        max_retries=0,
        timeout=timeout_seconds,
        stream_usage=False,
    )
    try:
        yield model
    finally:
        await model.async_client.close()
        model.client.close()
