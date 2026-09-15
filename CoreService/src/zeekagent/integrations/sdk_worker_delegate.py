"""Inner LangChain model that delegates inference to the owning core service."""

import importlib
from typing import Any


def delegated_model(channel: Any, target: str) -> Any:
    models = importlib.import_module("langchain_core.language_models.chat_models")
    messages = importlib.import_module("langchain_core.messages")
    outputs = importlib.import_module("langchain_core.outputs")

    class DelegatedModel(models.BaseChatModel):  # type: ignore[misc,name-defined]
        options: dict[str, Any] = {}

        @property
        def _llm_type(self) -> str:
            return "zeek-frozen-delegate"

        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            return self.model_copy(update={"options": {**self.options, **kwargs, "tools": tools}})

        def _generate(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("Delegated models require async execution.")

        async def _agenerate(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            return await models.agenerate_from_stream(
                self._astream(values, stop, run_manager, **kwargs)
            )

        async def _astream(
            self, values: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any
        ) -> Any:
            options = {
                **self.options,
                **{k: v for k, v in kwargs.items() if not k.startswith("ls_")},
            }
            if stop is not None:
                options["stop"] = stop
            await channel.write(
                {
                    "kind": "delegate",
                    "target": target,
                    "messages": [messages.message_to_dict(m) for m in values],
                    "options": options,
                }
            )
            while True:
                frame = await channel.read()
                if frame["kind"] == "delegate_end":
                    return
                if frame["kind"] == "delegate_error":
                    raise RuntimeError("The owning service rejected or failed delegated inference.")
                if frame["kind"] != "delegate_chunk":
                    raise RuntimeError("Delegated inference did not finish.")
                yield outputs.ChatGenerationChunk(
                    message=messages.messages_from_dict([frame["message"]])[0]
                )

    return DelegatedModel()
