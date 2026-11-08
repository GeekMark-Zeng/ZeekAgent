"""Native SDK message bridge with owner-brokered HTTP and owned worker cancellation."""

import asyncio
import base64
import hmac
import secrets
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

import httpx2
from anyio import CancelScope
from langchain_core import exceptions as model_errors
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.chat_models import agenerate_from_stream
from langchain_core.messages import (
    AIMessageChunk,
    BaseMessage,
    message_to_dict,
    messages_from_dict,
)
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.model_budgets import requested_output_tokens
from zeekagent.domain.providers import ModelBinding, ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.provider_transport import (
    ProviderTransportObservation,
)
from zeekagent.modules.capabilities.models.internal.integrations.runpod_jobs import RunPodAttempt
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
    worker_environment,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_error_details import (
    safe_frame_details,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_liveness import (
    SDKWorkerActivity,
    SDKWorkerConnectionError,
    SDKWorkerTimeoutError,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_wire import Channel
from zeekagent.modules.capabilities.processes.api.native_process import NativeExecutor, StreamName


class SDKSession:
    def __init__(
        self,
        environments: SDKEnvironments,
        binding: ModelBinding | ProviderDefinition,
        http: httpx2.AsyncClient,
        timeout: float,
        authorize: Callable[[], Awaitable[None]],
        delegate: Callable[
            [str, list[BaseMessage], dict[str, Any], int], AsyncIterator[AIMessageChunk]
        ]
        | None = None,
    ) -> None:
        self.environments = environments
        self.binding = binding.model_copy(deep=True)
        self.provider = (
            self.binding.provider if isinstance(self.binding, ModelBinding) else self.binding
        )
        self.model_name = (
            self.binding.profile.name if isinstance(self.binding, ModelBinding) else None
        )
        self.http = http
        self.timeout = timeout
        self.authorize = authorize
        self.delegate = delegate
        self.closed = False
        self.tasks: set[asyncio.Task[Any]] = set()
        self.writers: set[asyncio.StreamWriter] = set()
        self.servers: set[asyncio.Server] = set()

    async def aclose(self) -> None:
        self.closed = True
        for server in self.servers:
            server.close()
        for writer in self.writers:
            writer.close()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await asyncio.gather(
            *(writer.wait_closed() for writer in self.writers), return_exceptions=True
        )
        await asyncio.gather(
            *(server.wait_closed() for server in self.servers), return_exceptions=True
        )

    async def stream(self, request: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        if self.closed:
            raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "SDK model scope is closed.", 503)
        await self.authorize()
        definition = self.provider
        assert definition.sdk_runtime_ref is not None and definition.integration_id is not None
        executable = await asyncio.to_thread(
            self.environments.resolve, definition.sdk_runtime_ref, definition.integration_id
        )
        token = secrets.token_hex(32)
        connected: asyncio.Future[Channel] = asyncio.get_running_loop().create_future()
        sockets: list[asyncio.StreamWriter] = []

        async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            sockets.append(writer)
            self.writers.add(writer)
            channel = Channel(reader, writer)
            try:
                async with asyncio.timeout(3):
                    hello = await channel.read()
                if (
                    hello.get("kind") == "hello"
                    and isinstance(hello.get("token"), str)
                    and hmac.compare_digest(hello["token"], token)
                    and not connected.done()
                ):
                    connected.set_result(channel)
                    return
            except (ValueError, OSError, TimeoutError, asyncio.IncompleteReadError):
                pass
            writer.close()

        async def discard(stream: StreamName, data: bytes) -> None:
            pass

        stop = asyncio.Event()
        process: asyncio.Task[Any] | None = None
        relay: asyncio.Task[None] | None = None
        delegation_error: Exception | None = None
        phase = "startup"
        activity = SDKWorkerActivity(self.timeout)
        observation = ProviderTransportObservation()
        runpod = (
            RunPodAttempt(self.http, definition.base_url, self.model_name or "")
            if definition.integration_id == "chatrunpod"
            else None
        )
        server = await asyncio.start_server(accept, "127.0.0.1", 0)
        self.servers.add(server)
        with tempfile.TemporaryDirectory(prefix="zeek-sdk-") as directory:
            environment = worker_environment(Path(directory))
            environment.update(
                ZEEK_SDK_PORT=str(server.sockets[0].getsockname()[1]), ZEEK_SDK_TOKEN=token
            )
            try:
                if self.closed:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_UNAVAILABLE, "SDK model scope is closed.", 503
                    )
                process = asyncio.create_task(
                    NativeExecutor().run(
                        [
                            str(executable),
                            "-I",
                            "-u",
                            str(Path(__file__).with_name("sdk_worker.py")),
                        ],
                        Path(directory),
                        discard,
                        timeout_seconds=None,
                        max_output_bytes=256 * 1024,
                        stop=stop,
                        env=environment,
                    )
                )
                self.tasks.add(process)
                async with asyncio.timeout(self.timeout):
                    finished, _ = await asyncio.wait(
                        [connected, process], return_when=asyncio.FIRST_COMPLETED
                    )
                if connected not in finished:
                    process.result()
                    raise SDKWorkerConnectionError(phase)
                channel = connected.result()
                server.close()
                phase = "stream"
                await activity.write(channel, request)
                while True:
                    frame = await activity.read(channel, relay)
                    if frame.get("kind") == "http_request":
                        if request.get("action") == "identity":
                            raise ValueError("Identity workers cannot dispatch inference requests.")
                        if relay is not None:
                            await relay
                        relay = asyncio.create_task(
                            self._relay(
                                channel, frame, runpod, activity=activity, observation=observation
                            )
                        )
                        self.tasks.add(relay)
                        relay.add_done_callback(self.tasks.discard)
                    elif frame.get("kind") == "delegate":
                        if self.delegate is None:
                            raise ValueError("This model cannot delegate inference.")
                        if relay is not None:
                            await relay
                        try:
                            async for delegated_chunk in self.delegate(
                                frame["target"],
                                messages_from_dict(frame["messages"]),
                                frame["options"],
                                request["parameters"]["max_tokens"],
                            ):
                                await activity.write(
                                    channel,
                                    {
                                        "kind": "delegate_chunk",
                                        "message": message_to_dict(delegated_chunk),
                                    },
                                )
                            await activity.write(channel, {"kind": "delegate_end"})
                        except Exception as error:
                            delegation_error = error
                            await activity.write(channel, {"kind": "delegate_error"})
                    elif frame.get("kind") == "authorize_wrapper":
                        await self.authorize()
                        await activity.write(channel, {"kind": "wrapper_authorized"})
                    elif frame.get("kind") == "chunk":
                        if delegation_error is not None:
                            raise delegation_error
                        if request.get("action") == "discover":
                            raise ValueError("Discovery cannot produce model messages.")
                        chunk = messages_from_dict([frame["message"]])[0]
                        if not isinstance(chunk, AIMessageChunk):
                            raise ValueError("The SDK returned a non-assistant chunk.")
                        yield frame
                    elif frame.get("kind") == "models" and request.get("action") == "discover":
                        yield frame
                    elif frame.get("kind") == "identity" and request.get("action") == "identity":
                        yield frame
                    elif frame.get("kind") == "complete":
                        if delegation_error is not None:
                            raise delegation_error
                        if relay is not None:
                            await relay
                        if request.get("action") is None and observation.details:
                            yield {
                                "kind": "chunk",
                                "message": message_to_dict(
                                    AIMessageChunk(
                                        content="",
                                        response_metadata={
                                            "zeek_provider_transport": observation.details
                                        },
                                    )
                                ),
                            }
                        return
                    elif frame.get("kind") == "error":
                        if delegation_error is not None:
                            raise delegation_error
                        if relay is not None:
                            await relay
                        category = frame.get("error_type")
                        if (
                            not isinstance(category, str)
                            or len(category) > 80
                            or not category.replace("_", "").isalnum()
                        ):
                            category = "SDKError"
                        known = {
                            name: getattr(model_errors, name)
                            for name in (
                                "ContextOverflowError",
                                "ModelAPIError",
                                "ModelAuthenticationError",
                                "ModelConnectionError",
                                "ModelInvalidRequestError",
                                "ModelNotFoundError",
                                "ModelPermissionDeniedError",
                                "ModelRateLimitError",
                                "ModelTimeoutError",
                            )
                        }
                        if category in known:
                            native_failure = known[category]("The native SDK model request failed.")
                            native_failure.zeek_details = safe_frame_details(frame.get("details"))
                            if type(frame.get("status")) is int:
                                native_failure.zeek_details.setdefault(
                                    "http_status", frame["status"]
                                )
                            raise native_failure
                        status = frame.get("status")
                        if type(status) is int:
                            mapped = {
                                400: "ModelInvalidRequestError",
                                401: "ModelAuthenticationError",
                                402: "ModelAPIError",
                                403: "ModelPermissionDeniedError",
                                404: "ModelNotFoundError",
                                422: "ModelInvalidRequestError",
                                429: "ModelRateLimitError",
                            }.get(status, "ModelAPIError" if status >= 500 else None)
                            if mapped is not None:
                                native_failure = known[mapped](
                                    "The native SDK model request failed."
                                )
                                native_failure.zeek_details = safe_frame_details(
                                    frame.get("details")
                                )
                                native_failure.zeek_details.setdefault("http_status", status)
                                raise native_failure
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_UNAVAILABLE,
                            "The native SDK could not complete this model request.",
                            503,
                            details={
                                "integration_id": definition.integration_id,
                                "native_error": category,
                                **safe_frame_details(frame.get("details")),
                                **safe_frame_details({"http_status": status}),
                            },
                        )
                    else:
                        raise ValueError("Unknown SDK response frame.")
            except TimeoutError as error:
                if relay is not None and relay.done():
                    relay.result()
                raise SDKWorkerTimeoutError(phase, self.timeout) from error
            except (OSError, asyncio.IncompleteReadError) as error:
                if relay is not None and relay.done():
                    relay.result()
                raise SDKWorkerConnectionError(phase) from error
            except ValueError as error:
                if relay is not None and relay.done():
                    relay.result()
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "SDK worker returned an invalid transport frame.",
                    503,
                ) from error
            finally:
                with CancelScope(shield=True):
                    stop.set()
                    server.close()
                    if relay is not None:
                        relay.cancel()
                        await asyncio.gather(relay, return_exceptions=True)
                    for writer in sockets:
                        writer.close()
                    await asyncio.gather(
                        *(writer.wait_closed() for writer in sockets), return_exceptions=True
                    )
                    await server.wait_closed()
                    if process is not None:
                        await asyncio.gather(process, return_exceptions=True)
                        self.tasks.discard(process)
                    self.writers.difference_update(sockets)
                    self.servers.discard(server)
                    if runpod is not None:
                        await runpod.close()

    async def _relay(
        self,
        channel: Channel,
        frame: dict[str, Any],
        runpod: RunPodAttempt | None = None,
        *,
        activity: SDKWorkerActivity | None = None,
        observation: ProviderTransportObservation | None = None,
    ) -> None:
        async def send(value: dict[str, Any]) -> None:
            if activity is None:
                async with asyncio.timeout(self.timeout):
                    await channel.write(value)
            else:
                await activity.write(channel, value)

        try:
            if runpod is not None:
                await runpod.relay(channel, frame)
                return
            url = httpx2.URL(frame["url"])
            endpoint = httpx2.URL(self.provider.base_url)
            suffix = "/chat/completions"
            if self.provider.protocol == "openai_responses":
                suffix = "/responses"
            elif self.provider.protocol == "anthropic_messages":
                suffix = "/v1/messages"
            if self.provider.azure_openai is not None:
                suffix = f"/openai/deployments/{self.model_name}/chat/completions"
            if self.provider.kalibr is not None:
                suffix = "/api/v1/routing/decide"
            if self.provider.oci is not None:
                suffix = (
                    "/20231130/actions/chat" if self.provider.protocol == "oci_chat" else "/predict"
                )
            if self.provider.bedrock is not None:
                suffix = f"/model/{self.model_name}/converse-stream"
            if self.provider.watsonx is not None:
                suffix = (
                    f"/ml/v1/deployments/{self.model_name}/text/chat_stream"
                    if self.provider.watsonx.mode == "deployment"
                    else "/ml/v1/text/chat_stream"
                )
            if self.provider.vertex is not None:
                vertex = self.provider.vertex
                publisher, operation = (
                    ("google", "streamGenerateContent")
                    if self.provider.integration_id == "chatvertexai"
                    else ("anthropic", "streamRawPredict")
                )
                suffix = (
                    f"/{vertex.api_version}/projects/{vertex.project}/locations/{vertex.location}"
                    f"/publishers/{publisher}/models/{self.model_name}:{operation}"
                )
            if self.provider.cloudflare is not None:
                suffix = f"/accounts/{self.provider.cloudflare.account_id}/ai/v1/chat/completions"
            elif self.provider.integration_id == "chatgroq":
                suffix = "/openai/v1/chat/completions"
            elif self.provider.integration_id in {
                "chatsarvam",
                "chatgradient",
                "chatkserve",
                "chatxinference",
            }:
                suffix = "/v1/chat/completions"
            elif self.provider.integration_id == "chatfireworks":
                suffix = "/v1/chat/completions"
            elif self.provider.integration_id == "chatwriter":
                suffix = "/v1/chat"
            elif self.provider.integration_id == "chatseekrflow":
                suffix = "/inference/chat/completions"
            elif (
                self.provider.integration_id == "chatperplexity"
                and self.provider.protocol == "openai_responses"
            ):
                suffix = "/v1/responses"
            elif self.provider.protocol == "ollama_chat":
                suffix = "/api/chat"
            elif self.provider.protocol == "cohere_chat":
                suffix = "/v2/chat"
            elif self.provider.protocol == "contextual_generate":
                suffix = "/generate"
            elif self.provider.protocol == "google_genai":
                model = (self.model_name or "").removeprefix("models/")
                suffix = f"/v1beta/models/{model}:streamGenerateContent"
            method = "POST"
            if self.model_name is None:
                method = "GET"
                suffix = (
                    "/ml/v1/foundation_model_specs"
                    if self.provider.watsonx is not None
                    else "/flow/pt-models"
                    if self.provider.integration_id == "chatseekrflow"
                    else "/v1/models"
                    if self.provider.integration_id == "chatwriter"
                    or self.provider.protocol == "cohere_chat"
                    else "/api/tags"
                    if self.provider.protocol == "ollama_chat"
                    else "/v1beta/models"
                )
            if frame["method"] != method or url.path != endpoint.path.rstrip("/") + suffix:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "SDK request target is not allowed.", 403
                )
            blocked = {
                "host",
                "content-length",
                "transfer-encoding",
                "connection",
                "proxy-authorization",
                "proxy-connection",
                "authorization",
                "x-api-key",
                "x-goog-api-key",
                "api-subscription-key",
                "cookie",
            }
            headers = [
                (key, value) for key, value in frame["headers"] if key.lower() not in blocked
            ]
            request = self.http.build_request(
                frame["method"],
                url,
                headers=headers,
                content=base64.b64decode(frame["body"], validate=True),
            )
            if observation is not None:
                observation.request(request)
            response = await self.http.send(request, stream=True)
            try:
                if observation is not None:
                    observation.response(
                        response, responses_api=self.provider.protocol == "openai_responses"
                    )
                headers = [
                    (key, value)
                    for key, value in response.headers.multi_items()
                    if key.lower() not in {"set-cookie", "content-length", "transfer-encoding"}
                    and not (response.is_stream_consumed and key.lower() == "content-encoding")
                ]
                await send(
                    {
                        "kind": "http_response",
                        "status": response.status_code,
                        "headers": headers,
                    }
                )
                async for data in response_body(response):
                    if observation is not None:
                        observation.body(data)
                    for offset in range(0, len(data), 65536):
                        await send(
                            {
                                "kind": "http_chunk",
                                "data": base64.b64encode(data[offset : offset + 65536]).decode(),
                            }
                        )
                await send({"kind": "http_end"})
            finally:
                await response.aclose()
        except httpx2.TimeoutException as error:
            with suppress(OSError, TimeoutError):
                await send({"kind": "http_error"})
            raise model_errors.ModelTimeoutError(
                "The brokered provider request timed out."
            ) from error
        except httpx2.RequestError as error:
            with suppress(OSError, TimeoutError):
                await send({"kind": "http_error"})
            raise model_errors.ModelConnectionError(
                "The brokered provider request failed."
            ) from error
        except Exception:
            with suppress(OSError, TimeoutError):
                await send({"kind": "http_error"})
            raise


async def response_body(response: httpx2.Response) -> AsyncIterator[bytes]:
    if response.is_stream_consumed:
        yield response.content
    else:
        async for data in response.aiter_raw():
            yield data


class SDKChatModel(BaseChatModel):
    session: SDKSession = Field(exclude=True, repr=False)
    model_name: str

    @property
    def _llm_type(self) -> str:
        return "zeek-native-sdk"

    def _get_invocation_params(
        self, stop: list[str] | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        binding = self.session.binding
        assert isinstance(binding, ModelBinding)
        return {
            **super()._get_invocation_params(stop=stop, **kwargs),
            "max_tokens": requested_output_tokens(binding.profile, kwargs),
        }

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, Any]:
        options = dict(kwargs)
        if tool_choice is not None:
            options["tool_choice"] = tool_choice
        formatted = [convert_to_openai_tool(tool) for tool in tools]
        binding = self.session.binding
        if (
            isinstance(binding, ModelBinding)
            and binding.provider.protocol == "openai_responses"
            and not binding.profile.structured_output
            and options.get("strict") is None
        ):
            # Responses may normalize omitted strictness into Structured Outputs.
            # Keep disabled profiles explicit, without rewriting schemas or caller-owned tools.
            for index, tool in enumerate(formatted):
                definition = tool.get("function", tool)
                if tool.get("type") == "function" and "strict" not in definition:
                    function = {**definition, "strict": False}
                    formatted[index] = (
                        {**tool, "function": function} if "function" in tool else function
                    )
        return self.bind(tools=formatted, **options)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "SDK models require async execution.", 503
        )

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return await agenerate_from_stream(self._astream(messages, stop, run_manager, **kwargs))

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        binding = self.session.binding
        assert isinstance(binding, ModelBinding)
        if binding.provider.integration_id == "chatapplefoundationmodels":
            if binding.profile.reasoning_effort is not None or any(
                isinstance(message.content, list)
                and any(
                    block.get("type") != "text"
                    for block in message.content
                    if isinstance(block, dict)
                )
                for message in messages
            ):
                raise ServiceError(
                    ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                    "The installed Apple binding accepts text "
                    "and has no reasoning-effort parameter.",
                    422,
                )
        parameters: dict[str, Any] = {
            "model": binding.profile.name,
            "base_url": binding.provider.base_url,
            "max_tokens": requested_output_tokens(binding.profile, kwargs),
            "context_window_tokens": binding.profile.context_window_tokens,
            "timeout": self.session.timeout,
            "profile": self.profile,
        }
        for key in ("max_tokens", "max_output_tokens", "max_completion_tokens"):
            kwargs.pop(key, None)
        if binding.profile.reasoning_effort is not None:
            parameters["reasoning_effort"] = binding.profile.reasoning_effort
        if binding.provider.oci is not None:
            parameters["oci"] = {
                "compartment_id": binding.provider.oci.compartment_id,
                "dialect": binding.provider.oci.dialect,
            }
        if binding.provider.kalibr is not None:
            parameters["kalibr"] = binding.provider.kalibr.model_dump(mode="json")
        if binding.provider.spendguard is not None:
            parameters["spendguard"] = binding.provider.spendguard.model_dump(mode="json")
        if binding.dependencies:
            parameters["call_id"] = (
                str(run_manager.run_id) if run_manager else secrets.token_hex(16)
            )
        if binding.provider.cloudflare is not None:
            parameters["account_id"] = binding.provider.cloudflare.account_id
        if binding.provider.abso is not None:
            parameters["abso"] = binding.provider.abso.model_dump(mode="json")
        if binding.provider.vertex is not None:
            parameters["vertex"] = binding.provider.vertex.model_dump(mode="json")
        if binding.provider.bedrock is not None:
            parameters["bedrock"] = binding.provider.bedrock.model_dump(mode="json")
        if binding.provider.watsonx is not None:
            parameters["watsonx"] = binding.provider.watsonx.model_dump(mode="json")
        from zeekagent.sdk_catalog import CORE_SDK_ADAPTERS

        if binding.provider.integration_id in CORE_SDK_ADAPTERS:
            parameters["protocol"] = binding.provider.protocol
            if binding.provider.azure_openai is not None:
                parameters["azure_openai"] = binding.provider.azure_openai.model_dump(mode="json")
        if binding.provider.integration_id == "chatperplexity":
            parameters["use_responses_api"] = binding.provider.protocol == "openai_responses"
        if stop is not None:
            kwargs["stop"] = stop
        async for frame in self.session.stream(
            {
                "integration_id": binding.provider.integration_id,
                "parameters": parameters,
                "messages": [
                    {
                        "type": message.type,
                        "data": message.model_dump(mode="json", exclude={"artifact"}),
                    }
                    for message in messages
                ],
                "options": kwargs,
            }
        ):
            chunk = messages_from_dict([frame["message"]])[0]
            assert isinstance(chunk, AIMessageChunk)
            yield ChatGenerationChunk(message=chunk)
