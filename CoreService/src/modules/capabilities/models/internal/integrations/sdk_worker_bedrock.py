"""Owned native Bedrock Converse transport and truthful event-stream projection."""

import importlib
from contextlib import asynccontextmanager
from math import ceil
from typing import Any

clients = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
    if __package__
    else "sdk_worker_clients"
)
requests_bridge = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_requests"
    if __package__
    else "sdk_worker_requests"
)


@asynccontextmanager
async def bedrock_model(
    model_class: Any, parameters: dict[str, Any], common: Any, http: Any, timeout_seconds: float
) -> Any:
    clients.verify_client_versions("chatbedrock")
    native = importlib.import_module("langchain_aws.chat_models.bedrock_converse")
    utils = importlib.import_module("langchain_aws.utils")
    pydantic = importlib.import_module("pydantic")
    botocore = importlib.import_module("botocore.config")
    awsrequest = importlib.import_module("botocore.awsrequest")
    messages = importlib.import_module("langchain_core.messages")
    outputs = importlib.import_module("langchain_core.outputs")
    translator = importlib.import_module(
        "langchain_core.messages.block_translators.bedrock_converse"
    )
    endpoint = parameters.pop("base_url")
    target = parameters.pop("bedrock")
    effort = parameters.pop("reasoning_effort", None)
    name = parameters.pop("model")
    configuration = botocore.Config(
        retries={"total_max_attempts": 1},
        connect_timeout=ceil(timeout_seconds),
        read_timeout=ceil(timeout_seconds),
    )
    client = utils.create_aws_client(
        service_name="bedrock-runtime",
        region_name=target["region"],
        endpoint_url=endpoint,
        api_key=pydantic.SecretStr("zeek-managed-credential"),
        config=configuration,
    )
    session = requests_bridge.owned_requests_session(http)

    class OwnedTransport:
        def send(self, request: Any) -> Any:
            headers = {
                key: value.decode() if isinstance(value, bytes) else value
                for key, value in request.headers.items()
            }
            response = session.request(
                request.method,
                request.url,
                headers=headers,
                data=request.body,
                stream=True,
                allow_redirects=False,
            )
            return awsrequest.AWSResponse(
                request.url, response.status_code, dict(response.headers), response.raw
            )

        def close(self) -> None:
            session.close()

    client._endpoint.http_session.close()
    client._endpoint.http_session = OwnedTransport()
    records: list[dict[str, Any]] = []
    completed = False

    class ObservedClient:
        def converse_stream(self, **kwargs: Any) -> Any:
            result = client.converse_stream(**kwargs)
            stream = result["stream"]

            class ObservedStream:
                def __iter__(self) -> Any:
                    nonlocal completed
                    for event in stream:
                        if "metadata" in event:
                            usage = event["metadata"].get("usage")
                            if (
                                isinstance(usage, dict)
                                and usage not in records
                                and len(records) < 2
                            ):
                                records.append(usage)
                            continue
                        completed = completed or "messageStop" in event
                        yield event

                def close(self) -> None:
                    stream.close()

            result["stream"] = ObservedStream()
            return result

    class OwnedConverse(native.ChatBedrockConverse):  # type: ignore[misc,name-defined]
        @pydantic.model_validator(mode="after")  # type: ignore[untyped-decorator]
        def validate_environment(self) -> Any:
            return self

        def _reasoning_effort_fields(self, value: str) -> Any:
            return utils.reasoning_effort_additional_fields(self._get_base_model(), value) or {
                "reasoning_effort": value
            }

        def _converse_params(self, **kwargs: Any) -> Any:
            result = super()._converse_params(**kwargs)
            result.setdefault("inferenceConfig", {})["maxTokens"] = parameters["max_tokens"]
            return result

        def _stream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            kwargs = {key: value for key, value in kwargs.items() if not key.startswith("ls_")}
            if effort is not None:
                kwargs["reasoning_effort"] = effort
            first = True
            for chunk in super()._stream(values, stop=stop, run_manager=run_manager, **kwargs):
                chunk.message.content = translator.translate_content_chunk(chunk.message)
                if not first:
                    chunk.message.response_metadata.pop("model_provider", None)
                first = False
                yield chunk
            if not completed:
                raise ValueError("Bedrock stream ended before message completion.")
            usage = records[0] if records else {}
            counts = [
                usage.get("inputTokens"),
                usage.get("outputTokens"),
                usage.get("totalTokens"),
                usage.get("cacheReadInputTokens", 0),
                usage.get("cacheWriteInputTokens", 0),
            ]
            known = len(records) == 1 and all(type(value) is int and value >= 0 for value in counts)
            known = known and counts[2] == counts[0] + counts[1] + counts[3] + counts[4]
            yield outputs.ChatGenerationChunk(
                message=messages.AIMessageChunk(
                    content="",
                    usage_metadata={
                        "input_tokens": counts[0] + counts[3] + counts[4],
                        "output_tokens": counts[1],
                        "total_tokens": counts[2],
                        "input_token_details": {
                            **(
                                {"cache_read": counts[3]} if "cacheReadInputTokens" in usage else {}
                            ),
                            **(
                                {"cache_creation": counts[4]}
                                if "cacheWriteInputTokens" in usage
                                else {}
                            ),
                        },
                    }
                    if known
                    else None,
                    response_metadata={"raw_usage": records, "model_name": name},
                )
            )

    converse = OwnedConverse(
        **common,
        model=name,
        region_name=target["region"],
        endpoint_url=endpoint,
        client=ObservedClient(),
        max_tokens=parameters["max_tokens"],
        supports_tool_choice_values=("auto", "any", "tool"),
        profile=parameters.get("profile"),
        max_retries=0,
        disable_streaming=False,
        provider="bedrock",
        **({"base_model_id": target["base_model_id"]} if target.get("base_model_id") else {}),
    )

    class OwnedBedrock(model_class):  # type: ignore[misc]
        @pydantic.model_validator(mode="after")  # type: ignore[untyped-decorator]
        def validate_environment(self) -> Any:
            return self

        @property
        def _as_converse(self) -> Any:
            return converse

    try:
        yield OwnedBedrock(
            **common,
            model_id=name,
            beta_use_converse_api=True,
            client=client,
            region_name=target["region"],
            endpoint_url=endpoint,
            max_tokens=parameters["max_tokens"],
            profile=parameters.get("profile"),
            provider="bedrock",
        )
    finally:
        client.close()
