"""Measure received output without retaining content or writing per-fragment telemetry."""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from math import ceil, floor
from time import perf_counter
from typing import Any, Literal
from weakref import WeakKeyDictionary

from langchain_core.messages import AIMessage

from zeekagent.adapters.engines.runtime.execution.internal.runtime.tool_event_projection import (
    tool_fragment,
)
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.output_rates import ModelActivity, ModelOutputPerformance

WINDOW_SECONDS = 3.0
BUCKET_SECONDS = 0.25


@dataclass
class OutputMeasurement:
    started: float
    clock: Callable[[], float]
    publish: Callable[[float, int], None]
    first_output: float | None = None
    first_text: float | None = None
    byte_count: int = 0
    block_bytes: dict[int, int] = field(default_factory=dict)
    protocol: str | None = None
    finished: ModelOutputPerformance | None = None

    def _add(self, size: int, *, text: bool) -> None:
        if size <= 0 or self.finished is not None:
            return
        now = self.clock()
        if self.first_output is None:
            self.first_output = now
        if text and self.first_text is None:
            self.first_text = now
        self.byte_count += size
        self.publish(now, size)

    def event(self, event: dict[str, Any]) -> None:
        if self.protocol == "chunks" or self.finished is not None:
            return
        self.protocol = "events"
        if event.get("event") not in {
            "content-block-start",
            "content-block-delta",
            "content-block-finish",
        }:
            return
        index = event.get("index")
        if not isinstance(index, int):
            return
        tool = tool_fragment(event, 0)
        if tool is not None:
            value, append, text = tool.text, tool.mode == "append", False
        else:
            block = event.get("delta", event.get("content", {}))
            kind = block.get("type")
            text = kind in {"text", "text-delta"}
            value = block.get("text", "") if text else block.get("reasoning", "")
            append = event["event"] == "content-block-delta"
        if not isinstance(value, str) or not value:
            return
        size = len(value.encode("utf-8"))
        previous = self.block_bytes.get(index, 0)
        self.block_bytes[index] = previous + size if append else max(previous, size)
        self._add(size if append else max(0, size - previous), text=text)

    def chunk(self, message: AIMessage | None, token: str) -> None:
        if self.protocol == "events" or self.finished is not None:
            return
        self.protocol = "chunks"
        if message is None:
            self._add(len(token.encode("utf-8")), text=True)
            return
        for block in message.content_blocks:
            kind = block.get("type")
            if kind in {"text", "reasoning"}:
                value = block.get("text" if kind == "text" else "reasoning", "")
                if isinstance(value, str):
                    self._add(len(value.encode("utf-8")), text=kind == "text")
        for call in getattr(message, "tool_call_chunks", []):
            self._add(len((call.get("args") or "").encode("utf-8")), text=False)

    def finish(self, message: AIMessage | None = None) -> ModelOutputPerformance:
        if self.finished is not None:
            return self.finished
        usage = message.usage_metadata if message is not None else None
        reported = usage.get("output_tokens") if usage is not None else None
        observed = ceil(self.byte_count / 4)
        if reported is None and not self.byte_count and message is not None:
            # Non-streaming output can provide a final estimate, but has no measured TTFT.
            observed = ceil(len(message.text.encode("utf-8")) / 4)
        tokens = reported if reported is not None else observed if observed else None
        self.finished = ModelOutputPerformance(
            duration_ms=max(0.0, (self.clock() - self.started) * 1000),
            first_output_ms=(self.first_output - self.started) * 1000
            if self.first_output is not None
            else None,
            first_text_ms=(self.first_text - self.started) * 1000
            if self.first_text is not None
            else None,
            output_tokens=tokens,
            observed_output_tokens=observed,
            source="provider"
            if reported is not None
            else "local_estimate"
            if tokens is not None
            else "unavailable",
        )
        return self.finished


class OutputMeasurements:
    def __init__(self, clock: Callable[[], float] = perf_counter) -> None:
        self.clock = clock
        self.recent: dict[str, deque[tuple[float, int]]] = {}
        self.active: dict[str, OutputMeasurement] = {}
        self.owners: dict[str, str] = {}
        self.retries: dict[str, ModelActivity] = {}
        self.next_prune = 0.0

    def _prune(self, now: float) -> None:
        if now < self.next_prune:
            return
        self.next_prune = now + 1
        for identifier, samples in list(self.recent.items()):
            while samples and samples[0][0] <= now - WINDOW_SECONDS:
                samples.popleft()
            if not samples:
                self.recent.pop(identifier, None)

    def start(self, attempt_id: str, invocation_id: str, started: float) -> OutputMeasurement:
        self._prune(self.clock())

        def publish(now: float, size: int) -> None:
            self._prune(now)
            samples = self.recent.setdefault(invocation_id, deque())
            bucket = floor(now / BUCKET_SECONDS) * BUCKET_SECONDS
            if samples and samples[-1][0] == bucket:
                samples[-1] = (bucket, samples[-1][1] + size)
            else:
                samples.append((bucket, size))

        value = OutputMeasurement(started, self.clock, publish)
        self.active[attempt_id] = value
        self.owners[attempt_id] = invocation_id
        return value

    def release(self, attempt_id: str) -> None:
        self.active.pop(attempt_id, None)
        self.owners.pop(attempt_id, None)
        self._prune(self.clock())

    def retry(
        self,
        key: str,
        invocation_id: str,
        attempt: int,
        maximum: int,
        reason: Literal[
            "timeout", "connection", "service_unavailable", "rate_limited", "transient_error"
        ]
        | None,
    ) -> None:
        self.retries.pop(key, None)
        if reason is not None:
            self.retries[key] = ModelActivity(
                state="retrying",
                invocation_id=invocation_id,
                retry_attempt=attempt,
                max_retries=maximum,
                reason=reason,
            )

    def activity(self, invocation_ids: set[str]) -> ModelActivity | None:
        retry = next(
            (
                value
                for value in reversed(self.retries.values())
                if value.invocation_id in invocation_ids
            ),
            None,
        )
        selected = {retry.invocation_id} if retry else invocation_ids
        attempt_id = next(
            (key for key in reversed(self.owners) if self.owners[key] in selected), None
        )
        if retry is not None:
            return retry.model_copy(update={"attempt_id": attempt_id})
        if attempt_id is None:
            return None
        return ModelActivity(
            state="receiving" if self.active[attempt_id].first_output is not None else "waiting",
            invocation_id=self.owners[attempt_id],
            attempt_id=attempt_id,
        )

    def rate(self, invocation_ids: set[str]) -> float:
        now = self.clock()
        self._prune(now)
        size = sum(
            size
            for identifier in invocation_ids
            for timestamp, size in self.recent.get(identifier, ())
            if timestamp > now - WINDOW_SECONDS
        )
        # UTF-8 bytes / 4 is deliberately labeled as a local estimate. Fragment
        # boundaries never count as tokens; no tokenizer downloads or content copies.
        return size / 4 / WINDOW_SECONDS


_registries: WeakKeyDictionary[Database, OutputMeasurements] = WeakKeyDictionary()


def output_measurements(database: Database) -> OutputMeasurements:
    if database not in _registries:
        _registries[database] = OutputMeasurements()
    return _registries[database]
