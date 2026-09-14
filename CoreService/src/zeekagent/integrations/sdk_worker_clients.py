"""Owned client construction for SDKs with distinct transport and request contracts."""

import importlib
import inspect
from contextlib import asynccontextmanager, contextmanager
from math import ceil
from types import GenericAlias, SimpleNamespace
from typing import Any, Literal

content = importlib.import_module(
    "zeekagent.integrations.sdk_worker_content" if __package__ else "sdk_worker_content"
)


class ObservedCompletions:
    """Observe public native chunks and map only audited request extension fields."""

    def __init__(self, resource: Any) -> None:
        self.resource = resource
        self.reasoning: str | None = None
        self.usage_records: list[dict[str, Any]] = []

    async def create(self, **parameters: Any) -> Any:
        stream = await self.resource.create(**parameters)
        return self.observe(stream) if parameters.get("stream") else stream

    async def completions(self, **parameters: Any) -> Any:
        parameters = {key: value for key, value in parameters.items() if not key.startswith("ls_")}
        options = dict(parameters.get("request_options") or {})
        options["max_retries"] = 0
        if "response_format" in parameters:
            options["additional_body_parameters"] = {
                **options.get("additional_body_parameters", {}),
                "response_format": parameters.pop("response_format"),
            }
        parameters["request_options"] = options
        stream = await self.resource.completions(**parameters)
        return self.observe(stream) if parameters.get("stream") else stream

    async def observe(self, stream: Any) -> Any:
        try:
            async for chunk in stream:
                value = chunk if isinstance(chunk, dict) else chunk.model_dump()
                choices = value.get("choices") or []
                delta = (choices[0].get("delta") or {}) if choices else {}
                self.reasoning = delta.get("reasoning") or delta.get("reasoning_content")
                if value.get("usage") is not None:
                    usage = value["usage"]
                    # Two distinct records suffice to prove ambiguity without buffering the stream.
                    if len(self.usage_records) < 2 and usage not in self.usage_records:
                        self.usage_records.append(usage)
                    chunk = (
                        {**chunk, "usage": None}
                        if isinstance(chunk, dict)
                        else chunk.model_copy(update={"usage": None})
                    )
                yield chunk
        finally:
            close = getattr(stream, "aclose", None) or getattr(stream, "close", None)
            if close is not None:
                result = close()
                if inspect.isawaitable(result):
                    await result


def observed_model(model_class: Any, observer: ObservedCompletions) -> Any:
    class ObservedModel(model_class):  # type: ignore[misc]
        async def _astream(self, *args: Any, **kwargs: Any) -> Any:
            identity: dict[str, Any] = {}
            async for result in super()._astream(*args, **kwargs):
                metadata = dict(result.message.response_metadata)
                for key in (
                    "model_name",
                    "model",
                    "id",
                    "created",
                    "object",
                    "model_provider",
                    "system_fingerprint",
                ):
                    if key not in metadata or metadata[key] is None:
                        continue
                    if key in identity:
                        if metadata[key] != identity[key]:
                            raise ValueError("The SDK stream identity changed during generation.")
                        metadata.pop(key)
                    else:
                        identity[key] = metadata[key]
                result.message = result.message.model_copy(update={"response_metadata": metadata})
                reasoning = observer.reasoning
                if isinstance(reasoning, str) and reasoning:
                    result = content.prepend_reasoning(result, reasoning)
                yield result
            if observer.usage_records:
                usage = observer.usage_records[0]
                fields = ("prompt_tokens", "completion_tokens", "total_tokens")
                complete = len(observer.usage_records) == 1 and all(
                    type(usage.get(key)) is int and usage[key] >= 0 for key in fields
                )
                messages = importlib.import_module("langchain_core.messages")
                outputs = importlib.import_module("langchain_core.outputs")
                yield outputs.ChatGenerationChunk(
                    message=messages.AIMessageChunk(
                        content="",
                        usage_metadata={
                            "input_tokens": usage["prompt_tokens"],
                            "output_tokens": usage["completion_tokens"],
                            "total_tokens": usage["total_tokens"],
                        }
                        if complete
                        else None,
                        response_metadata={
                            "raw_usage": usage
                            if len(observer.usage_records) == 1
                            else observer.usage_records
                        },
                    )
                )

    return ObservedModel


@contextmanager
def compatible_chunks(identifier: str) -> Any:
    """Extend audited native Pydantic types while retaining the SDK SSE parser."""
    create = importlib.import_module("pydantic").create_model
    module: Any
    if identifier == "apertis":
        native = importlib.import_module("apertis.types.chat")
        function = create(
            "StreamFunction",
            __base__=native.Function,
            name=(str | None, None),
            arguments=(str | None, None),
        )
        call = create(
            "StreamToolCall",
            __base__=native.ToolCall,
            id=(str | None, None),
            type=(Literal["function"] | None, None),
            function=(function | None, None),
            index=(int, 0),
        )
        delta = create(
            "StreamDelta",
            __base__=native.ChatCompletionDelta,
            tool_calls=(GenericAlias(list, call) | None, None),
            reasoning=(str | None, None),
            reasoning_content=(str | None, None),
        )
        choice = create(
            "StreamChoice", __base__=native.ChatCompletionChunkChoice, delta=(delta, ...)
        )
        extended = create(
            "StreamChunk",
            __base__=native.ChatCompletionChunk,
            choices=(GenericAlias(list, choice), ...),
        )
        module = importlib.import_module("apertis._streaming")
    else:
        module = importlib.import_module("sarvamai.chat.raw_client")
        extended = create(
            "StreamChunk",
            __base__=module.ChatCompletionChunk,
            usage=(dict[str, Any] | None, None),
        )
    original = module.ChatCompletionChunk
    module.ChatCompletionChunk = extended
    try:
        yield
    finally:
        module.ChatCompletionChunk = original


def verify_client_versions(identifier: str) -> None:
    catalog = importlib.import_module("zeekagent.sdk_catalog" if __package__ else "sdk_catalog")
    if identifier not in catalog.SDK_PINNED_DEPENDENCIES:
        return
    versions = {
        catalog.SDK_ADAPTERS[identifier][0]: catalog.SDK_PINNED_VERSIONS[identifier],
        **catalog.SDK_PINNED_DEPENDENCIES[identifier],
    }
    metadata = importlib.import_module("importlib.metadata")
    if any(metadata.version(package) != version for package, version in versions.items()):
        raise ValueError("This transport adapter requires the audited SDK versions.")


@asynccontextmanager
async def native_clients_model(
    identifier: str,
    model_class: Any,
    parameters: dict[str, Any],
    common: dict[str, Any],
    async_http: Any,
    sync_http: Any,
    timeout_seconds: float,
) -> Any:
    verify_client_versions(identifier)
    arguments = {
        "api_key": "zeek-managed-credential",
        "base_url": parameters["base_url"],
        "timeout": timeout_seconds,
        "max_retries": 0,
    }
    if identifier == "chatsarvam":
        sdk = importlib.import_module("sarvamai")
        environment = importlib.import_module("sarvamai.environment").SarvamAIEnvironment(
            base=parameters["base_url"],
            creative=parameters["base_url"],
            production=parameters["base_url"],
        )
        arguments = {
            "api_subscription_key": "zeek-managed-credential",
            "environment": environment,
            "timeout": timeout_seconds,
            "follow_redirects": False,
        }
        async_sdk = sdk.AsyncSarvamAI(**arguments, httpx_client=async_http)
        observer = ObservedCompletions(async_sdk.chat)
        model = observed_model(model_class, observer)(
            **parameters,
            **common,
            api_key="zeek-managed-credential",
            client=sdk.SarvamAI(**arguments, httpx_client=sync_http),
            async_client=SimpleNamespace(chat=observer),
            max_retries=0,
            model_kwargs={
                "request_options": {"max_retries": 0, "timeout_in_seconds": ceil(timeout_seconds)}
            },
        )
        with compatible_chunks(identifier):
            yield model
        return
    if identifier == "apertis":
        sdk = importlib.import_module("apertis")

        async def raise_status(response: Any) -> None:
            if response.status_code >= 400:
                await response.aclose()
                raise sdk.APIError(
                    "The provider request failed.",
                    status_code=response.status_code,
                    response=response,
                )

        async_http.event_hooks["response"].append(raise_status)
        async with sdk.AsyncApertis(**arguments) as async_sdk:
            with sdk.Apertis(**arguments) as sync_sdk, compatible_chunks(identifier):
                # The audited client exposes no transport parameter; replace before any I/O.
                await async_sdk._client._client.aclose()
                sync_sdk._client._client.close()
                async_sdk._client._client = async_http
                sync_sdk._client._client = sync_http
                observer = ObservedCompletions(async_sdk.chat.completions)
                yield observed_model(model_class, observer)(
                    **parameters,
                    **common,
                    api_key="zeek-managed-credential",
                    client=sync_sdk,
                    async_client=SimpleNamespace(chat=SimpleNamespace(completions=observer)),
                    timeout=timeout_seconds,
                    max_retries=0,
                    stream_options={"include_usage": True},
                )
        return
    sdk = importlib.import_module("openai")
    async with sdk.AsyncOpenAI(**arguments, http_client=async_http) as async_sdk:
        with sdk.OpenAI(**arguments, http_client=sync_http) as sync_sdk:
            observer = ObservedCompletions(async_sdk.chat.completions)
            yield observed_model(model_class, observer)(
                **parameters,
                **common,
                api_key="zeek-managed-credential",
                client=sync_sdk,
                async_client=SimpleNamespace(chat=SimpleNamespace(completions=observer)),
                timeout=timeout_seconds,
                max_retries=0,
                system_tools=[],
                stream_options={"include_usage": True},
            )
