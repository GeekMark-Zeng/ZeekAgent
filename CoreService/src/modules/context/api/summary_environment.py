"""Dependencies needed for controlled summaries, without an entire run driver."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import RunConfiguration
from zeekagent.modules.capabilities.models.api.models import ModelFactory
from zeekagent.modules.execution.api.agent_policy import AgentPolicy
from zeekagent.modules.execution.ports import RunReader
from zeekagent.modules.storage.api.execution import ExecutionJournal


@dataclass(frozen=True)
class SummaryEnvironment:
    journal: ExecutionJournal
    authorize_model: Callable[[ModelBinding], Awaitable[None]]
    factory_builder: Callable[[Callable[..., Awaitable[None]]], ModelFactory]
    agent_policy: Callable[[RunConfiguration], AgentPolicy]
    runs: RunReader
    capacity: asyncio.Semaphore
