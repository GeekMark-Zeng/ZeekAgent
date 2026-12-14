"""Native Vertex Gemini request/response conversion over owned REST SSE."""

import importlib
import json
from contextlib import asynccontextmanager
from typing import Any

clients = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_clients"
    if __package__
    else "sdk_worker_clients"
)


@asynccontextmanager
async def vertex_model(
    model_class: Any,
    parameters: dict[str, Any],
    common: Any,
    http: Any,
    sync_http: Any,
    timeout_seconds: float,
) -> Any:
    clients.verify_client_versions("chatvertexai")
    response_types = importlib.import_module("google.cloud.aiplatform_v1beta1.types")
    images = importlib.import_module("langchain_google_vertexai._image_utils")
    credentials = importlib.import_module("google.oauth2.credentials")
    sse = importlib.import_module("httpx_sse")
    messages = importlib.import_module("langchain_core.messages")
    outputs = importlib.import_module("langchain_core.outputs")
    endpoint = parameters.pop("base_url").rstrip("/")
    target = parameters.pop("vertex")
    effort = parameters.pop("reasoning_effort", None)

    class OwnedImages(images.ImageBytesLoader):  # type: ignore[misc,name-defined]
        def load_part(self, value: str) -> Any:
            if not value.startswith(("data:", "https://", "http://")):
                raise ValueError("Vertex images must be inline data or explicit HTTP URLs.")
            return super().load_part(value)

    class OwnedVertex(model_class):  # type: ignore[misc]
        @property
        def _image_bytes_loader_client(self) -> Any:
            return OwnedImages(project=target["project"])

        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            kwargs = {key: value for key, value in kwargs.items() if not key.startswith("ls_")}
            request = self._prepare_request_gemini(
                messages=values, stop=stop, stream=True, **kwargs
            )
            payload = json.loads(type(request).to_json(request, preserving_proto_field_name=False))
            model_path = payload.pop("model")
            if effort is not None:
                payload.setdefault("generationConfig", {}).setdefault("thinkingConfig", {}).update(
                    thinkingLevel=effort.upper(), includeThoughts=True
                )
            url = (
                endpoint + "/" + target["api_version"] + "/" + model_path + ":streamGenerateContent"
            )
            usage_records = []
            has_response = False
            finished = False
            identity = None
            seen: dict[str, Any] = {}
            async with sse.aconnect_sse(
                http, "POST", url, params={"alt": "sse"}, json=payload, timeout=timeout_seconds
            ) as source:
                source.response.raise_for_status()
                async for event in source.aiter_sse():
                    raw = event.json()
                    if not isinstance(raw, dict) or raw.get("error") is not None:
                        raise ValueError("Vertex generation failed.")
                    finished = finished or any(
                        candidate.get("finishReason") not in {None, "FINISH_REASON_UNSPECIFIED"}
                        for candidate in raw.get("candidates", [])
                    )
                    current_id = raw.get("responseId")
                    if current_id is not None:
                        if identity is not None and identity != current_id:
                            raise ValueError("Vertex response identity changed.")
                        identity = current_id
                    usage = raw.pop("usageMetadata", None)
                    if isinstance(usage, dict):
                        usage_records = [usage]
                    response = response_types.GenerateContentResponse.from_json(
                        json.dumps(raw), ignore_unknown_fields=True
                    )
                    has_response = has_response or bool(response.candidates)
                    chunk, _ = self._gemini_chunk_to_generation_chunk(response)
                    chunk.message.usage_metadata = None
                    for key in ("model_provider", "model_name"):
                        if key in chunk.message.response_metadata:
                            value = chunk.message.response_metadata[key]
                            if key in seen:
                                if seen[key] != value:
                                    raise ValueError("Vertex response metadata changed.")
                                chunk.message.response_metadata.pop(key)
                            else:
                                seen[key] = value
                    yield chunk
            if not has_response or not finished:
                raise ValueError("Vertex stream ended before a completed model response.")
            usage = usage_records[-1] if usage_records else {}
            counts = [
                usage.get("promptTokenCount"),
                usage.get("candidatesTokenCount"),
                usage.get("totalTokenCount"),
                usage.get("thoughtsTokenCount", 0),
            ]
            known = all(type(value) is int and value >= 0 for value in counts)
            known = known and counts[2] == counts[0] + counts[1] + counts[3]
            cached = usage.get("cachedContentTokenCount")
            yield outputs.ChatGenerationChunk(
                message=messages.AIMessageChunk(
                    content="",
                    usage_metadata={
                        "input_tokens": counts[0],
                        "output_tokens": counts[1] + counts[3],
                        "total_tokens": counts[2],
                        "input_token_details": {"cache_read": cached}
                        if type(cached) is int and 0 <= cached <= counts[0]
                        else {},
                        "output_token_details": {"reasoning": counts[3]}
                        if "thoughtsTokenCount" in usage
                        else {},
                    }
                    if known
                    else None,
                    response_metadata={
                        "raw_usage": usage_records,
                        **({"id": identity} if identity else {}),
                    },
                )
            )

    # The native v1 builder strips thought signatures. Use the current beta message types
    # for serialization while retaining the user's explicit REST API version in the URL.
    yield OwnedVertex(
        **parameters,
        **common,
        project=target["project"],
        location=target["location"],
        api_endpoint=endpoint,
        api_transport="rest",
        endpoint_version="v1beta1",
        credentials=credentials.Credentials(token="zeek-managed-credential"),
        max_retries=0,
        timeout=timeout_seconds,
        perform_literal_eval_on_string_raw_content=False,
    )
