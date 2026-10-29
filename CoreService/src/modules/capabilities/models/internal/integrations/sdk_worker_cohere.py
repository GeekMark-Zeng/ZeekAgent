"""Construct a native Cohere V2 model and reuse its request, tool, and transport APIs."""

import importlib
from contextlib import asynccontextmanager
from typing import Any

clients = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
    if __package__
    else "sdk_worker_clients"
)
projection = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_cohere_stream"
    if __package__
    else "sdk_worker_cohere_stream"
)


def owned_cohere(model_class: Any, sync_client: Any, async_client: Any, options: Any) -> Any:
    pydantic = importlib.import_module("pydantic")
    native = importlib.import_module("langchain_cohere.chat_models")
    sdk = importlib.import_module("cohere")
    convert_tool = importlib.import_module(
        "langchain_core.utils.function_calling"
    ).convert_to_openai_tool
    outputs = importlib.import_module("langchain_core.outputs")

    class OwnedCohere(model_class):  # type: ignore[misc]
        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            formatted = []
            for tool in tools:
                function = convert_tool(tool)["function"]
                formatted.append(
                    sdk.ToolV2(
                        type="function",
                        function=sdk.ToolV2Function(
                            name=function["name"],
                            description=function.get("description", function["name"]),
                            parameters=function["parameters"],
                        ),
                    )
                )
            choice = kwargs.pop("tool_choice", None)
            if choice is not None and not isinstance(choice, str):
                raise ValueError("Cohere does not support this forced tool selection.")
            if choice in {"required", "any", "REQUIRED"}:
                kwargs["tool_choice"] = "REQUIRED"
            elif choice in {"none", "NONE"}:
                kwargs["tool_choice"] = "NONE"
            elif choice not in {None, "auto"}:
                raise ValueError("Cohere does not support this forced tool selection.")
            return self.bind(tools=formatted, **kwargs)

        @pydantic.model_validator(mode="after")  # type: ignore[untyped-decorator]
        def validate_environment(self) -> Any:
            self.client, self.async_client = sync_client, async_client
            return self

        async def _astream(
            self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            kwargs = {key: value for key, value in kwargs.items() if not key.startswith("ls_")}
            request = native.get_cohere_chat_request_v2(
                messages,
                stop_sequences=stop,
                **self._default_params,
                **options,
                **kwargs,
                request_options={"max_retries": 0},
            )
            for source, target in zip(messages, request["messages"], strict=True):
                if source.type == "ai" and source.tool_calls:
                    target.tool_plan = source.additional_kwargs.get("tool_plan") or (
                        source.content
                        if isinstance(source.content, str) and source.content
                        else None
                    )
            state = projection.CohereProjection()
            stream = self.async_client.v2.chat_stream(**request)
            try:
                async for event in stream:
                    message = state.project(event)
                    if message is not None:
                        yield outputs.ChatGenerationChunk(message=message)
                if not state.ended:
                    raise ValueError("The Cohere stream ended without its terminal event.")
            finally:
                await stream.aclose()

    return OwnedCohere


@asynccontextmanager
async def cohere_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    async_http: Any,
    sync_http: Any,
    timeout_seconds: float,
) -> Any:
    clients.verify_client_versions("chatcohere")
    sdk = importlib.import_module("cohere")
    options = {"max_tokens": parameters.pop("max_tokens")}
    effort = parameters.pop("reasoning_effort", None)
    if effort is not None:
        if effort not in {"none", "enabled"}:
            error = importlib.import_module("langchain_core.exceptions").ModelInvalidRequestError
            raise error("Cohere supports reasoning_effort 'none' or 'enabled', not effort levels.")
        options["thinking"] = {"type": "disabled" if effort == "none" else "enabled"}
    arguments = {
        "api_key": "zeek-managed-credential",
        "base_url": parameters["base_url"],
        "timeout": timeout_seconds,
        "client_name": "zeekagent",
    }
    async with sdk.AsyncClient(**arguments, httpx_client=async_http) as async_client:
        with sdk.Client(**arguments, httpx_client=sync_http) as sync_client:
            yield owned_cohere(model_class, sync_client, async_client, options)(
                **parameters,
                **common,
                cohere_api_key="zeek-managed-credential",
                streaming=True,
                timeout_seconds=timeout_seconds,
            )


async def discover(parameters: dict[str, Any], http: Any) -> Any:
    sdk = importlib.import_module("cohere")
    async with sdk.AsyncClient(
        api_key="zeek-managed-credential",
        base_url=parameters["base_url"],
        timeout=parameters["timeout"],
        httpx_client=http,
    ) as client:
        cursor = None
        seen = set()
        while True:
            page = await client.models.list(
                endpoint="chat",
                page_size=100,
                page_token=cursor,
                request_options={"max_retries": 0},
            )
            for model in page.models:
                yield {"name": model.name}
            cursor = page.next_page_token
            if not cursor:
                return
            if cursor in seen:
                raise ValueError("The Cohere model listing repeated its cursor.")
            seen.add(cursor)
