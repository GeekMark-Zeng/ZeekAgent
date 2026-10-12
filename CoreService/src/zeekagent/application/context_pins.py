"""Select complete historical messages without changing their content or model provenance."""

from typing import Any

from langchain_core.messages.utils import count_tokens_approximately
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.sqlite import insert

from zeekagent.application.artifacts import ArtifactService
from zeekagent.domain.context_pins import ContextPins, ContextPinsUpdate
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.resources import Message
from zeekagent.domain.serialization import content_digest
from zeekagent.persistence import conversation_tables as history
from zeekagent.persistence.context_pin_tables import context_pin_sets
from zeekagent.persistence.execution_repository import nested_invocation_ids
from zeekagent.persistence.history_queries import message_view
from zeekagent.persistence.operation_tables import retention_pins
from zeekagent.persistence.transactions import Database, MutationResult, Transaction
from zeekagent.runtime.context import ContextAssembler
from zeekagent.runtime.context_order import order_context_messages
from zeekagent.runtime.mcp_content import McpResultLoader


class ContextPinService:
    def __init__(self, database: Database, artifacts: ArtifactService) -> None:
        self.database, self.artifacts = database, artifacts

    async def prepare(self, session_id: str, requested: list[str] | None = None) -> ContextPins:
        inherited = requested is None
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            session = (
                (
                    await connection.execute(
                        select(history.sessions).where(history.sessions.c.id == session_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if session is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
            epoch, version = session["context_epoch"], session["pin_version"]
            existing = await connection.scalar(
                select(context_pin_sets.c.snapshot_json).where(
                    context_pin_sets.c.session_id == session_id,
                    context_pin_sets.c.context_epoch == epoch,
                )
            )
            if requested is None and existing is not None:
                return ContextPins.model_validate({**existing, "version": version})
            nested = nested_invocation_ids()
            rows = list(
                await connection.scalars(
                    message_view(session_id).where(
                        history.session_messages.c.context_epoch == epoch
                    )
                )
            )
            child_ids = set(await connection.scalars(nested))
            records = [
                Message.model_validate(row)
                for row in rows
                if row.get("invocation_id") not in child_ids
            ]
            if requested is None:
                requested = list(
                    await connection.scalars(
                        select(history.session_messages.c.message_id).where(
                            history.session_messages.c.session_id == session_id,
                            history.session_messages.c.context_epoch == epoch,
                            history.session_messages.c.pinned.is_(True),
                        )
                    )
                )
        profile = ModelProfile(
            name="pin-estimate",
            context_window_tokens=2**31,
            max_output_tokens=1,
            vision=True,
            tool_calling=True,
            structured_output=True,
        )
        if not requested:
            return ContextPins(
                version=version,
                context_epoch=epoch,
                message_ids=[],
                requested_message_ids=[],
                estimated_tokens=0,
            )
        records = order_context_messages(records)
        prepared = await ContextAssembler(
            self.database,
            image_loader=self.artifacts.image_input,
            tool_loader=McpResultLoader(self.artifacts),
        ).project(records, profile)
        eligible = set(prepared.source_ids)
        if not inherited and not set(requested) <= eligible:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Pins require completed, current-epoch main-conversation messages "
                "with complete tool groups.",
                409,
                details={
                    "unavailable_message_ids": [item for item in sorted(set(requested) - eligible)]
                },
            )
        selected = set(requested) & eligible
        index = 0
        while index < len(records):
            message = records[index]
            index += 1
            if message.role != "assistant" or not any(
                block.type == "tool_call" for block in message.content_blocks
            ):
                continue
            group = [message.id]
            while index < len(records) and records[index].role == "tool":
                group.append(records[index].id)
                index += 1
            if selected.intersection(group):
                selected.update(group)
        native = [
            message
            for message in prepared.messages
            if prepared.source_aliases.get(message.id or "", message.id) in selected
        ]
        return ContextPins(
            version=version,
            context_epoch=epoch,
            message_ids=[message.id for message in records if message.id in selected],
            requested_message_ids=requested,
            excluded_message_ids=sorted(set(requested) - eligible),
            message_sources=[
                source for source in prepared.message_sources if source.id in selected
            ],
            estimated_tokens=int(count_tokens_approximately(native)),
        )

    async def replace(
        self, session_id: str, request: ContextPinsUpdate, version: int, key: str
    ) -> MutationResult:
        prepared: ContextPins | None = None

        async def prepare() -> None:
            nonlocal prepared
            prepared = await self.prepare(session_id, request.message_ids)

        async def replace(transaction: Transaction) -> MutationResult:
            assert prepared is not None
            session = (
                (
                    await transaction.connection.execute(
                        select(history.sessions).where(history.sessions.c.id == session_id)
                    )
                )
                .mappings()
                .one()
            )
            if session["archived_at"] is not None:
                raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The session is archived.", 409)
            if (
                session["pin_version"] != version
                or prepared.version != version
                or session["context_epoch"] != prepared.context_epoch
            ):
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The pin selection changed.", 412)
            current_sources = list(
                await transaction.connection.scalars(
                    message_view(session_id).where(
                        history.session_messages.c.message_id.in_(prepared.message_ids)
                    )
                )
            )
            expected = {
                source.id: (source.version, source.digest) for source in prepared.message_sources
            }
            if {
                value["id"]: (value["version"], value["content_digest"])
                for value in current_sources
            } != expected:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "A selected message changed during pin preparation.",
                    409,
                )
            saved = prepared.model_copy(update={"version": version + 1})
            await transaction.connection.execute(
                update(history.sessions)
                .where(history.sessions.c.id == session_id)
                .values(pin_version=saved.version)
            )
            payload: dict[str, Any] = saved.model_dump(mode="json")
            await transaction.connection.execute(
                insert(context_pin_sets)
                .values(
                    session_id=session_id, context_epoch=saved.context_epoch, snapshot_json=payload
                )
                .on_conflict_do_update(
                    index_elements=[
                        context_pin_sets.c.session_id,
                        context_pin_sets.c.context_epoch,
                    ],
                    set_={"snapshot_json": payload},
                )
            )
            scope = (history.session_messages.c.session_id == session_id) & (
                history.session_messages.c.context_epoch == saved.context_epoch
            )
            await transaction.connection.execute(
                update(history.session_messages).where(scope).values(pinned=False)
            )
            if saved.message_ids:
                await transaction.connection.execute(
                    update(history.session_messages)
                    .where(scope, history.session_messages.c.message_id.in_(saved.message_ids))
                    .values(pinned=True)
                )
            owner = session_id + ":" + str(saved.context_epoch)
            await transaction.connection.execute(
                delete(retention_pins).where(
                    retention_pins.c.owner_kind == "context_pin", retention_pins.c.owner_id == owner
                )
            )
            for source in saved.message_sources:
                await transaction.connection.execute(
                    insert(retention_pins)
                    .values(
                        target_kind="message_version",
                        target_id=source.id + ":" + str(source.version),
                        owner_kind="context_pin",
                        owner_id=session_id + ":" + str(saved.context_epoch),
                        reason="Pinned conversation source",
                    )
                    .on_conflict_do_nothing()
                )
            await transaction.append_event(
                EventDraft(
                    type="configuration.changed",
                    session_id=session_id,
                    payload={
                        "resource_kind": "context_pins",
                        "resource_id": session_id,
                        "version": saved.version,
                        "config_digest": content_digest(saved.model_dump(mode="json")),
                    },
                )
            )
            return MutationResult(
                status_code=200, body=payload, headers={"ETag": f'"{saved.version}"'}
            )

        return await self.database.mutate(
            "PUT",
            f"/api/v1/sessions/{session_id}/context/pins",
            key,
            request.model_dump(mode="json"),
            replace,
            prepare=prepare,
            semantic_headers={"If-Match": f'"{version}"'},
        )
