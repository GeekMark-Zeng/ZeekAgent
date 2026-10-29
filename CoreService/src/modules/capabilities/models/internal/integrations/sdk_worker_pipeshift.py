"""Complete Pipeshift's native synchronous request path using owned SDK clients."""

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
def raw_usage_chunks() -> Any:
    module: Any = importlib.import_module("openai.resources.chat.completions.completions")
    original = module.ChatCompletionChunk
    create_model = importlib.import_module("pydantic").create_model
    module.ChatCompletionChunk = create_model(
        "ObservedChunk", __base__=original, usage=(dict[str, Any] | None, None)
    )
    try:
        yield
    finally:
        module.ChatCompletionChunk = original


@contextmanager
def pipeshift_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    sync_http: Any,
    timeout: float,
) -> Any:
    clients.verify_client_versions("chatpipeshift")
    sdk = importlib.import_module("openai")
    pydantic = importlib.import_module("pydantic")
    messages = importlib.import_module("langchain_core.messages")
    convert_tool = importlib.import_module(
        "langchain_core.utils.function_calling"
    ).convert_to_openai_tool
    endpoint = parameters.pop("base_url")
    effort = parameters.pop("reasoning_effort", None)
    with (
        raw_usage_chunks(),
        sdk.OpenAI(
            api_key="zeek-managed-credential",
            base_url=endpoint,
            timeout=timeout,
            max_retries=0,
            http_client=sync_http,
        ) as client,
    ):

        class OwnedPipeshift(model_class):  # type: ignore[misc]
            @pydantic.model_validator(mode="after")  # type: ignore[untyped-decorator]
            def validate_environment(self) -> Any:
                self.client = client
                return self

            def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
                return self.bind(tools=[convert_tool(tool) for tool in tools], **kwargs)

            def _convert_message_to_dict(self, message: Any) -> Any:
                return messages.convert_to_openai_messages([message])[0]

            def _stream(
                self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
            ) -> Any:
                values, params = self._create_message_dicts(messages, stop)
                params.update(kwargs)
                params = {
                    key: value
                    for key, value in params.items()
                    if key not in {"api_key", "api_base", "request_timeout", "stream"}
                    and not key.startswith("ls_")
                }
                if effort is not None:
                    params["reasoning_effort"] = effort
                params["stream_options"] = {"include_usage": True}
                state = projection.SyncChatProjection()
                with self.client.chat.completions.create(
                    messages=values, stream=True, **params
                ) as stream:
                    for chunk in stream:
                        yield state.project(chunk.model_dump())
                yield state.finish()

        yield OwnedPipeshift(
            **parameters,
            **common,
            api_key="zeek-managed-credential",
            timeout=timeout,
            max_retries=0,
            streaming=True,
        )
