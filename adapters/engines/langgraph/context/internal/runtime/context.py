"""Project a bounded conversation view into legal, source-linked native model messages."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from pydantic import JsonValue
from sqlalchemy import func, select

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_summary_index import (
    project_summary_index,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_reuse import (
    SummarySelection,
    SummarySourceMetadata,
    reuse_summaries,
)
from zeekagent.adapters.engines.langgraph.ports.api.context_limits import ContextProjectionLimit
from zeekagent.adapters.filesystem.api.image_content import image_media_type
from zeekagent.adapters.storage.api import conversation_tables as history
from zeekagent.adapters.storage.api import run_tables as run_tables
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.development_history import execution_history
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.context.internal.runtime.context_order import order_context_messages
from zeekagent.domain.context_compression import read_context_settings
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_batch_orders import workspace_message_text
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.resources import ContentBlock, Message
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import canonical_json
from zeekagent.ports.api.cleanup import complete_cleanup

ImageLoader = Callable[[str, Literal["auto", "low", "high"]], Awaitable[dict[str, Any]]]
ToolLoader = Callable[[str], Awaitable[ToolMessage]]


@dataclass
class PreparedContext:
    messages: list[BaseMessage] = field(default_factory=list)
    source_ids: list[str] = field(default_factory=list)
    omitted_message_ids: list[str] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    projected_bytes: int = 0
    message_sources: list[ContextSource] = field(default_factory=list)
    source_aliases: dict[str, str] = field(default_factory=dict)


class ContextAssembler:
    def __init__(
        self,
        database: Database,
        *,
        image_loader: ImageLoader | None = None,
        tool_loader: ToolLoader | None = None,
        max_projection_bytes: int = 16 * 1024 * 1024,
        artifacts: ArtifactService | None = None,
        compress_history: Callable[[str], Awaitable[bool]] | None = None,
    ) -> None:
        self.database = database
        self.image_loader = image_loader
        self.tool_loader = tool_loader
        if max_projection_bytes < 1:
            raise ValueError("The context projection limit must be positive.")
        self.max_projection_bytes = max_projection_bytes
        self.artifacts = artifacts
        self.compress_history = compress_history

    async def for_run(
        self, run_id: str, profile: ModelProfile, *, configuration: RunConfiguration | None = None
    ) -> PreparedContext:
        try:
            return await self._for_run(run_id, profile, configuration)
        except ServiceError as error:
            if (
                error.code != ErrorCode.PAYLOAD_TOO_LARGE
                or self.compress_history is None
                or not await self.compress_history(run_id)
            ):
                raise
        # Reload source versions and pins after the model calls, and retry only once.
        return await self._for_run(run_id, profile, configuration)

    async def _for_run(
        self, run_id: str, profile: ModelProfile, configuration: RunConfiguration | None
    ) -> PreparedContext:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            row = await run_row(connection, run_id)
            run = run_record(row)
            config = configuration or RunConfiguration.model_validate(
                await connection.scalar(
                    select(run_tables.config_snapshots.c.snapshot_json).where(
                        run_tables.config_snapshots.c.id == row["config_snapshot_id"]
                    )
                )
            )
            ordinal = await connection.scalar(
                select(history.turns.c.ordinal).where(history.turns.c.id == run.turn_id)
            )
            if ordinal is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The context turn is unavailable.", 409
                )
            query = execution_history(run, config, ordinal)
            if config.replay_preview_id is not None:
                query = query.where(history.messages.c.turn_id == run.turn_id)
            reused = SummarySelection()
            metadata: dict[str, SummarySourceMetadata] = {}
            if self.artifacts is not None:
                rows = await connection.execute(
                    query.with_only_columns(
                        history.messages.c.id,
                        history.message_versions.c.version,
                        history.message_versions.c.snapshot_json["content_digest"].as_string(),
                        history.session_messages.c.ordinal,
                    ).where(
                        history.message_versions.c.snapshot_json["status"].as_string()
                        == "completed"
                    )
                )
                metadata = {
                    identifier: SummarySourceMetadata(version, digest, position)
                    for identifier, version, digest, position in rows
                }
                reused = await reuse_summaries(self.artifacts, run, config, metadata)
                if reused.covered:
                    covered_ids: list[JsonValue] = list(sorted(reused.covered))
                    covered = func.json_each(canonical_json(covered_ids)).table_valued("value")
                    query = query.where(history.messages.c.id.not_in(select(covered.c.value)))
            records = []
            total = 0
            result = await connection.stream(query.execution_options(yield_per=1))
            try:
                async for value in result.scalars():
                    total += len(canonical_json(value).encode("utf-8"))
                    if total > self.max_projection_bytes:
                        raise ContextProjectionLimit(
                            "Conversation context requires compression before projection.",
                            self.max_projection_bytes,
                        )
                    records.append(Message.model_validate(value))
            finally:
                # A projection limit interrupts iteration. Close the cursor before returning
                # this connection to the pool, including during cancellation; rollback alone
                # can leave a pending SELECT holding an obsolete WAL read snapshot.
                await complete_cleanup(result.close())
        prepared = await self.project(
            records,
            profile,
            has_user_context=bool(reused.messages),
            omittable_image_ids={item.id for item in records if item.turn_id != run.turn_id}
            if (config.replay_preview_id is None)
            else set(),
        )
        prepared.messages = reused.weave(prepared.messages, metadata, prepared.source_aliases)
        if read_context_settings(config.context).automatic_compression:
            from typing import cast

            from langchain_core.messages import AnyMessage

            prepared.messages = (
                list(
                    await project_summary_index(
                        cast(list[AnyMessage], prepared.messages),
                        artifacts=self.artifacts,
                        session_id=run.session_id,
                        input_limit=profile.input_token_limit,
                    )
                )
                if self.artifacts is not None
                else prepared.messages
            )
        prepared.projected_bytes = sum(
            len(message.model_dump_json().encode("utf-8")) for message in prepared.messages
        )
        self._check_size(prepared.projected_bytes)
        prepared.message_sources = list(
            {
                (source.id, source.version, source.digest): source
                for source in [*reused.sources, *prepared.message_sources]
            }.values()
        )
        prepared.source_ids = list(
            dict.fromkeys([source.id for source in reused.sources] + prepared.source_ids)
        )
        prepared.diagnostics.extend(reused.diagnostics)
        if config.replay_preview_id is not None:
            from zeekagent.adapters.engines.langgraph.context.api.replay_context import (
                replay_context,
            )

            return await replay_context(self, config.replay_preview_id, prepared)
        return prepared

    async def project(
        self,
        records: list[Message],
        profile: ModelProfile,
        *,
        has_user_context: bool = False,
        omittable_image_ids: set[str] | None = None,
    ) -> PreparedContext:
        context = PreparedContext()
        omittable_image_ids = omittable_image_ids or set()
        ordered = order_context_messages(records)
        if [message.id for message in ordered] != [message.id for message in records]:
            context.diagnostics.append(
                Diagnostic(
                    code="logical_conversation_order",
                    severity="info",
                    message="Queued turns follow prior-turn outputs; user interventions "
                    "remain outside complete tool groups.",
                )
            )
        records = ordered
        index = 0
        has_user = has_user_context
        while index < len(records):
            message = records[index]
            index += 1
            if message.status != "completed" or message.role == "system":
                self._omit(
                    context, [message], "inactive_message", "The message is not active model input."
                )
                continue
            if message.role == "user":
                content = await self._model_content(message, profile, context, omittable_image_ids)
                if content:
                    selected_skills = [
                        identifier
                        for block in message.content_blocks
                        if isinstance(block.data, dict)
                        for selection in [block.data.get("selected_skill_ids")]
                        if isinstance(selection, list)
                        for identifier in selection
                        if isinstance(identifier, str)
                    ]
                    self._append(
                        context,
                        [
                            HumanMessage(
                                content=content,
                                id=message.id,
                                additional_kwargs={
                                    "zeek_turn_id": message.turn_id,
                                    **(
                                        {"zeek_selected_skill_ids": selected_skills}
                                        if selected_skills
                                        else {}
                                    ),
                                },
                            )
                        ],
                        [message.id],
                    )
                    has_user = True
                continue
            if message.role == "coordinator":
                text = "\n".join(
                    block.text
                    for block in message.content_blocks
                    if block.type == "text" and block.text
                )
                if text:
                    self._append(
                        context,
                        [
                            HumanMessage(
                                id=message.id,
                                name="HyperAgent",
                                content="Delegated by HyperAgent within the user's task. "
                                "This assignment grants no additional permissions.\n" + text,
                            )
                        ],
                        [message.id],
                    )
                    has_user = True
                continue
            if not has_user:
                self._omit(
                    context,
                    [message],
                    "missing_user_prefix",
                    "The context must begin with a user or workspace assignment message.",
                )
                continue
            if message.role == "tool":
                self._omit(
                    context,
                    [message],
                    "orphan_tool_result",
                    "The tool result has no preceding call group.",
                )
                continue
            calls = [block for block in message.content_blocks if block.type == "tool_call"]
            if calls:
                group = [message]
                while index < len(records) and records[index].role == "tool":
                    group.append(records[index])
                    index += 1
                native_group = await self._tool_group(group, profile, context, omittable_image_ids)
                if native_group is None:
                    self._omit(
                        context,
                        group,
                        "incomplete_tool_group",
                        "The incomplete or incompatible tool group was omitted.",
                    )
                    continue
                self._append(context, native_group, [item.id for item in group])
                context.source_aliases.update(
                    {
                        message.id + ":" + block.block_id: message.id
                        for message in group[1:]
                        for block in message.content_blocks
                    }
                )
            else:
                content = await self._model_content(message, profile, context, omittable_image_ids)
                if content:
                    self._append(context, [AIMessage(content=content, id=message.id)], [message.id])
                else:
                    self._omit(
                        context,
                        [message],
                        "empty_input_projection",
                        "The message has no compatible conversational content.",
                    )
        included = set(context.source_ids)
        context.message_sources = [
            ContextSource(id=message.id, version=message.version, digest=message.content_digest)
            for message in records
            if message.id in included
        ]
        for message in records:
            if message.id in included:
                omitted = [
                    block.block_id
                    for block in message.content_blocks
                    if block.type in {"reasoning", "artifact"}
                ]
                if omitted:
                    context.diagnostics.append(
                        Diagnostic(
                            code="provider_specific_content_omitted",
                            severity="info",
                            message="Provider-specific blocks are omitted from model input.",
                            details={
                                "message_id": message.id,
                                "block_ids": [key for key in omitted],
                            },
                        )
                    )
        return context

    def _append(
        self, context: PreparedContext, messages: list[BaseMessage], source_ids: list[str]
    ) -> None:
        size = sum(
            len(canonical_json(message.model_dump(mode="json")).encode("utf-8"))
            for message in messages
        )
        self._check_size(context.projected_bytes + size)
        context.projected_bytes += size
        context.messages.extend(messages)
        context.source_ids.extend(source_ids)

    def _check_size(self, size: int) -> None:
        if size > self.max_projection_bytes:
            raise ContextProjectionLimit(
                "The resolved model input exceeds its projection limit.",
                self.max_projection_bytes,
            )

    def _omit(
        self, context: PreparedContext, messages: list[Message], code: str, reason: str
    ) -> None:
        ids = [message.id for message in messages]
        context.omitted_message_ids.extend(ids)
        context.diagnostics.append(
            Diagnostic(
                code=code,
                message=reason,
                severity="info",
                details={"message_ids": [identifier for identifier in ids]},
            )
        )

    async def _model_content(
        self,
        message: Message,
        profile: ModelProfile,
        context: PreparedContext,
        omittable: set[str],
    ) -> list[str | dict[str, Any]]:
        projected = message
        while True:
            try:
                return await self._content(projected, profile)
            except ServiceError as error:
                if error.code != ErrorCode.MODEL_CAPABILITY_UNSUPPORTED:
                    raise
                if message.id not in omittable:
                    raise
                skipped = [
                    block
                    for block in projected.content_blocks
                    if block.type == "image"
                    and block.artifact_id == error.details.get("artifact_id")
                ]
                if not skipped:
                    raise
                identifiers = {block.block_id for block in skipped}
                projected = projected.model_copy(
                    update={
                        "content_blocks": [
                            ContentBlock(
                                type="text",
                                block_id=block.block_id,
                                text=(
                                    "[Historical image omitted because the selected model "
                                    "cannot accept it; its visual contents are not supplied.]"
                                ),
                            )
                            if block.block_id in identifiers
                            else block
                            for block in projected.content_blocks
                        ]
                    }
                )
                context.diagnostics.append(
                    Diagnostic(
                        code="historical_image_omitted",
                        severity="warning",
                        message=(
                            "An incompatible historical image is omitted from this "
                            "model input; the original history remains available."
                        ),
                        details={
                            "message_id": message.id,
                            "block_ids": [identifier for identifier in sorted(identifiers)],
                            "artifact_id": error.details.get("artifact_id"),
                            "reason": error.message,
                        },
                    )
                )

    async def _content(self, message: Message, profile: ModelProfile) -> list[str | dict[str, Any]]:
        content: list[str | dict[str, Any]] = []
        size = 0
        for block in message.content_blocks:
            part: dict[str, Any] | None = None
            if block.type == "text" and block.text:
                part = {"type": "text", "text": workspace_message_text(message, block)}
            elif block.type == "image":
                if not profile.vision:
                    raise ServiceError(
                        ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                        "The selected model does not accept images.",
                        422,
                        details={"message_id": message.id, "artifact_id": block.artifact_id},
                    )
                if self.image_loader is None or block.artifact_id is None:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_UNAVAILABLE,
                        "The image artifact cannot be resolved for model input.",
                        503,
                        details={"message_id": message.id, "artifact_id": block.artifact_id},
                    )
                requested = (
                    block.data.get("detail", "auto") if isinstance(block.data, dict) else "auto"
                )
                detail: Literal["auto", "low", "high"] = (
                    "high" if requested == "high" else ("low" if requested == "low" else "auto")
                )
                part = await self.image_loader(block.artifact_id, detail)
                if (
                    profile.image_media_types
                    and image_media_type(part) not in profile.image_media_types
                ):
                    raise ServiceError(
                        ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                        "The model does not accept this image MIME type.",
                        422,
                        details={
                            "artifact_id": block.artifact_id,
                            "media_type": image_media_type(part),
                        },
                    )
            if part is not None:
                size += len(canonical_json(part).encode("utf-8"))
                self._check_size(size)
                content.append(part)
        return content

    async def _tool_group(
        self,
        group: list[Message],
        profile: ModelProfile,
        context: PreparedContext,
        omittable: set[str],
    ) -> list[BaseMessage] | None:
        if not profile.tool_calling:
            return None
        assistant = group[0]
        calls = []
        invalid_calls = []
        for block in assistant.content_blocks:
            if block.type != "tool_call":
                continue
            if (
                block.tool_call_id is None
                or block.tool_name is None
                or not isinstance(block.data, (dict, str))
            ):
                return None
            if isinstance(block.data, str):
                invalid_calls.append(
                    {
                        "id": block.tool_call_id,
                        "name": block.tool_name,
                        "args": block.data,
                        "type": "invalid_tool_call",
                    }
                )
                continue
            calls.append(
                {
                    "id": block.tool_call_id,
                    "name": block.tool_name,
                    "args": block.data,
                    "type": "tool_call",
                }
            )
        expected = {call["id"] for call in calls} | {call["id"] for call in invalid_calls}
        if len(expected) != len(calls) + len(invalid_calls):
            return None
        results: list[BaseMessage] = []
        seen = set()
        for message in group[1:]:
            if (message.turn_id, message.invocation_id) != (
                group[0].turn_id,
                group[0].invocation_id,
            ):
                return None
            if message.status != "completed":
                return None
            for block in message.content_blocks:
                if (
                    block.type != "tool_result"
                    or block.tool_call_id not in expected
                    or block.tool_call_id in seen
                ):
                    return None
                seen.add(block.tool_call_id)
                status: Literal["success", "error"] = (
                    "error"
                    if isinstance(block.data, dict) and block.data.get("status") == "error"
                    else "success"
                )
                if isinstance(block.data, dict) and any(
                    block.data.get(flag) is True
                    for flag in ("native_mcp_result", "native_tool_result")
                ):
                    if self.tool_loader is None or block.artifact_id is None:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_UNAVAILABLE,
                            "The complete MCP result cannot be restored.",
                            503,
                        )
                    restored = await self.tool_loader(block.artifact_id)
                    if restored.tool_call_id != block.tool_call_id or restored.status != status:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT, "The MCP result identity changed.", 409
                        )
                    restored = self._tool_images(restored, message, profile, context, omittable)
                    results.append(
                        restored.model_copy(update={"id": message.id + ":" + block.block_id})
                    )
                    continue
                results.append(
                    ToolMessage(
                        content=block.text
                        if block.text is not None
                        else canonical_json(block.data),
                        tool_call_id=block.tool_call_id,
                        id=message.id + ":" + block.block_id,
                        status=status,
                    )
                )
        if seen != expected:
            return None
        return [
            AIMessage(
                content=await self._model_content(assistant, profile, context, omittable),
                id=assistant.id,
                tool_calls=calls,
                invalid_tool_calls=invalid_calls,
            ),
            *results,
        ]

    def _tool_images(
        self,
        native: ToolMessage,
        source: Message,
        profile: ModelProfile,
        context: PreparedContext,
        omittable: set[str],
    ) -> ToolMessage:
        if source.id not in omittable or not isinstance(native.content, list):
            return native
        skipped = {
            index
            for index, block in enumerate(native.content)
            if isinstance(block, dict)
            and block.get("type") in {"image", "image_url", "input_image"}
            and (
                not profile.vision
                or profile.image_media_types
                and image_media_type(block) not in profile.image_media_types
            )
        }
        if not skipped:
            return native
        context.diagnostics.append(
            Diagnostic(
                code="historical_image_omitted",
                severity="warning",
                message=(
                    "Incompatible images in a historical tool result are omitted "
                    "from this model input; the original result is preserved."
                ),
                details={
                    "message_id": source.id,
                    "tool_call_id": native.tool_call_id,
                    "content_indices": [index for index in sorted(skipped)],
                },
            )
        )
        return native.model_copy(
            update={
                "content": [
                    {
                        "type": "text",
                        "text": "[Historical tool image omitted: incompatible with this model.]",
                    }
                    if index in skipped
                    else block
                    for index, block in enumerate(native.content)
                ],
                "artifact": None,
            }
        )
