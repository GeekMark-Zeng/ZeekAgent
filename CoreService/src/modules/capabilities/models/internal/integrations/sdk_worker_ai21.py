"""Adapt the native AI21 Studio SDK without flattening model input or stream data."""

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
def ai21_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    sync_http: Any,
    async_http: Any,
    timeout: float,
) -> Any:
    clients.verify_client_versions("chatai21")
    sdk = importlib.import_module("ai21")
    native = importlib.import_module("langchain_ai21.chat.chat_adapter")
    messages = importlib.import_module("langchain_core.messages")
    base = importlib.import_module("ai21.models.ai21_base_model").AI21BaseModel
    pydantic = importlib.import_module("pydantic")
    stream_module: Any = importlib.import_module(
        "ai21.clients.studio.resources.chat.chat_completions"
    )
    original_chunk = stream_module.ChatCompletionChunk
    stream_module.ChatCompletionChunk = pydantic.create_model(
        "ObservedChunk", __base__=original_chunk, usage=(dict[str, Any] | None, None)
    )
    endpoint = parameters.pop("base_url")
    effort = parameters.pop("reasoning_effort", None)

    class InputAdapter(native.JambaChatCompletionsAdapter):  # type: ignore[misc,name-defined]
        def convert_messages(self, values: Any) -> Any:
            return {
                "messages": [base(**value) for value in messages.convert_to_openai_messages(values)]
            }

    class OwnedAI21(model_class):  # type: ignore[misc]
        @pydantic.model_validator(mode="after")  # type: ignore[untyped-decorator]
        def validate_environment(self) -> Any:
            self._chat_adapter = InputAdapter()
            return self

        def _stream(
            self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            kwargs = {key: value for key, value in kwargs.items() if not key.startswith("ls_")}
            params = dict(self._build_params_for_request(messages, stop=stop, **kwargs))
            if "stop_sequences" in params:
                params["stop"] = params.pop("stop_sequences")
            if effort is not None:
                params["reasoning_effort"] = effort
            state = projection.SyncChatProjection()
            with self.client.chat.completions.create(stream=True, **params) as stream:
                for chunk in stream:
                    yield state.project(chunk.model_dump())
            yield state.finish()

    options = {
        "api_key": "zeek-managed-credential",
        "api_host": endpoint,
        "timeout_sec": timeout,
        "num_retries": 1,
        "via": "langchain",
    }
    try:
        yield OwnedAI21(
            **parameters,
            **common,
            api_key="zeek-managed-credential",
            api_host=endpoint,
            client=sdk.AI21Client(**options, http_client=sync_http),
            async_client=sdk.AsyncAI21Client(**options, http_client=async_http),
            streaming=True,
            timeout_sec=timeout,
            num_retries=1,
        )
    finally:
        stream_module.ChatCompletionChunk = original_chunk
