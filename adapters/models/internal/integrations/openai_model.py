"""Preserve declared OpenAI Responses tool policy across native adapter versions."""

from collections.abc import Sequence
from typing import Any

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
