"""Native OCI payload conversion with owner-signed HTTP and strict stream completion."""

import importlib
import json
from contextlib import aclosing, asynccontextmanager
from types import SimpleNamespace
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
async def oci_model(
    identifier: str, model_class: Any, parameters: dict[str, Any], common: Any, http: Any
) -> Any:
    clients.verify_client_versions(identifier)
    pydantic = importlib.import_module("pydantic")
    sse = importlib.import_module("httpx_sse")
    root = parameters["base_url"].rstrip("/")
    outputs = importlib.import_module("langchain_core.outputs")
    messages = importlib.import_module("langchain_core.messages")
    if identifier == "chatocimodeldeployment":

        class OwnedDeployment(model_class):  # type: ignore[misc]
            @pydantic.model_validator(mode="before")  # type: ignore[untyped-decorator]
            @classmethod
            def validate_environment(cls, values: Any) -> Any:
                return values

            async def _astream(
                self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
            ) -> Any:
                kwargs = {k: v for k, v in kwargs.items() if not k.startswith("ls_")}
                kwargs.pop("strict", None)
                params = self._invocation_params(stop, **kwargs)
                params["max_tokens"] = parameters["max_tokens"]
                if parameters.get("reasoning_effort") is not None:
                    params["reasoning_effort"] = parameters["reasoning_effort"]
                body = self._construct_json_body(values, params)
                state = projection.SyncChatProjection()
                finished = False
                async with sse.aconnect_sse(
                    http,
                    "POST",
                    self.endpoint,
                    json=body,
                    headers={"route": "/v1/chat/completions"},
                ) as events:
                    if events.response.status_code != 200:
                        await events.response.aread()
                    events.response.raise_for_status()
                    async for event in events.aiter_sse():
                        if event.data == "[DONE]":
                            break
                        raw = json.loads(event.data)
                        finished = finished or any(
                            c.get("finish_reason") for c in raw.get("choices", [])
                        )
                        yield state.project(raw)
                if not finished:
                    raise ValueError("OCI deployment stream ended without completion.")
                yield state.finish()

        yield OwnedDeployment(
            **common,
            endpoint=root + "/predict",
            model=parameters["model"],
            streaming=True,
            max_retries=0,
        )
        return

    oci = importlib.import_module("oci")
    serializer = oci.base_client.BaseClient.__new__(oci.base_client.BaseClient)
    serializer.complex_type_mappings = (
        oci.generative_ai_inference.models.generative_ai_inference_type_mapping
    )
    state = SimpleNamespace(finished=False, usage=[])

    class OwnedClient:
        async def chat_async(
            self, compartment_id: str, chat_request_dict: Any, serving_mode_dict: Any, **kwargs: Any
        ) -> Any:
            if parameters.get("reasoning_effort") is not None:
                chat_request_dict["reasoningEffort"] = parameters["reasoning_effort"]
            body = {
                "compartmentId": compartment_id,
                "servingMode": serving_mode_dict,
                "chatRequest": chat_request_dict,
            }
            async with sse.aconnect_sse(
                http, "POST", root + "/20231130/actions/chat", json=body
            ) as events:
                if events.response.status_code != 200:
                    await events.response.aread()
                events.response.raise_for_status()
                async for event in events.aiter_sse():
                    raw = json.loads(event.data)
                    state.finished = state.finished or bool(raw.get("finishReason"))
                    if (
                        isinstance(raw.get("usage"), dict)
                        and raw["usage"] not in state.usage
                        and len(state.usage) < 2
                    ):
                        state.usage.append(raw["usage"])
                    yield raw

    class OwnedGenAI(model_class):  # type: ignore[misc]
        def bind_tools(self, tools: Any, *, tool_choice: Any = None, **kwargs: Any) -> Any:
            converted = []
            for tool in tools:
                function = tool["function"]
                if parameters["oci"]["dialect"] == "cohere":
                    converted.append(
                        self._provider.convert_to_oci_tool(
                            {
                                **function["parameters"],
                                "title": function["name"],
                                "description": function.get("description", ""),
                            }
                        )
                    )
                else:
                    converted.append(
                        self._provider.oci_function_definition(
                            name=function["name"],
                            description=function.get("description", ""),
                            parameters=function["parameters"],
                        )
                    )
            if tool_choice is not None:
                kwargs["tool_choice"] = self._provider.process_tool_choice(tool_choice)
            return self.bind(tools=converted, **kwargs)

        @property
        def _async_client(self) -> Any:
            return OwnedClient()

        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            kwargs = {k: v for k, v in kwargs.items() if not k.startswith("ls_")}
            kwargs.pop("strict", None)
            format_ = kwargs.pop("response_format", None)
            if format_ is not None:
                schema = format_["json_schema"]
                kwargs["response_format"] = self._provider.oci_json_schema_response_format(
                    json_schema=self._provider.oci_response_json_schema(
                        name=schema.get("name", "response"), schema=schema["schema"], is_strict=True
                    )
                )
            async with aclosing(super()._astream(values, stop, run_manager, **kwargs)) as stream:
                async for chunk in stream:
                    reason = chunk.message.additional_kwargs.get("reasoning_content")
                    if isinstance(reason, str) and reason:
                        chunk.message.content = [
                            {"type": "reasoning", "reasoning": reason},
                            {"type": "text", "text": chunk.message.content},
                        ]
                    yield chunk
            if not state.finished:
                raise ValueError("OCI stream ended without completion.")
            usage = state.usage[0] if len(state.usage) == 1 else {}
            keys = ("promptTokens", "completionTokens", "totalTokens")
            if (
                all(type(usage.get(k)) is int and usage[k] >= 0 for k in keys)
                and usage[keys[2]] == usage[keys[0]] + usage[keys[1]]
            ):
                yield outputs.ChatGenerationChunk(
                    message=messages.AIMessageChunk(
                        content="",
                        usage_metadata={
                            "input_tokens": usage[keys[0]],
                            "output_tokens": usage[keys[1]],
                            "total_tokens": usage[keys[2]],
                        },
                    )
                )

    yield OwnedGenAI(
        **common,
        model_id=parameters["model"],
        provider=parameters["oci"]["dialect"],
        compartment_id=parameters["oci"]["compartment_id"],
        service_endpoint=root,
        client=SimpleNamespace(base_client=serializer),
        model_kwargs={"max_tokens": parameters["max_tokens"]},
    )
