"""Keep native Workers AI REST calls on the configured account and chat protocol."""

import importlib
from contextlib import contextmanager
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


@contextmanager
def cloudflare_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    async_http: Any,
    sync_http: Any,
    timeout: float,
) -> Any:
    clients.verify_client_versions("chatcloudflareworkersai")
    messages = importlib.import_module("langchain_core.messages")
    convert_tool = importlib.import_module(
        "langchain_core.utils.function_calling"
    ).convert_to_openai_tool
    async_http.base_url = parameters["base_url"]
    sync_http.base_url = parameters["base_url"]
    effort = parameters.pop("reasoning_effort", None)
    state = projection.SyncChatProjection()

    class OwnedCloudflare(model_class):  # type: ignore[misc]
        def _create_message_dicts(self, values: Any, stop: Any) -> Any:
            params = dict(self._default_params)
            if stop is not None:
                params["stop"] = stop
            return messages.convert_to_openai_messages(values), params

        def _translate_params_for_model(self, params: Any) -> Any:
            # The explicit OpenAI-compatible route must preserve the declared profile.
            return {key: value for key, value in params.items() if not key.startswith("ls_")}

        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            return self.bind(tools=[convert_tool(tool) for tool in tools], **kwargs)

        def _create_openai_stream_chunk(self, chunk: Any, **kwargs: Any) -> Any:
            return state.project(chunk)

        async def _astream(self, *args: Any, **kwargs: Any) -> Any:
            async for chunk in super()._astream(*args, **kwargs):
                yield chunk
            yield state.finish()

    yield OwnedCloudflare(
        **parameters,
        **common,
        api_token="zeek-managed-credential",
        client=sync_http,
        async_client=async_http,
        endpoint_format="openai_compatible",
        binding=None,
        ai_gateway=None,
        session_id=None,
        max_retries=0,
        timeout=timeout,
        streaming=True,
        model_kwargs={"reasoning_effort": effort} if effort is not None else {},
    )
