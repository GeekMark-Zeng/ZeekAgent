"""Pinned NVIDIA model construction and HTTP transport; native SDK parsing is retained."""

import asyncio
import importlib
import os
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import Any, NoReturn

MAX_LINE_BYTES = 4 * 1024 * 1024


class NvidiaHTTPError(RuntimeError):
    def __init__(self, status: int) -> None:
        super().__init__("The NVIDIA endpoint rejected the request.")
        self.status_code = status


class NvidiaResponse:
    """Expose the response operations used by the pinned native async stream client."""

    def __init__(self, response: Any) -> None:
        self.response = response
        self.status = response.status_code
        self.headers = response.headers
        self.content = self
        self.chunks = response.aiter_bytes().__aiter__()
        self.buffer = bytearray()
        self.ended = False

    async def readline(self) -> bytes:
        while True:
            offset = self.buffer.find(b"\n")
            length = offset + 1 if offset >= 0 else len(self.buffer)
            if length > MAX_LINE_BYTES:
                raise ValueError("The NVIDIA response line exceeds its limit.")
            if offset >= 0:
                line = bytes(self.buffer[:length])
                del self.buffer[:length]
                return line
            if self.ended:
                line = bytes(self.buffer)
                self.buffer.clear()
                return line
            try:
                self.buffer.extend(await anext(self.chunks))
            except StopAsyncIteration:
                self.ended = True


class NvidiaSession:
    """Borrow the owner's HTTPX client without letting the SDK open aiohttp sockets."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.responses: list[Any] = []

    async def post(self, url: str, *, headers: dict[str, str], json: Any) -> NvidiaResponse:
        request = self.client.build_request("POST", url, headers=headers, json=json)
        response = await self.client.send(request, stream=True)
        self.responses.append(response)
        # Do not let generic SDK exceptions erase HTTP status or start remote polling.
        if response.status_code != 200:
            await response.aclose()
            raise NvidiaHTTPError(response.status_code)
        return NvidiaResponse(response)

    async def close(self) -> None:
        await asyncio.gather(*(response.aclose() for response in self.responses))
        self.responses.clear()


def reject_sync() -> NoReturn:
    raise RuntimeError("Implicit NVIDIA discovery and synchronous requests are unavailable.")


def nvidia_messages(messages: list[Any]) -> list[Any]:
    """Supply standard image blocks and canonical tool metadata to the native converter."""
    convert = importlib.import_module("langchain_core.messages.utils").convert_to_openai_messages
    result = []
    for message in messages:
        if message.type == "ai":
            if message.tool_calls or message.invalid_tool_calls:
                # NVIDIA reads additional_kwargs, while LangChain v1 stores parsed calls.
                # Avoid passing v1 tool_call blocks through the image converter.
                value = convert(message.model_copy(update={"content": ""}))
                message = message.model_copy(
                    update={
                        "additional_kwargs": {
                            **message.additional_kwargs,
                            "tool_calls": value["tool_calls"],
                        }
                    }
                )
        elif isinstance(message.content, list):
            value = convert(message, text_format="block", pass_through_unknown_blocks=False)
            message = message.model_copy(update={"content": value["content"]})
        result.append(message)
    return result


def complete_usage_model(model_class: Any) -> Any:
    class NvidiaWithCompleteUsage(model_class):  # type: ignore[misc]
        def _custom_postprocess(
            self, message: dict[str, Any], streaming: bool = False, structured_output: bool = False
        ) -> dict[str, Any]:
            usage = message.get("token_usage")
            partial = (
                isinstance(usage, dict)
                and bool(usage)
                and not {"prompt_tokens", "completion_tokens", "total_tokens"}.issubset(usage)
            )
            source = (
                {key: value for key, value in message.items() if key != "token_usage"}
                if partial
                else message
            )
            result: dict[str, Any] = super()._custom_postprocess(
                source, streaming, structured_output
            )
            if partial:
                # Keep original partial records without accepting native default-zero counters.
                result["additional_kwargs"]["incomplete_provider_usage"] = [usage]
            return result

    return NvidiaWithCompleteUsage


@asynccontextmanager
async def nvidia_model(
    model_class: Any, parameters: dict[str, Any], http_client: Any, timeout_seconds: float
) -> Any:
    catalog = importlib.import_module(
        "zeekagent.resources.sdk_catalog" if __package__ else "sdk_catalog"
    )
    if not any(
        version("langchain-nvidia-ai-endpoints") == item["langchain-nvidia-ai-endpoints"]
        for item in catalog.reviewed_version_sets("chatnvidia")
    ):
        raise RuntimeError("The NVIDIA SDK version does not match its audited adapter.")
    module: Any = importlib.import_module("langchain_nvidia_ai_endpoints.chat_models")
    clients = importlib.import_module("langchain_nvidia_ai_endpoints._common")
    sessions: list[NvidiaSession] = []

    def session_factory() -> NvidiaSession:
        session = NvidiaSession(http_client)
        sessions.append(session)
        return session

    def build_clients(**kwargs: Any) -> tuple[Any, Any]:
        # The service already has an explicit, authorized model and endpoint. Reuse
        # native validated clients, excluding the SDK's discovery/alias finalizer.
        if kwargs.get("mdl_name") != parameters["model"]:
            raise ValueError("The NVIDIA constructor changed the selected model.")
        sync = clients._NVIDIASyncClient(**kwargs, model=None, is_hosted=False)
        async_client = clients._NVIDIAAsyncClient(**kwargs, model=None, is_hosted=False)
        for client in (sync, async_client):
            # Recent SDKs append /v1 even to explicit proxy prefixes. Restore the
            # authoritative base; the owner still validates the complete HTTP target.
            client.base_url = parameters["base_url"].rstrip("/")
            client.get_session_fn = reject_sync
        async_client.get_async_session_fn = session_factory
        return sync, async_client

    previous_factory = module._build_clients
    previous_version_check = os.environ.get("NVIDIA_APPEND_API_VERSION")
    try:
        # This module runs only inside one owned worker. The pinned constructor has
        # no public client injection; restore this narrow hook immediately afterward.
        module._build_clients = build_clients
        os.environ["NVIDIA_APPEND_API_VERSION"] = "false"
        values = dict(parameters)
        values["max_completion_tokens"] = values.pop("max_tokens")
        if "usage_telemetry_enabled" in model_class.model_fields:
            values["usage_telemetry_enabled"] = False
        model = complete_usage_model(model_class)(
            **values,
            api_key="zeek-managed-credential",
            cache=False,
            output_version="v1",
            timeout=timeout_seconds,
        )
    finally:
        module._build_clients = previous_factory
        if previous_version_check is None:
            os.environ.pop("NVIDIA_APPEND_API_VERSION", None)
        else:
            os.environ["NVIDIA_APPEND_API_VERSION"] = previous_version_check
    try:
        yield model
    finally:
        await asyncio.gather(*(session.close() for session in sessions))
