"""Preserve Abso's native messages and explicit router targets with owned HTTP."""

import importlib
from contextlib import asynccontextmanager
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
async def abso_model(model_class: Any, parameters: dict[str, Any], common: Any, http: Any) -> Any:
    clients.verify_client_versions("chatabso")
    native = importlib.import_module("langchain_abso.chat_models")
    convert_tool = importlib.import_module(
        "langchain_core.utils.function_calling"
    ).convert_to_openai_tool
    endpoint = parameters.pop("base_url").rstrip("/") + "/chat/completions"
    routing = parameters.pop("abso")
    parameters.pop("model")

    class OwnedAbso(model_class):  # type: ignore[misc]
        def bind_tools(self, tools: Any, *, strict: Any = None, **kwargs: Any) -> Any:
            return self.bind(tools=[convert_tool(tool, strict=strict) for tool in tools], **kwargs)

        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            payload = {
                **{key: value for key, value in kwargs.items() if not key.startswith("ls_")},
                "messages": [native._convert_message_to_dict(value) for value in values],
                "fastModel": self.fast_model,
                "slowModel": self.slow_model,
                "max_tokens": self.max_tokens,
                "stream": False,
            }
            if self.reasoning_effort is not None:
                payload["reasoning_effort"] = self.reasoning_effort
            if stop is not None:
                payload["stop"] = stop
            response = await http.post(endpoint, json=payload)
            response.raise_for_status()
            raw = response.json()
            if not isinstance(raw, dict) or not isinstance(raw.get("choices"), list):
                raise ValueError("The Abso router must return a chat completion object.")
            choices = raw["choices"]
            if len(choices) != 1 or not isinstance(choices[0].get("message"), dict):
                raise ValueError("The Abso router must return exactly one assistant message.")
            value = dict(choices[0]["message"])
            if value.get("role") != "assistant":
                raise ValueError("The Abso router returned a non-assistant message.")
            calls = value.get("tool_calls", [])
            if not isinstance(calls, list):
                raise ValueError("The Abso router returned invalid tool calls.")
            if calls:
                value["tool_calls"] = [dict(call, index=index) for index, call in enumerate(calls)]
            state = projection.SyncChatProjection()
            yield state.project({**raw, "choices": [{**choices[0], "delta": value}]})
            yield state.finish()

    yield OwnedAbso(**parameters, **common, **routing, api_key="zeek-managed-credential")
