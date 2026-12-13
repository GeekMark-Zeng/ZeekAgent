"""Standalone native SDK worker. Provider HTTP is delegated to the authenticated owner."""

import asyncio
import importlib
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from zeekagent.modules.capabilities.models.internal.integrations.sdk_wire import Channel
    from zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_models import (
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
    if request.get("action") == "identity":
        if request["integration_id"] not in {
            "chatocigenerativeai",
            "chatocimodeldeployment",
            "azureaichatcompletionsmodel",
            "chatvertexai",
            "chatanthropicvertex",
            "chatbedrock",
            "chatdatabricks",
        }:
            raise ValueError("Identity action is not supported by this runtime.")
        versions = importlib.import_module("sdk_worker_clients")
        versions.verify_client_versions(request["integration_id"])
        if "cloud" in request["parameters"]:
            identity = importlib.import_module("sdk_worker_cloud")
            headers = await asyncio.to_thread(identity.cloud_headers, request["parameters"])
        else:
            identity = importlib.import_module("sdk_worker_identity")
            headers = await asyncio.to_thread(identity.sign_oci, request["parameters"])
        await channel.write({"kind": "identity", "headers": headers})
        await channel.write({"kind": "complete"})
        return
    integration_id = request["integration_id"]
    http_module = http_module_for(integration_id)

    transport_module = importlib.import_module(
        "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_http"
        if __package__
        else "sdk_worker_http"
    )
    transport = transport_module.WorkerHTTP(
        channel,
        http_module,
        allow_sync=integration_id
        in {"chatai21", "chatpipeshift", "chatgradient", "chatbedrock", "chatkalibr"},
    )
    try:
        await invoke_model(channel, request, transport)
    finally:
        transport.close()


async def invoke_model(channel: Channel, request: dict[str, Any], transport: Any) -> None:
    integration_id = request["integration_id"]
    messages_module = importlib.import_module("langchain_core.messages")
    if request.get("action") == "discover":
        count = 0
        async for model in discover_models(
            integration_id,
            request["parameters"],
            transport.async_transport,
            transport.sync_transport,
        ):
            count += 1
            if count > 10000:
                raise ValueError("Model discovery exceeds its item limit.")
            await channel.write({"kind": "models", "model": model})
        await channel.write({"kind": "complete"})
        return
    async with native_model(
        integration_id,
        request["parameters"],
        transport.async_transport,
        transport.sync_transport,
        channel=channel,
    ) as model:
        options = invocation_options(integration_id, request["options"])
        if "tools" in options:
            # JSON-object mode is an invocation setting, not a tool JSON Schema.
            # Native OpenAI-compatible bind_tools otherwise tries to convert it to a function.
            response_format = options.get("response_format")
            json_mode = (
                isinstance(response_format, dict) and response_format.get("type") == "json_object"
            )
            if json_mode:
                options.pop("response_format")
            model = model.bind_tools(options.pop("tools"), **options)
            options = {"response_format": response_format} if json_mode else {}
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
        if integration_id in {
            "chathuggingface",
            "chatkinetica",
            "chatwatsonx",
            "chatocigenerativeai",
            "chatocimodeldeployment",
        }:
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
            details_module = importlib.import_module(
                "zeekagent.modules.capabilities.models.internal.integrations.sdk_error_details"
                if __package__
                else "sdk_error_details"
            )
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
            details = details_module.safe_error_details(error)
            if (
                details.get("reason") == "context_limit_exceeded"
                and details.get("http_status") == 400
            ):
                category = "ContextOverflowError"
            await channel.write(
                {
                    "kind": "error",
                    "error_type": category,
                    "status": details.get("http_status"),
                    "details": details,
                }
            )
    finally:
        writer.close()
        await writer.wait_closed()


if __name__ == "__main__":
    asyncio.run(main())
