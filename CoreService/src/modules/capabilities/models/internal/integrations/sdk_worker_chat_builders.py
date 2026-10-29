"""Preserve audited native request builders with an owned OpenAI stream client."""

import importlib
from contextlib import asynccontextmanager
from math import ceil
from types import SimpleNamespace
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
chunks = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_pipeshift"
    if __package__
    else "sdk_worker_pipeshift"
)


@asynccontextmanager
async def chat_builder_model(
    integration_id: str,
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    async_http: Any,
    timeout_seconds: float,
) -> Any:
    clients.verify_client_versions(integration_id)
    sdk = importlib.import_module("openai")
    pydantic = importlib.import_module("pydantic")
    messages = importlib.import_module("langchain_core.messages")
    convert_tool = importlib.import_module(
        "langchain_core.utils.function_calling"
    ).convert_to_openai_tool
    endpoint = parameters.pop("base_url")
    effort = parameters.pop("reasoning_effort", None)
    if integration_id == "chatkserve":
        endpoint = endpoint.rstrip("/") + "/v1"
        parameters["model_name"] = parameters.pop("model")
        parameters["protocol"] = "openai"
    async with sdk.AsyncOpenAI(
        api_key="zeek-managed-credential",
        base_url=endpoint,
        http_client=async_http,
        max_retries=0,
        timeout=timeout_seconds,
    ) as client:

        class OwnedChat(model_class):  # type: ignore[misc]
            @pydantic.model_validator(mode="after")  # type: ignore[untyped-decorator]
            def validate_environment(self) -> Any:
                if integration_id == "chatparallel":
                    self._async_client = client
                return self

            def bind_tools(self, tools: Any, *, strict: Any = None, **kwargs: Any) -> Any:
                return self.bind(
                    tools=[convert_tool(tool, strict=strict) for tool in tools], **kwargs
                )

            async def _astream(
                self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
            ) -> Any:
                extra = {key: value for key, value in kwargs.items() if not key.startswith("ls_")}
                if effort is not None:
                    extra["reasoning_effort"] = effort
                extra["stream_options"] = {"include_usage": True}
                if integration_id == "chatparallel":
                    params = self._build_create_kwargs(
                        messages.convert_to_openai_messages(values), stop, stream=True, extra=extra
                    )
                elif integration_id == "chatdatabricks":
                    params = self._prepare_inputs(values, stop, stream=True, **extra)
                elif integration_id == "chatdiffbot":
                    native = importlib.import_module("diffbot.ask")
                    _, params = native._build_payload(
                        SimpleNamespace(token="zeek-managed-credential"),
                        messages.convert_to_openai_messages(values),
                    )
                    params.update(
                        model=parameters["model"], max_tokens=parameters["max_tokens"], **extra
                    )
                    if stop is not None:
                        params["stop"] = stop
                elif integration_id == "chatpredictionguard":
                    params = {
                        key: value
                        for key, value in self._get_parameters(**extra).items()
                        if value is not None
                    }
                    params.update(
                        model=self.model,
                        messages=messages.convert_to_openai_messages(values),
                        stream=True,
                    )
                    params["max_completion_tokens"] = params.pop("max_tokens")
                    custom = {
                        key: params.pop(key)
                        for key in ("top_k", "input", "output")
                        if key in params
                    }
                    if custom:
                        params["extra_body"] = custom
                    if stop is not None:
                        params["stop"] = stop
                else:
                    native = importlib.import_module("langchain_kserve._openai_compat")
                    params = native.build_chat_request(
                        model_name=self.model_name,
                        messages=values,
                        temperature=self.temperature,
                        max_tokens=self.max_tokens,
                        top_p=self.top_p,
                        stop=stop,
                        stream=True,
                        extra_kwargs=extra,
                    )
                state = projection.SyncChatProjection()
                with chunks.raw_usage_chunks():
                    async with await client.chat.completions.create(**params) as stream:
                        async for chunk in stream:
                            value = chunk.model_dump()
                            item = state.project(value)
                            for key in ("basis", "interaction_id", "custom_outputs"):
                                if value.get(key) is not None:
                                    item.message.response_metadata[key] = value[key]
                            yield item
                yield state.finish()

        constructor = (
            {"predictionguard_api_key": "zeek-managed-credential"}
            if integration_id == "chatpredictionguard"
            else {
                "api_key": "zeek-managed-credential",
                "base_url": endpoint,
                "timeout": ceil(timeout_seconds),
                "max_retries": 0,
            }
        )
        yield OwnedChat(**parameters, **common, **constructor)
