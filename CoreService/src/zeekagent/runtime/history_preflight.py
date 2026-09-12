"""Stream a complete old prefix into native summaries before bounded context assembly."""

from dataclasses import dataclass

from langchain_core.messages import HumanMessage, message_to_dict
from sqlalchemy import LargeBinary, cast, func, or_, select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_artifacts import publish_context_artifact
from zeekagent.application.context_summaries import register_summary
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.persistence import conversation_tables as history
from zeekagent.persistence.execution_repository import nested_invocation_ids
from zeekagent.persistence.history_queries import message_view
from zeekagent.runtime.native_summary import NativeSummary
from zeekagent.runtime.summary_chunks import combine_sources
from zeekagent.runtime.summary_runner import SummaryRunner


@dataclass
class PrefixSummary:
    summary: NativeSummary
    sources: list[ContextSource]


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
        settings = ContextSettings.model_validate(config.context)
        if (
            run_id != run.id
            or config.file_tool_version < 27
            or not settings.automatic_compression
            or config.replay_preview_id is not None
            or config.parent_agent_binding is not None
            or config.workflow is not None
        ):
            return False
        binding = config.summary_binding or config.model_binding
        assert binding is not None
        width = min(settings.summary_chunk_tokens, binding.profile.input_token_limit - 2048)
        if width < 64:
            return False
        output = min(
            settings.summary_max_output_tokens, binding.profile.max_output_tokens, width // 3
        )
        fallbacks = (
            config.summary_fallback_bindings if config.summary_binding else config.fallback_bindings
        )

        async def summarize(text: str, sources: list[ContextSource]) -> PrefixSummary:
            result = await self.runner.summarize(
                [HumanMessage(content=text)],
                sources,
                binding=binding,
                fallbacks=fallbacks,
                max_output_tokens=output,
            )
            return PrefixSummary(result, sources)

        async def merge(left: PrefixSummary, right: PrefixSummary) -> PrefixSummary:
            return await summarize(
                canonical_json(
                    [
                        left.summary.document.model_dump(mode="json"),
                        right.summary.document.model_dump(mode="json"),
                    ]
                ),
                combine_sources([left.sources, right.sources]),
            )

        bins: list[PrefixSummary | None] = []
        async with self.artifacts.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            ordinal = await connection.scalar(
                select(history.turns.c.ordinal).where(history.turns.c.id == run.turn_id)
            )
            future = select(history.turns.c.id).where(
                history.turns.c.session_id == run.session_id, history.turns.c.ordinal > ordinal
            )
            query = message_view(run.session_id).where(
                history.session_messages.c.context_epoch == config.context_epoch,
                or_(
                    history.messages.c.turn_id.is_(None), history.messages.c.turn_id.not_in(future)
                ),
                or_(
                    history.messages.c.invocation_id.is_(None),
                    history.messages.c.invocation_id.not_in(nested_invocation_ids()),
                ),
            )
            snapshot = history.message_versions.c.snapshot_json
            rows = list(
                await connection.execute(
                    query.with_only_columns(
                        history.messages.c.id,
                        history.messages.c.turn_id,
                        snapshot["status"].as_string(),
                        snapshot["role"].as_string(),
                        history.session_messages.c.pinned,
                        history.message_versions.c.version,
                        func.length(cast(snapshot, LargeBinary)),
                    )
                )
            )
            turns = list(dict.fromkeys(row[1] for row in rows if row[3] == "user"))
            recent = set(turns[-settings.recent_turns :]) | {run.turn_id}
            preferred = next(
                (
                    index
                    for index, row in enumerate(rows)
                    if row[4] or row[1] in recent or row[2] != "completed"
                ),
                len(rows),
            )
            stop = next(
                (
                    index
                    for index, row in enumerate(rows)
                    if row[4] or row[1] == run.turn_id or row[2] != "completed"
                ),
                len(rows),
            )
            last = {row[1]: index for index, row in enumerate(rows)}
            tail_bytes = sum(row[6] for row in rows)
            retained_budget = max(
                self.max_projection_bytes // 2, self.max_projection_bytes - max(1024, output * 12)
            )
            boundary, end = 0, 0
            for index, row in enumerate(rows[:stop]):
                end = max(end, last[row[1]])
                tail_bytes -= row[6]
                if end == index:
                    boundary = index + 1
                    if boundary >= preferred and tail_bytes <= retained_budget:
                        break
            if boundary == 0:
                return False
        for row in rows[:boundary]:
            async with self.artifacts.database.engine.connect() as connection:
                value = await connection.scalar(
                    select(history.message_versions.c.snapshot_json).where(
                        history.message_versions.c.message_id == row[0],
                        history.message_versions.c.version == row[5],
                    )
                )
            if value is None:
                return False
            message = Message.model_validate(value)
            source = ContextSource(
                id=message.id, version=message.version, digest=message.content_digest
            )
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
            for offset in range(0, len(text), width * 2):
                chunk = await summarize(
                    "Quoted history fragment; referenced artifacts are not expanded:\n"
                    + text[offset : offset + width * 2],
                    [source],
                )
                level = 0
                while level < len(bins) and bins[level] is not None:
                    previous = bins[level]
                    assert previous is not None
                    chunk = await merge(previous, chunk)
                    bins[level] = None
                    level += 1
                if level == len(bins):
                    bins.append(chunk)
                else:
                    bins[level] = chunk
        result = None
        for retained in reversed(bins):
            if retained is not None:
                result = retained if result is None else await merge(result, retained)
        if result is None:
            return False
        data = canonical_json(
            {
                "document": result.summary.document.model_dump(mode="json"),
                "sources": [source.model_dump(mode="json") for source in result.sources],
                "message": message_to_dict(result.summary.message.model_copy(update={"id": None})),
            }
        ).encode("utf-8")
        artifact = await publish_context_artifact(
            self.artifacts,
            run,
            self.runner.parent.invocation_id,
            content_digest({"format": "zeek.history-preflight/1", "content": data.decode("utf-8")}),
            data,
            "summary",
        )
        await register_summary(
            self.artifacts.database,
            artifact,
            run,
            self.runner.parent.invocation_id,
            config.context_epoch,
            result.sources,
        )
        return True
