"""Writer's native client with owned transport and capability-based input projection."""

import importlib
import json
from contextlib import asynccontextmanager
from typing import Any

clients = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
    if __package__
    else "sdk_worker_clients"
)


class WriterChat(clients.ObservedCompletions):  # type: ignore[misc,name-defined]
    async def chat(self, **parameters: Any) -> Any:
        parameters = {
            key: value
            for key, value in parameters.items()
            if key != "strict" and not key.startswith("ls_")
        }
        stream = await self.resource.chat(**parameters)
        return self.observe(stream) if parameters.get("stream") else stream

    async def observe(self, stream: Any) -> Any:
        async for chunk in super().observe(stream):
            # Writer's integration expects the role in every delta, unlike its wire protocol.
            for choice in chunk.choices:
                if choice.delta.role is None:
                    choice.delta.role = "assistant"
            yield chunk


def writer_inputs(model_class: Any) -> Any:
    native = importlib.import_module("langchain_writer.chat_models")

    class WriterInputs(model_class):  # type: ignore[misc]
        def _convert_messages_to_dicts(self, messages: Any, stop: Any = None) -> Any:
            role_messages = [message.model_copy(update={"content": ""}) for message in messages]
            converted, parameters = super()._convert_messages_to_dicts(role_messages, stop)
            for message, item in zip(messages, converted, strict=True):
                # The core has already validated actual model/image capabilities.
                item["content"] = native.format_content_for_vision(message.content)
                calls = getattr(message, "tool_calls", None)
                if calls:
                    argument = "parameters" if self.model_name == "palmyra-x5" else "arguments"
                    for call, encoded in zip(calls, item["tool_calls"], strict=True):
                        encoded["function"][argument] = json.dumps(call["args"], ensure_ascii=False)
            return converted, parameters

    return WriterInputs


@asynccontextmanager
async def writer_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    async_http: Any,
    sync_http: Any,
    timeout_seconds: float,
) -> Any:
    clients.verify_client_versions("chatwriter")
    sdk = importlib.import_module("writerai")
    arguments = {
        "api_key": "zeek-managed-credential",
        "base_url": parameters["base_url"],
        "timeout": timeout_seconds,
        "max_retries": 0,
    }
    options = {}
    effort = parameters.pop("reasoning_effort", None)
    if effort is not None:
        options["extra_body"] = {"reasoning_effort": effort}
    async with sdk.AsyncWriter(**arguments, http_client=async_http) as async_sdk:
        with sdk.Writer(**arguments, http_client=sync_http) as sync_sdk:
            observer = WriterChat(async_sdk.chat)
            async_sdk.chat = observer
            yield clients.observed_model(writer_inputs(model_class), observer)(
                **parameters,
                **common,
                api_key="zeek-managed-credential",
                client=sync_sdk,
                async_client=async_sdk,
                timeout=timeout_seconds,
                # Native model validation requires >0; the injected clients own retry policy.
                max_retries=1,
                model_kwargs=options,
            )
