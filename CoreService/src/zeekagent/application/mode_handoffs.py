"""Service-owned preparation, draining, and atomic strategy handoff."""

import asyncio
import logging
from contextlib import suppress
from typing import Any
from weakref import WeakValueDictionary

from sqlalchemy import insert, select, update

from zeekagent.application.mode_handoff_commit import commit_handoff
from zeekagent.application.mode_handoff_configuration import target_configuration
from zeekagent.application.runs import RunService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mode_handoffs import ModeSwitch, RunModeSwitch
from zeekagent.domain.runs import TERMINAL_STATUSES, RunConfiguration
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.persistence.command_publications import pending_command_publications
from zeekagent.persistence.mode_handoff_repository import get_switch, save_switch
from zeekagent.persistence.mode_handoff_tables import mode_handoffs
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.process_tables import processes
from zeekagent.persistence.run_repository import check_identity, run_record, run_row, save_run
from zeekagent.persistence.run_tables import runs as run_table
from zeekagent.persistence.transactions import MutationResult, Transaction

logger = logging.getLogger(__name__)


class ModeSwitchService:
    def __init__(self, runs: RunService, saver: Any, driver: Any) -> None:
        self.runs, self.database, self.saver, self.driver = runs, runs.database, saver, driver
        self.worker: asyncio.Task[None] | None = None
        self.wake = asyncio.Event()
        self.locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    async def get(self, run_id: str) -> ModeSwitch | None:
        async with self.database.engine.connect() as connection:
            await run_row(connection, run_id)
            return await get_switch(connection, run_id)

    async def request(
        self, run_id: str, request: RunModeSwitch, version: int, key: str
    ) -> MutationResult:
        if request.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree.", 422
            )
        prepared: RunConfiguration | None = None
        prepared_digest: str | None = None

        async def prepare() -> None:
            nonlocal prepared, prepared_digest
            source = await self.runs.get(run_id)
            check_identity(source, version=version, generation=request.expected_generation)
            prepared_digest = source.config_digest
            prepared = await target_configuration(self.runs, source, request.target_mode)

        async def create(transaction: Transaction) -> MutationResult:
            previous = await get_switch(transaction.connection, run_id)
            if previous is not None and previous.status != "failed":
                if previous.target_mode != request.target_mode:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "An execution already has a different handoff request.",
                        409,
                    )
                return self.response(previous)
            source = run_record(await run_row(transaction.connection, run_id))
            check_identity(source, generation=request.expected_generation)
            if source.config_digest != prepared_digest:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The frozen source configuration changed during preparation.",
                    409,
                )
            assert prepared is not None
            if (
                source.status in TERMINAL_STATUSES
                or source.status == "cancelling"
                or prepared.development_epoch is None
                or prepared.workflow is not None
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Only an unfinished modern development execution can change strategy.",
                    409,
                )
            if source.mode == request.target_mode:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "The requested strategy is already active.", 422
                )
            now = utc_now()
            assert prepared.development_id is not None
            if previous is not None:
                retried = await save_switch(
                    transaction.connection,
                    previous,
                    status="preparing",
                    source_generation=source.generation,
                    target_mode=request.target_mode,
                    reason=None,
                )
                await transaction.connection.execute(
                    update(mode_handoffs)
                    .where(mode_handoffs.c.id == retried.id)
                    .values(target_configuration=prepared.model_dump(mode="json"))
                )
                return self.response(retried)
            switch = ModeSwitch(
                id=new_id("mode_switch"),
                created_at=now,
                updated_at=now,
                source_run_id=source.id,
                source_generation=source.generation,
                session_id=source.session_id,
                development_id=prepared.development_id,
                target_mode=request.target_mode,
            )
            await transaction.connection.execute(
                insert(mode_handoffs).values(
                    id=switch.id,
                    version=1,
                    source_run_id=source.id,
                    session_id=source.session_id,
                    development_id=switch.development_id,
                    status=switch.status,
                    target_configuration=prepared.model_dump(mode="json"),
                    snapshot_json=switch.model_dump(mode="json"),
                )
            )
            return self.response(switch)

        result = await self.database.mutate(
            "POST",
            f"/api/v1/runs/{run_id}/switch-mode",
            key,
            request.model_dump(mode="json"),
            create,
            prepare=prepare,
            semantic_headers={"If-Match": f'"{version}"'},
        )
        self.wake.set()
        return result

    @staticmethod
    def response(switch: ModeSwitch) -> MutationResult:
        return MutationResult(
            status_code=202,
            body=switch.model_dump(mode="json"),
            headers={
                "ETag": f'"{switch.version}"',
                "Location": f"/api/v1/runs/{switch.source_run_id}/mode-switch",
            },
        )

    async def advance(self, run_id: str) -> None:
        try:
            await self._advance(run_id)
        except ServiceError as error:
            async with self.database.transaction() as transaction:
                current = await get_switch(transaction.connection, run_id)
                if current is not None and current.status not in {"completed", "failed"}:
                    await save_switch(
                        transaction.connection,
                        current,
                        status="recovery_required",
                        reason=error.message,
                    )

    async def _advance(self, run_id: str) -> None:
        async with self.locks.setdefault(run_id, asyncio.Lock()):
            async with self.database.transaction() as transaction:
                connection = transaction.connection
                switch = await get_switch(connection, run_id)
                if switch is None or switch.status == "failed":
                    return
                if switch.status == "completed":
                    await self._release_answered(transaction, switch)
                    return
                source = run_record(await run_row(connection, run_id))
                if source.generation != switch.source_generation:
                    await save_switch(
                        connection,
                        switch,
                        status="failed",
                        reason="The source generation changed before handoff.",
                    )
                    return
                if source.status in TERMINAL_STATUSES or source.status == "cancelling":
                    await save_switch(
                        connection,
                        switch,
                        status="failed",
                        reason="The source execution ended or was cancelled before handoff.",
                    )
                    return
                active_processes = list(
                    await connection.execute(
                        select(processes.c.id, processes.c.status).where(
                            processes.c.run_id == run_id,
                            processes.c.status.in_(
                                ["starting", "running", "stopping", "recovery_required"]
                            ),
                        )
                    )
                )
                unknown = await connection.scalar(
                    select(operations.c.id)
                    .where(operations.c.run_id == run_id, operations.c.status == "unknown")
                    .limit(1)
                )
                if unknown or any(item.status == "recovery_required" for item in active_processes):
                    await save_switch(
                        connection,
                        switch,
                        status="recovery_required",
                        pending_process_ids=[item.id for item in active_processes],
                        reason="Reconcile uncertain effects before transferring execution.",
                    )
                    return
                if active_processes:
                    await save_switch(
                        connection,
                        switch,
                        status="waiting_processes",
                        pending_process_ids=[item.id for item in active_processes],
                        reason="Waiting for commands to finish; they have not been stopped.",
                    )
                    return
                if run_id in self.driver.controls or self.driver.task_scheduler.has_workers(run_id):
                    await save_switch(
                        connection,
                        switch,
                        status="draining",
                        reason="Waiting for the current execution boundary.",
                    )
                    return
                if await pending_command_publications(connection, run_id):
                    await save_switch(
                        connection,
                        switch,
                        status="recovery_required",
                        reason="A completed command still has unpublished output. Resume its "
                        "saved publication before switching; the command must not run again.",
                    )
                    return
                pending_effect = await connection.scalar(
                    select(operations.c.id)
                    .where(operations.c.run_id == run_id, operations.c.status == "running")
                    .limit(1)
                )
                if pending_effect:
                    await save_switch(
                        connection,
                        switch,
                        status="recovery_required",
                        reason="An unfinished effect has no live worker; reconcile its receipt.",
                    )
                    return
                value = await connection.scalar(
                    select(mode_handoffs.c.target_configuration).where(
                        mode_handoffs.c.id == switch.id
                    )
                )
                saved_state: dict[str, Any] = {}
                if source.checkpoint_ref is not None:
                    reference = source.checkpoint_ref
                    saved = await self.saver.aget_tuple(
                        {
                            "configurable": {
                                "thread_id": reference.thread_id,
                                "checkpoint_ns": reference.checkpoint_ns,
                                "checkpoint_id": reference.checkpoint_id,
                            }
                        }
                    )
                    if saved is None:
                        await save_switch(
                            connection,
                            switch,
                            status="recovery_required",
                            reason="The confirmed source checkpoint is unavailable.",
                        )
                        return
                    saved_state = saved.checkpoint["channel_values"]
                try:
                    await commit_handoff(
                        self.runs,
                        transaction,
                        switch,
                        source,
                        RunConfiguration.model_validate(value),
                        saved_state,
                    )
                except ServiceError as error:
                    # A commit exception must roll back its partial business transaction.
                    raise error

    async def _release_answered(self, transaction: Transaction, switch: ModeSwitch) -> None:
        from zeekagent.application.mode_handoff_inputs import pending_ready
        from zeekagent.persistence.conversation_tables import sessions

        if switch.target_run_id is None:
            return
        target = run_record(await run_row(transaction.connection, switch.target_run_id))
        if target.checkpoint_ref is not None or target.status not in {
            "waiting_input",
            "waiting_approval",
        }:
            return
        if not await pending_ready(transaction.connection, target.id):
            return
        await save_run(
            transaction, target.model_copy(update={"status": "queued"}), slot_session_id=None
        )
        await transaction.connection.execute(
            update(sessions)
            .where(sessions.c.id == target.session_id, sessions.c.active_run_id == target.id)
            .values(
                active_run_id=None, version=sessions.c.version + 1, updated_at=utc_now().isoformat()
            )
        )

    async def start(self) -> None:
        if self.worker is not None:
            raise RuntimeError("Mode handoff worker is already started.")
        self.worker = asyncio.create_task(self._loop(), name="mode-handoffs")

    async def close(self) -> None:
        if self.worker is not None:
            self.worker.cancel()
            with suppress(asyncio.CancelledError):
                await self.worker
            self.worker = None

    async def _loop(self) -> None:
        while True:
            self.wake.clear()
            async with self.database.engine.connect() as connection:
                pending = list(
                    await connection.scalars(
                        select(mode_handoffs.c.source_run_id).where(
                            mode_handoffs.c.status.not_in(["completed", "failed"])
                            | (
                                (mode_handoffs.c.status == "completed")
                                & select(run_table.c.id)
                                .where(
                                    run_table.c.id
                                    == mode_handoffs.c.snapshot_json["target_run_id"].as_string(),
                                    run_table.c.status.in_(["waiting_input", "waiting_approval"]),
                                    run_table.c.snapshot_json["checkpoint_ref"]
                                    .as_string()
                                    .is_(None),
                                )
                                .exists()
                            )
                        )
                    )
                )
            for identifier in pending:
                try:
                    await self.advance(identifier)
                except Exception:
                    logger.exception(
                        "Strategy handoff requires reconciliation.", extra={"run_id": identifier}
                    )
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=0.5)
            except TimeoutError:
                pass
