"""Standalone native SDK worker. Provider HTTP is delegated to the authenticated owner."""

import asyncio
import base64
import importlib
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from zeekagent.integrations.sdk_wire import Channel
    from zeekagent.integrations.sdk_worker_models import (
        discover_models,
        http_module_for,
        invocation_options,
        native_model,
    )
else:
    sys.path.insert(0, str(Path(__file__).parent))
    Channel = importlib.import_module("sdk_wire").Channel
    worker_models = importlib.import_module("sdk_worker_models")
    http_module_for = worker_models.http_module_for
    invocation_options = worker_models.invocation_options
    native_model = worker_models.native_model
    discover_models = worker_models.discover_models


async def invoke(channel: Channel, request: dict[str, Any]) -> None:
    integration_id = request["integration_id"]
    messages_module = importlib.import_module("langchain_core.messages")
    http_module = http_module_for(integration_id)

    class RejectSync(http_module.BaseTransport):  # type: ignore[misc,name-defined]
        def handle_request(self, request: Any) -> Any:
            raise RuntimeError("Synchronous provider requests are unavailable.")

    class ResponseStream(http_module.AsyncByteStream):  # type: ignore[misc,name-defined]
        async def __aiter__(self) -> Any:
            while True:
                frame = await channel.read()
                if frame["kind"] == "http_end":
                    return
                if frame["kind"] != "http_chunk":
                    raise RuntimeError("Provider transport ended without a response.")
                yield base64.b64decode(frame["data"], validate=True)

    class BrokerTransport(http_module.AsyncBaseTransport):  # type: ignore[misc,name-defined]
        async def handle_async_request(self, request: Any) -> Any:
            await channel.write(
                {
                    "kind": "http_request",
                    "method": request.method,
                    "url": str(request.url),
                    "headers": list(request.headers.multi_items()),
                    "body": base64.b64encode(await request.aread()).decode(),
                }
            )
            frame = await channel.read()
            if frame["kind"] != "http_response":
                raise RuntimeError("Provider transport refused the request.")
            return http_module.Response(
                frame["status"], headers=frame["headers"], stream=ResponseStream()
            )

    if request.get("action") == "discover":
        count = 0
        async for model in discover_models(
            integration_id, request["parameters"], BrokerTransport(), RejectSync()
        ):
            count += 1
            if count > 10000:
                raise ValueError("Model discovery exceeds its item limit.")
            await channel.write({"kind": "models", "model": model})
        await channel.write({"kind": "complete"})
        return
    async with native_model(
        integration_id, request["parameters"], BrokerTransport(), RejectSync()
    ) as model:
        options = invocation_options(integration_id, request["options"])
        if "tools" in options:
            model = model.bind_tools(options.pop("tools"), **options)
            options = {}
        messages = messages_module.messages_from_dict(request["messages"])
        core_fields = importlib.import_module(
            "langchain_core.language_models"
        ).BaseChatModel.model_fields
        if "profile" not in core_fields:
            content = importlib.import_module("sdk_worker_content")
            messages = content.openai_transport_messages(messages)
        if integration_id == "chatsarvam":
            content = importlib.import_module("sdk_worker_content")
            messages = content.openai_transport_messages(messages, text_format="string")
        if integration_id == "chathuggingface":
            content = importlib.import_module("sdk_worker_content")
            messages = content.openai_transport_messages(messages)
        if integration_id == "chatcohere":
            content = importlib.import_module("sdk_worker_content")
            messages = content.openai_transport_messages(messages, text_format="string")
        if integration_id == "chatnvidia":
            adapter = importlib.import_module("sdk_worker_nvidia")
            messages = adapter.nvidia_messages(messages)
        if integration_id in {"chatperplexity", "chatsambanova"}:
            content = importlib.import_module("sdk_worker_content")
            messages = content.openai_message_blocks(
                messages, responses=request["parameters"].get("use_responses_api", False)
            )
        async for chunk in model.astream(messages, **options):
            if integration_id == "chatinterfaze":
                content = importlib.import_module("sdk_worker_content")
                chunk = content.interfaze_public_output(chunk)
            if integration_id == "chatperplexity":
                chunk = content.perplexity_public_output(chunk)
            if chunk.type == "ai":
                # Some native adapters intentionally disable streaming for JSON Schema output.
                chunk = messages_module.AIMessageChunk(
                    **chunk.model_dump(mode="json", exclude={"type"})
                )
            await channel.write(
                {
                    "kind": "chunk",
                    "message": {"type": chunk.type, "data": chunk.model_dump(mode="json")},
                }
            )
    await channel.write({"kind": "complete"})


async def main() -> None:
    port = int(os.environ.pop("ZEEK_SDK_PORT"))
    token = os.environ.pop("ZEEK_SDK_TOKEN")
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    channel = Channel(reader, writer)
    try:
        await channel.write({"kind": "hello", "token": token})
        request = await channel.read()
        try:
            await invoke(channel, request)
        except Exception as error:
            # Provider exception strings can contain prompts, credentials, or response bodies.
            canonical = {
                "ContextOverflowError",
                "ModelAPIError",
                "ModelAuthenticationError",
                "ModelConnectionError",
                "ModelInvalidRequestError",
                "ModelNotFoundError",
                "ModelPermissionDeniedError",
                "ModelRateLimitError",
                "ModelTimeoutError",
                "ModelError",
            }
            category = next(
                (kind.__name__ for kind in type(error).__mro__ if kind.__name__ in canonical),
                type(error).__name__,
            )
            status = getattr(error, "status_code", getattr(error, "code", None))
            if status is None:
                # Direct HTTPX integrations attach HTTP status to their response object.
                status = getattr(getattr(error, "response", None), "status_code", None)
            await channel.write(
                {
                    "kind": "error",
                    "error_type": category,
                    "status": status if type(status) is int and 100 <= status <= 599 else None,
                }
            )
    finally:
        writer.close()
        await writer.wait_closed()


if __name__ == "__main__":
    asyncio.run(main())
