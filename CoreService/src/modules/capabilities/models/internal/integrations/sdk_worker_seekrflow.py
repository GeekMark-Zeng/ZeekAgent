"""Use SeekrFlow's native request and SSE helpers with explicit owned clients."""

import importlib
from contextlib import aclosing, asynccontextmanager
from typing import Any

clients = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
    if __package__
    else "sdk_worker_clients"
)
projection = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_sync_chat"
    if __package__
    else "sdk_worker_sync_chat"
)


@asynccontextmanager
async def seekrflow_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    http: Any,
    timeout_seconds: float,
) -> Any:
    clients.verify_client_versions("chatseekrflow")
    sdk = importlib.import_module("seekrai")
    native = importlib.import_module("seekrai.abstract.api_requestor")
    types = importlib.import_module("seekrai.types")
    base_model = importlib.import_module("langchain_core.language_models").BaseChatModel
    messages = importlib.import_module("langchain_core.messages")
    convert_tool = importlib.import_module(
        "langchain_core.utils.function_calling"
    ).convert_to_openai_tool
    client = sdk.AsyncSeekrFlow(
        api_key="zeek-managed-credential",
        base_url=parameters["base_url"],
        timeout=timeout_seconds,
        max_retries=0,
    )
    requestor = native.APIRequestor(client.client)

    class OwnedSeekrFlow(model_class):  # type: ignore[misc]
        def _convert_input(self, value: Any) -> Any:
            return base_model._convert_input(self, value)

        def bind_tools(self, tools: Any, *, strict: Any = None, **kwargs: Any) -> Any:
            return self.bind(tools=[convert_tool(tool, strict=strict) for tool in tools], **kwargs)

        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            payload = {
                "model": self.model_name,
                "messages": messages.convert_to_openai_messages(values),
                "max_tokens": parameters["max_tokens"],
                "temperature": self.temperature,
                **{key: value for key, value in kwargs.items() if not key.startswith("ls_")},
                "stream": True,
                "stream_options": {"include_usage": True},
            }
            if parameters.get("reasoning_effort") is not None:
                payload["reasoning_effort"] = parameters["reasoning_effort"]
            if stop is not None:
                payload["stop"] = stop
            url, headers, body = requestor._prepare_request_raw(
                types.SeekrFlowRequest(
                    method="POST", url="inference/chat/completions", params=payload
                )
            )
            async with http.stream("POST", url, headers=headers, content=body) as response:
                if response.status_code != 200:
                    await response.aread()
                    response.raise_for_status()
                    raise RuntimeError("The native Chat endpoint returned an unexpected status.")
                state = projection.SyncChatProjection()
                # The pinned SDK incorrectly splits aiter_text chunks instead of SSE lines.
                async with aclosing(native.parse_stream_async(response.aiter_lines())) as stream:
                    async for line in stream:
                        chunk = requestor._interpret_response_line(
                            line, response.status_code, response.headers, stream=True
                        )
                        yield state.project(chunk.data)
                yield state.finish()

    yield OwnedSeekrFlow(**common, client=client, model_name=parameters["model"], streaming=True)


async def discover(parameters: dict[str, Any], http: Any) -> Any:
    clients.verify_client_versions("chatseekrflow")
    types = importlib.import_module("seekrai.types")
    response = await http.get(parameters["base_url"].rstrip("/") + "/flow/pt-models")
    response.raise_for_status()
    raw = response.json()
    if not isinstance(raw, dict) or not isinstance(raw.get("data"), list):
        raise ValueError("The native model list must contain a data array.")
    listing = types.ModelList.model_validate(raw)
    for item in listing.data:
        yield {"name": item.id, "display_name": item.name}
