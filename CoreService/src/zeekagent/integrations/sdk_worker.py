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
else:
    sys.path.insert(0, str(Path(__file__).parent))
    Channel = importlib.import_module("sdk_wire").Channel


async def invoke(channel: Channel, request: dict[str, Any]) -> None:
    if request.get("integration_id") != "chatdeepseek":
        raise ValueError("Unregistered worker integration.")
    native_module = importlib.import_module("langchain_deepseek")
    messages_module = importlib.import_module("langchain_core.messages")
    # Pinned modern clients use httpx2; older SDK environments may use httpx.
    annotation = native_module.ChatDeepSeek.model_fields["http_async_client"].annotation
    http_module = importlib.import_module("httpx2" if "httpx2" in str(annotation) else "httpx")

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

    async with http_module.AsyncClient(transport=BrokerTransport(), trust_env=False) as async_http:
        with http_module.Client(transport=RejectSync(), trust_env=False) as sync_http:
            model = native_module.ChatDeepSeek(
                **request["parameters"],
                api_key="zeek-managed-credential",
                http_client=sync_http,
                http_async_client=async_http,
                max_retries=0,
                cache=False,
                use_responses_api=False,
                output_version="v1",
            )
            options = request["options"]
            if "tools" in options:
                model = model.bind_tools(options.pop("tools"), **options)
                options = {}
            messages = messages_module.messages_from_dict(request["messages"])
            async for chunk in model.astream(messages, **options):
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
            await channel.write({"kind": "error", "error_type": category})
    finally:
        writer.close()
        await writer.wait_closed()


if __name__ == "__main__":
    asyncio.run(main())
