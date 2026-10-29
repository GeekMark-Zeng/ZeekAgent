"""Native Kinetica SQLAssist messages over an explicitly owned JSON endpoint."""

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
async def kinetica_model(
    model_class: Any, parameters: dict[str, Any], common: Any, http: Any
) -> Any:
    clients.verify_client_versions("chatkinetica")
    pydantic = importlib.import_module("pydantic")
    messages = importlib.import_module("langchain_core.messages")
    convert_tool = importlib.import_module(
        "langchain_core.utils.function_calling"
    ).convert_to_openai_tool
    endpoint = parameters["base_url"].rstrip("/") + "/chat/completions"

    class OwnedKinetica(model_class):  # type: ignore[misc]
        @pydantic.model_validator(mode="after")  # type: ignore[untyped-decorator]
        def validate_environment(self) -> Any:
            return self

        @property
        def _identifying_params(self) -> Any:
            return {"model_name": parameters["model"]}

        def bind_tools(self, tools: Any, *, strict: Any = None, **kwargs: Any) -> Any:
            return self.bind(tools=[convert_tool(tool, strict=strict) for tool in tools], **kwargs)

        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            converted = []
            for value in values:
                if value.type == "tool" or value.type == "ai" and value.tool_calls:
                    item = messages.convert_to_openai_messages([value])[0]
                else:
                    item = self._convert_message_to_dict(value)
                    content = item["content"]
                    if isinstance(content, list) and all(
                        isinstance(part, dict) and part.get("type") == "text" for part in content
                    ):
                        item["content"] = "".join(part["text"] for part in content)
                converted.append(item)
            payload = {
                **{key: value for key, value in kwargs.items() if not key.startswith("ls_")},
                "messages": converted,
                "model": parameters["model"],
                "max_tokens": parameters["max_tokens"],
            }
            if stop is not None:
                payload["stop"] = stop
            if parameters.get("reasoning_effort") is not None:
                payload["reasoning_effort"] = parameters["reasoning_effort"]
            response = await http.post(endpoint, json=payload)
            response.raise_for_status()
            raw = response.json()
            # Preserve both native response envelopes without requiring fabricated usage.
            for _ in range(2):
                if not isinstance(raw, dict) or raw.get("status") != "OK":
                    raise ValueError("Kinetica SQL generation failed.")
                raw = raw.get("data")
            if not isinstance(raw, dict) or raw.get("error") is not None:
                raise ValueError("Kinetica returned an invalid completion.")
            choices = raw.get("choices")
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError("Kinetica must return exactly one completion.")
            delta = choices[0].get("message")
            if not isinstance(delta, dict) or delta.get("role") != "assistant":
                raise ValueError("Kinetica must return an assistant completion.")
            if "tool_calls" in delta:
                delta["tool_calls"] = [
                    dict(call, index=index) for index, call in enumerate(delta["tool_calls"])
                ]
            state = projection.SyncChatProjection()
            chunk = state.project({**raw, "choices": [{**choices[0], "delta": delta}]})
            if isinstance(raw.get("model"), str):
                chunk.message.response_metadata["model_name"] = raw["model"]
            yield chunk
            yield state.finish()

    yield OwnedKinetica(**common, kdbc=None)
