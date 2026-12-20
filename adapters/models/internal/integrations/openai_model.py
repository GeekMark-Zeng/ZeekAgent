"""Preserve declared OpenAI Responses tool policy across native adapter versions."""

import re
from collections.abc import Sequence
from typing import Any

from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from langchain_openai.chat_models import base


class ManagedChatOpenAI(ChatOpenAI):
    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Any:
        if self.use_responses_api and self.profile and self.profile.get("structured_output"):
            # New adapters inject strict=False for omitted flags. Use their own per-call
            # opt-out when present. Older frozen adapters already preserve omission.
            option = getattr(base, "_LEAVE_STRICT_UNSET_KWARG", None)
            if option == "_leave_strict_unset":
                kwargs[option] = True
        return super().bind_tools(tools, **kwargs)

    def _get_request_payload(
        self, input_: LanguageModelInput, *, stop: list[str] | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        # A transient project/usage note displaces the implicit tool boundary.
        # Mark complete tool batches in the outgoing wire copy only. Do not change
        # cache retention, storage, routing, or an explicitly supplied cache policy.
        if (
            self.use_responses_api
            and (self.openai_api_base or "").rstrip("/") == "https://api.openai.com/v1"
            and re.fullmatch(r"gpt-(?:5\.[6-9]|6(?:\.\d+)?)(?:-[a-z0-9.-]+)?", self.model_name)
            and "prompt_cache_options" not in payload
            and "prompt_cache_retention" not in payload
            and isinstance(input_, list)
            and input_
            and isinstance(input_[-1], HumanMessage)
            and input_[-1].additional_kwargs.get("zeek_runtime_context")
            in {"project_brief", "resource_feedback"}
        ):
            _mark_completed_batches(payload.get("input"))
        return payload


def _mark_completed_batches(items: Any) -> None:
    if not isinstance(items, list):
        return
    for i, item in enumerate(items[:-1]):
        if not isinstance(item, dict) or item.get("type") != "function_call_output":
            continue
        following = items[i + 1]
        if not isinstance(following, dict) or following.get("type") == "function_call_output":
            continue
        output = item.get("output")
        if isinstance(output, str) and output:
            output = [{"type": "input_text", "text": output}]
        if not isinstance(output, list) or not output:
            continue
        end = output[-1]
        if (
            not isinstance(end, dict)
            or end.get("type") != "input_text"
            or "prompt_cache_breakpoint" in end
        ):
            continue
        items[i] = {
            **item,
            "output": [*output[:-1], {**end, "prompt_cache_breakpoint": {"mode": "explicit"}}],
        }
