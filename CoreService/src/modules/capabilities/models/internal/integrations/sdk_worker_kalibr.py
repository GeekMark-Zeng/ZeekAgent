"""Use native Kalibr decisions with explicit candidates and core-owned inference."""

import asyncio
import importlib
from typing import Any


def kalibr_model(
    model_class: Any, parameters: dict[str, Any], common: Any, http: Any, channel: Any
) -> Any:
    native = importlib.import_module("kalibr.intelligence")
    pydantic = importlib.import_module("pydantic")
    delegate = importlib.import_module(
        "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_delegate"
        if __package__
        else "sdk_worker_delegate"
    )
    options = parameters["kalibr"]
    client = native.KalibrIntelligence.__new__(native.KalibrIntelligence)
    client.api_key = "zeek-managed-credential"
    client.tenant_id = options["tenant_id"]
    client.base_url = parameters["base_url"].rstrip("/")
    client._client = http

    class OwnedKalibr(model_class):  # type: ignore[misc]
        @pydantic.model_validator(mode="after")  # type: ignore[untyped-decorator]
        def _init_router(self) -> Any:
            return self

        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            return self.bind(tools=tools, **kwargs)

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
            decision = await asyncio.to_thread(
                client.decide, options["goal"], candidate_model_ids=list(options["paths"])
            )
            if not isinstance(decision, dict) or decision.get("model_id") not in options["paths"]:
                raise ValueError("Kalibr selected a model outside the frozen candidates.")
            if decision.get("params") or decision.get("tool_id"):
                raise ValueError("Kalibr cannot replace the frozen parameters or tool set.")
            inner = delegate.delegated_model(channel, decision["model_id"])
            kwargs = {k: v for k, v in kwargs.items() if not k.startswith("ls_")}
            first = True
            async for chunk in inner._astream(values, stop, run_manager, **kwargs):
                if first:
                    chunk.message.response_metadata["kalibr_model_id"] = decision["model_id"]
                    if isinstance(decision.get("trace_id"), str):
                        chunk.message.response_metadata["kalibr_trace_id"] = decision["trace_id"]
                    first = False
                yield chunk

    return OwnedKalibr(
        **common, goal=options["goal"], paths=list(options["paths"]), auto_register=False
    )
