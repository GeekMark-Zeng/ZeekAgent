"""Use native RunPod input construction without fake streaming or fabricated usage."""

import asyncio
import importlib
from contextlib import asynccontextmanager
from math import ceil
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


def output_delta(raw: Any) -> tuple[dict[str, Any], Any]:
    output = raw.get("output")
    usage = raw.get("usage")
    if isinstance(output, list) and len(output) == 1:
        output = output[0]
    if isinstance(output, str):
        return {"role": "assistant", "content": output}, usage
    if isinstance(output, dict):
        usage = output.get("usage", usage)
        if output.get("error") is not None:
            raise ValueError("RunPod worker returned an error.")
        choices = output.get("choices")
        if isinstance(choices, list) and len(choices) == 1:
            choice = choices[0]
            if isinstance(choice.get("message"), dict):
                delta = dict(choice["message"])
                if delta.get("role") != "assistant":
                    raise ValueError("RunPod worker must return an assistant message.")
                if "tool_calls" in delta:
                    delta["tool_calls"] = [
                        dict(call, index=index) for index, call in enumerate(delta["tool_calls"])
                    ]
                return delta, usage
            tokens = choice.get("tokens")
            if isinstance(tokens, list) and all(isinstance(token, str) for token in tokens):
                return {"role": "assistant", "content": "".join(tokens)}, usage
        for key in ("text", "output", "generated_text"):
            if isinstance(output.get(key), str):
                return {"role": "assistant", "content": output[key]}, usage
    raise ValueError("RunPod worker returned an unsupported chat output shape.")


@asynccontextmanager
async def runpod_model(
    model_class: Any, parameters: dict[str, Any], common: Any, http: Any, timeout_seconds: float
) -> Any:
    clients.verify_client_versions("chatrunpod")
    base_model = importlib.import_module("langchain_core.language_models").BaseChatModel
    messages = importlib.import_module("langchain_core.messages")
    convert_tool = importlib.import_module(
        "langchain_core.utils.function_calling"
    ).convert_to_openai_tool
    root = parameters["base_url"].rstrip("/") + "/" + parameters["model"]

    class OwnedRunPod(model_class):  # type: ignore[misc]
        def __init__(self, **values: Any) -> None:
            base_model.__init__(self, **values)
            self._async_client = http

        def bind_tools(self, tools: Any, *, strict: Any = None, **kwargs: Any) -> Any:
            return self.bind(tools=[convert_tool(tool, strict=strict) for tool in tools], **kwargs)

        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            payload = self._convert_messages_to_prompt(values)
            payload["input"].update(
                messages=messages.convert_to_openai_messages(values),
                **{key: value for key, value in kwargs.items() if not key.startswith("ls_")},
            )
            if parameters.get("reasoning_effort") is not None:
                payload["input"]["reasoning_effort"] = parameters["reasoning_effort"]
            if stop is not None:
                payload["input"]["stop"] = stop
            payload["policy"] = {"executionTimeout": max(1000, ceil(timeout_seconds * 1000))}
            response = await http.post(root + "/run", json=payload)
            response.raise_for_status()
            raw = response.json()
            job_id = raw["id"]
            async with asyncio.timeout(timeout_seconds):
                while raw.get("status") in {"IN_QUEUE", "IN_PROGRESS"}:
                    await asyncio.sleep(self.poll_interval)
                    response = await http.get(root + "/status/" + job_id)
                    response.raise_for_status()
                    raw = response.json()
            if raw.get("status") != "COMPLETED" or raw.get("error") is not None:
                raise ValueError("RunPod job did not complete successfully.")
            delta, usage = output_delta(raw)
            state = projection.SyncChatProjection()
            item = state.project({"id": job_id, "usage": usage, "choices": [{"delta": delta}]})
            item.message.response_metadata["runpod_job_id"] = job_id
            yield item
            yield state.finish()

    yield OwnedRunPod(
        **common,
        endpoint_id=parameters["model"],
        model_name=parameters["model"],
        api_key="zeek-managed-credential",
        api_base=parameters["base_url"],
        max_tokens=parameters["max_tokens"],
        max_retries=0,
    )
