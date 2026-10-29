"""Adapt a managed native-agent summary call to the framework summary model interface."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.base import LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from pydantic import Field

from zeekagent.domain.context_compression import ConversationSummary
from zeekagent.domain.serialization import canonical_json

SummaryHandler = Callable[[list[BaseMessage]], Awaitable[ConversationSummary]]


class SummaryAgentModel(BaseChatModel):
    handler: SummaryHandler = Field(exclude=True, repr=False)

    def with_retry(self, **kwargs: Any) -> Runnable[LanguageModelInput, AIMessage]:
        # The managed handler owns transport and format recovery. Framework retries here
        # would repeat its whole budget, including permission failures and completed work.
        return self

    @property
    def _llm_type(self) -> str:
        return "zeek-native-summary-agent"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        raise NotImplementedError("Managed summary calls are asynchronous.")

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        if stop is not None:
            raise ValueError("Summary documents cannot use stop sequences.")
        document = await self.handler(messages)
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(content=canonical_json(document.model_dump(mode="json")))
                )
            ]
        )
