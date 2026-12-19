"""Stream only uncached completed history segments before bounded assembly."""

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import LargeBinary, cast, func, select

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_segments import (
    ContextSegments,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_capacity import (
    summary_input_capacity,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_reuse import (
    SummarySourceMetadata,
    reuse_summaries,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_runner import (
    SummaryRunner,
)
from zeekagent.adapters.storage.api import conversation_tables as history
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.development_history import execution_history
from zeekagent.context.internal.runtime.context_plan import stable_prefix_boundary
from zeekagent.domain.context_compression import read_context_settings
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json


class HistoryPreflight:
    def __init__(
        self,
        artifacts: ArtifactService,
        run: Run,
        configuration: RunConfiguration,
        runner: SummaryRunner,
        max_projection_bytes: int,
    ) -> None:
        self.artifacts, self.run, self.configuration, self.runner = (
            artifacts,
            run,
            configuration,
            runner,
        )
        self.max_projection_bytes = max_projection_bytes

    async def __call__(self, run_id: str) -> bool:
        config, run = self.configuration, self.run
        if (
            run_id != run.id
            or not read_context_settings(config.context).automatic_compression
            or config.replay_preview_id is not None
            or config.parent_agent_binding is not None
            or config.workflow is not None
        ):
            return False
        binding = config.summary_binding or config.model_binding
        assert binding is not None
        fallbacks = (
            config.summary_fallback_bindings if config.summary_binding else config.fallback_bindings
        )
        width = summary_input_capacity([binding, *fallbacks])
        if width < 1:
            return False
        async with self.artifacts.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            ordinal = await connection.scalar(
                select(history.turns.c.ordinal).where(history.turns.c.id == run.turn_id)
            )
            if ordinal is None:
                return False
            snapshot = history.message_versions.c.snapshot_json
            rows = list(
                await connection.execute(
                    execution_history(run, config, ordinal).with_only_columns(
                        history.messages.c.id,
                        history.messages.c.turn_id,
                        snapshot["status"].as_string(),
                        snapshot["role"].as_string(),
                        history.message_versions.c.version,
                        func.length(cast(snapshot, LargeBinary)),
                        snapshot["content_digest"].as_string(),
                        history.session_messages.c.ordinal,
                    )
                )
            )
        metadata = {
            row[0]: SummarySourceMetadata(row[4], row[6], row[7])
            for row in rows
            if row[2] == "completed"
        }
        reused = await reuse_summaries(self.artifacts, run, config, metadata)
        boundary = stable_prefix_boundary([(row[1], row[3], row[2]) for row in rows], run.turn_id)
        # Whole completed turns keep the original protocol grouping, including queued guidance.
        last = {row[1]: index for index, row in enumerate(rows) if row[1] is not None}
        boundary = min(
            boundary,
            min(
                (
                    index
                    for index, row in enumerate(rows[:boundary])
                    if row[1] is not None and last[row[1]] >= boundary
                ),
                default=boundary,
            ),
        )
        remaining = sum(row[5] for row in rows if row[0] not in reused.covered)
        selected: list[list[Any]] = []
        current: list[Any] = []
        for index, row in enumerate(rows[:boundary]):
            if row[0] in reused.covered:
                if current:
                    selected.append(current)
                    current = []
                continue
            current.append(row)
            remaining -= row[5]
            if last.get(row[1], index) == index and remaining <= self.max_projection_bytes // 2:
                break
        if current:
            selected.append(current)
        if not selected:
            return False
        segments = ContextSegments(
            self.artifacts, run, config, self.runner.parent.invocation_id, self.runner
        )
        for group in selected:
            sources = [ContextSource(id=row[0], version=row[4], digest=row[6]) for row in group]
            await segments.summarize_fragments(
                self.fragments(sources, width),
                sources,
                binding=binding,
                fallbacks=fallbacks,
                projection="quoted-original-history/1",
                replacement_tokens=max(1, sum(row[5] for row in group) // 4),
            )
        return True

    async def fragments(self, sources: list[ContextSource], width: int) -> AsyncIterator[str]:
        pending = ""
        for source in sources:
            async with self.artifacts.database.engine.connect() as connection:
                value = await connection.scalar(
                    select(history.message_versions.c.snapshot_json).where(
                        history.message_versions.c.message_id == source.id,
                        history.message_versions.c.version == source.version,
                    )
                )
            if value is None:
                raise ValueError("The exact history source disappeared during compression.")
            message = Message.model_validate(value)
            if message.content_digest != source.digest:
                raise ValueError("The history source changed during compression.")
            text = canonical_json(
                {
                    "id": message.id,
                    "role": message.role,
                    "content_blocks": [
                        {"type": "image_reference", "artifact_id": block.artifact_id}
                        if block.type == "image"
                        else block.model_dump(mode="json")
                        for block in message.content_blocks
                    ],
                }
            )
            for offset in range(0, len(text), width):
                part = text[offset : offset + width]
                if pending and len(pending) + len(part) + 1 > width:
                    yield pending
                    pending = ""
                pending += ("\n" if pending else "") + part
        if pending:
            yield pending
