"""Run Xinference's native chat handle without cluster discovery or unowned sockets."""

import importlib
from contextlib import aclosing, asynccontextmanager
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


class OwnedResponse:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.status = response.status_code
        self.content = self.lines()

    async def lines(self) -> Any:
        try:
            async for line in self.response.aiter_lines():
                yield line.encode("utf-8")
        finally:
            await self.response.aclose()


class OwnedSession:
    def __init__(self, http: Any) -> None:
        self.http = http
        self.responses: list[Any] = []

    async def post(self, url: str, **kwargs: Any) -> Any:
        response = await self.http.send(self.http.build_request("POST", url, **kwargs), stream=True)
        try:
            if response.status_code != 200:
                # LangChain inspects the error response while normalizing model failures.
                await response.aread()
            response.raise_for_status()
            if response.status_code != 200:
                raise RuntimeError("The native chat endpoint returned an unexpected status.")
        except Exception:
            await response.aclose()
            raise
        self.responses.append(response)
        return OwnedResponse(response)

    async def close(self) -> None:
        for response in self.responses:
            await response.aclose()
        self.responses.clear()


@asynccontextmanager
async def xinference_model(
    model_class: Any, parameters: dict[str, Any], common: dict[str, Any], async_http: Any
) -> Any:
    clients.verify_client_versions("chatxinference")
    native: Any = importlib.import_module("xinference_client.client.restful.async_restful_client")
    messages = importlib.import_module("langchain_core.messages")
    base_model = importlib.import_module("langchain_core.language_models").BaseChatModel
    convert_tool = importlib.import_module(
        "langchain_core.utils.function_calling"
    ).convert_to_openai_tool
    endpoint, uid = parameters.pop("base_url"), parameters.pop("model")
    parameters.pop("profile", None)

    class OwnedHandle(native.AsyncRESTfulChatModelHandle):  # type: ignore[misc]
        def __init__(self) -> None:
            self._model_uid = uid
            self._base_url = endpoint
            self.auth_headers: dict[str, str] = {}
            self.session = OwnedSession(async_http)
            self._session_loop = None

    handle = OwnedHandle()

    class OwnedXinference(model_class):  # type: ignore[misc]
        def __init__(self) -> None:
            base_model.__init__(
                self, server_url=endpoint, model_uid=uid, model_kwargs=parameters, **common
            )

        def bind_tools(self, tools: Any, *, strict: Any = None, **kwargs: Any) -> Any:
            return self.bind(tools=[convert_tool(tool, strict=strict) for tool in tools], **kwargs)

        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            config = {
                **self.model_kwargs,
                **{key: value for key, value in kwargs.items() if not key.startswith("ls_")},
                "stream": True,
                "stream_options": {"include_usage": True},
            }
            if stop is not None:
                config["stop"] = stop
            tools = config.pop("tools", None)
            state = projection.SyncChatProjection()
            async with aclosing(
                await handle.chat(
                    messages=messages.convert_to_openai_messages(values),
                    tools=tools,
                    generate_config=config,
                )
            ) as stream:
                async for chunk in stream:
                    yield state.project(chunk)
            yield state.finish()

    try:
        yield OwnedXinference()
    finally:
        await handle.close()
