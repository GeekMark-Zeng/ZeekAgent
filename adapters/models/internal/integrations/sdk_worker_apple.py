"""Apple session adapter with explicit history and core-executed tool selection."""

import asyncio
import importlib
import json
import uuid
from typing import Any


def apple_model(
    model_class: Any, parameters: dict[str, Any], common: Any, session_factory: Any
) -> Any:
    messages = importlib.import_module("langchain_core.messages")
    outputs = importlib.import_module("langchain_core.outputs")

    class OwnedApple(model_class):  # type: ignore[misc]
        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            convert = importlib.import_module(
                "langchain_core.utils.function_calling"
            ).convert_to_openai_tool
            return self.bind(tools=[convert(tool) for tool in tools], **kwargs)

        async def _agenerate(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            aggregate = importlib.import_module(
                "langchain_core.language_models.chat_models"
            ).agenerate_from_stream
            return await aggregate(self._astream(values, stop, run_manager, **kwargs))

        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            if parameters.get("reasoning_effort") is not None:
                raise ValueError("The Apple session API has no reasoning effort parameter.")
            if stop:
                raise ValueError("The Apple session API has no stop sequence parameter.")
            history = []
            instructions = []
            for value in values:
                text = value.content
                if isinstance(text, list):
                    if any(block.get("type") != "text" for block in text):
                        raise ValueError("The selected Apple binding accepts text input only.")
                    text = "\n".join(block["text"] for block in text)
                if value.type == "system":
                    instructions.append(text)
                else:
                    item = {"role": value.type, "content": text}
                    if value.type == "ai" and value.tool_calls:
                        item["tool_calls"] = value.tool_calls
                    if value.type == "tool":
                        item["tool_call_id"] = value.tool_call_id
                        item["name"] = value.name
                    history.append(item)
            prompt = "Continue the conversation represented by this JSON history:\n" + json.dumps(
                history, ensure_ascii=False
            )
            tools = kwargs.get("tools") or []
            format_ = kwargs.get("response_format")
            schema = format_["json_schema"]["schema"] if format_ else None
            if tools:
                choice = kwargs.get("tool_choice", "auto")
                if isinstance(choice, dict):
                    choice = choice["function"]["name"]
                if choice == "none":
                    tools = []
                elif choice not in {"auto", "required", "any", None}:
                    tools = [t for t in tools if t["function"]["name"] == choice]
                    if not tools:
                        raise ValueError("The selected tool is not offered.")
                if tools:
                    functions = {t["function"]["name"]: t["function"] for t in tools}
                    prompt += "\nAvailable tool definitions:\n" + json.dumps(
                        tools, ensure_ascii=False
                    )
                    prompt += (
                        "\nReturn either a final answer or one tool request. "
                        "Tool execution happens externally. "
                        "Encode tool arguments as a JSON object string."
                    )
                    schema = {
                        "type": "object",
                        "properties": {
                            "kind": {
                                "type": "string",
                                "enum": ["tool"]
                                if choice in {"required", "any"} or choice in functions
                                else ["answer", "tool"],
                            },
                            "text": {"type": "string"},
                            "tool_name": {"type": "string", "enum": ["", *functions]},
                            "arguments_json": {"type": "string"},
                        },
                        "required": ["kind", "text", "tool_name", "arguments_json"],
                        "additionalProperties": False,
                    }
                    if format_:
                        prompt += (
                            "\nA final answer must be JSON matching this schema:\n"
                            + json.dumps(format_["json_schema"]["schema"])
                        )
            session = await asyncio.to_thread(
                session_factory, instructions="\n\n".join(instructions) or None
            )
            try:
                result = await asyncio.to_thread(
                    session.generate, prompt, schema=schema, max_tokens=parameters["max_tokens"]
                )
                if result.tool_calls:
                    raise ValueError("The Apple session unexpectedly executed native callbacks.")
                if tools:
                    raw = result.content
                    if not isinstance(raw, dict) or raw.get("kind") not in {"answer", "tool"}:
                        raise ValueError("Apple tool selection returned an invalid envelope.")
                    if raw["kind"] == "tool":
                        name = raw["tool_name"]
                        arguments = json.loads(raw["arguments_json"])
                        if name not in functions or not isinstance(arguments, dict):
                            raise ValueError("Apple selected an unknown tool or invalid arguments.")
                        message = messages.AIMessageChunk(
                            content="",
                            tool_call_chunks=[
                                {
                                    "name": name,
                                    "args": json.dumps(arguments),
                                    "id": "call_" + uuid.uuid4().hex,
                                    "index": 0,
                                }
                            ],
                            response_metadata={"finish_reason": "tool_calls"},
                        )
                    else:
                        if choice in {"required", "any"} or choice in functions:
                            raise ValueError("Apple did not honor the required tool selection.")
                        message = messages.AIMessageChunk(
                            content=raw["text"],
                            response_metadata={"finish_reason": result.finish_reason},
                        )
                else:
                    text = (
                        json.dumps(result.content, ensure_ascii=False)
                        if result.is_structured
                        else result.content
                    )
                    message = messages.AIMessageChunk(
                        content=text, response_metadata={"finish_reason": result.finish_reason}
                    )
                yield outputs.ChatGenerationChunk(message=message)
            finally:
                await asyncio.to_thread(session.close)

    return OwnedApple(**common, max_tokens=parameters["max_tokens"])
