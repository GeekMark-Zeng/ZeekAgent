"""Use Azure's current OpenAI model alias while preserving raw usage and owned clients."""

import importlib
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
chunks = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_pipeshift"
    if __package__
    else "sdk_worker_pipeshift"
)
content = importlib.import_module(
    "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_content"
    if __package__
    else "sdk_worker_content"
)


def azure_ai_class(model_class: Any) -> Any:
    clients.verify_client_versions("azureaichatcompletionsmodel")
    base = content.openai_delta_reasoning(model_class)
    private_attr = importlib.import_module("pydantic").PrivateAttr

    class OwnedAzureAI(base):  # type: ignore[misc,valid-type]
        _observed: Any = private_attr(default=None)

        def _convert_chunk_to_generation_chunk(self, chunk: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(chunk.get("chunk"), dict):
                chunk = chunk["chunk"]
            if self._observed is not None and {"choices", "usage", "error"}.intersection(chunk):
                self._observed.project(chunk)
                chunk = dict(chunk)
                chunk.pop("usage", None)
            return super()._convert_chunk_to_generation_chunk(chunk, *args, **kwargs)

        def _get_generation_chunk_from_completion(self, completion: Any) -> Any:
            completion = completion.model_copy(update={"usage": None})
            result = super()._get_generation_chunk_from_completion(completion)
            result.message.usage_metadata = None
            if result.generation_info:
                result.generation_info.pop("token_usage", None)
            return result

        async def _astream(self, *args: Any, **kwargs: Any) -> Any:
            state = projection.SyncChatProjection()
            self._observed = state
            try:
                with chunks.raw_usage_chunks():
                    async for chunk in super()._astream(*args, **kwargs):
                        yield chunk
                yield state.finish()
            finally:
                self._observed = None

    return OwnedAzureAI
