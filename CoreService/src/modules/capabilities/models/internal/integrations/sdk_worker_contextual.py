"""Owned Contextual Generate requests with complete conversation and system context."""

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
async def contextual_model(
    model_class: Any, parameters: dict[str, Any], common: Any, http: Any, timeout_seconds: float
) -> Any:
    clients.verify_client_versions("chatcontextual")
    sdk = importlib.import_module("contextual")
    pydantic = importlib.import_module("pydantic")
    messages = importlib.import_module("langchain_core.messages")
    convert_tool = importlib.import_module(
        "langchain_core.utils.function_calling"
    ).convert_to_openai_tool
    async with sdk.AsyncContextualAI(
        api_key="zeek-managed-credential",
        base_url=parameters["base_url"],
        http_client=http,
        max_retries=0,
        timeout=timeout_seconds,
    ) as client:

        class OwnedContextual(model_class):  # type: ignore[misc]
            @pydantic.model_validator(mode="after")  # type: ignore[untyped-decorator]
            def validate_environment(self) -> Any:
                self.client = client
                return self

            def bind_tools(self, tools: Any, *, strict: Any = None, **kwargs: Any) -> Any:
                return self.bind(
                    tools=[convert_tool(tool, strict=strict) for tool in tools], **kwargs
                )

            def _convert_langchain_to_contextual(self, message: Any) -> Any:
                if message.type == "tool" or message.type == "ai" and message.tool_calls:
                    return messages.convert_to_openai_messages([message])[0]
                value = super()._convert_langchain_to_contextual(message)
                content = value["content"]
                if isinstance(content, list) and all(
                    isinstance(part, dict) and part.get("type") == "text" for part in content
                ):
                    value["content"] = "".join(part["text"] for part in content)
                return value

            async def _astream(
                self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
            ) -> Any:
                system = [value for value in values if value.type == "system"]
                ordinary = [value for value in values if value.type != "system"]
                prompts = [
                    self._convert_langchain_to_contextual(value)["content"] for value in system
                ]
                if any(not isinstance(value, str) for value in prompts):
                    raise ValueError("Contextual system instructions must contain text.")
                converted, knowledge, _, avoid = self._get_contextual_params(ordinary)
                extra = {key: value for key, value in kwargs.items() if not key.startswith("ls_")}
                if parameters.get("reasoning_effort") is not None:
                    extra["reasoning_effort"] = parameters["reasoning_effort"]
                if stop is not None:
                    extra["stop"] = stop
                # Preserve user-declared extensions without guessing endpoint support.
                response = await client.generate.create(
                    messages=converted,
                    knowledge=knowledge,
                    model=self.model_name,
                    system_prompt="\n\n".join(prompts),
                    avoid_commentary=avoid,
                    max_new_tokens=self.max_new_tokens,
                    temperature=self.temperature,
                    top_p=self.top_p,
                    extra_body=extra,
                )
                raw = response.to_dict()
                if not isinstance(raw.get("response"), str) or raw.get("error") is not None:
                    raise ValueError("Contextual Generate must return a string response.")
                delta = {"role": "assistant", "content": raw["response"]}
                for key in ("reasoning", "reasoning_content", "tool_calls"):
                    if raw.get(key) is not None:
                        delta[key] = raw[key]
                if "tool_calls" in delta:
                    delta["tool_calls"] = [
                        dict(call, index=index) for index, call in enumerate(delta["tool_calls"])
                    ]
                state = projection.SyncChatProjection()
                yield state.project({**raw, "choices": [{"delta": delta}]})
                yield state.finish()

        yield OwnedContextual(
            **common,
            model=parameters["model"],
            base_url=parameters["base_url"],
            api_key="zeek-managed-credential",
            max_new_tokens=parameters["max_tokens"],
        )
