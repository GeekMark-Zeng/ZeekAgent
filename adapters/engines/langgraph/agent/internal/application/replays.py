"""Admit explicit historical branches as new runs while retaining the original thread."""

from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.engines.langgraph.agent.api.runs import RunService
from zeekagent.adapters.engines.langgraph.agent.internal.application.checkpoints import (
    CheckpointService,
    checkpoint_key,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.replay_files import (
    capture_replay_files,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.replay_inputs import (
    freeze_replay_input,
)
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import WorkingCopyService
from zeekagent.adapters.storage.api import conversation_tables as history
from zeekagent.adapters.storage.api import run_tables as tables
from zeekagent.adapters.storage.api.checkpoint_retention import require_checkpoint
from zeekagent.adapters.storage.api.history_queries import coordinator_started_turn
from zeekagent.adapters.storage.api.hyperagent import (
    control_boundary,
    replace_assignment,
    require_control_boundary,
    turn_settings,
)
from zeekagent.adapters.storage.api.operation_tables import operations, retention_pins
from zeekagent.adapters.storage.api.replay_eligibility import replay_guard
from zeekagent.adapters.storage.api.replay_tables import replay_previews
from zeekagent.adapters.storage.api.resource_records import session_record
from zeekagent.adapters.storage.api.resource_scope import require_session
from zeekagent.adapters.storage.api.run_repository import (
    accepted,
    check_identity,
    run_event,
    run_record,
    run_row,
)
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.replays import PreparedReplayRequest, ResumePreview
from zeekagent.domain.resources import UserInput
from zeekagent.domain.run_resume import RunResume
from zeekagent.domain.runs import Run, TurnCreate
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.kernel.planning.managed_turns import prepare_receiver
from zeekagent.ports.api.run_model_routes import (
    require_configuration_routes,
    require_receiver_capabilities,
)


class ReplayService:
    def __init__(
        self, runs: RunService, checkpoints: CheckpointService, copies: WorkingCopyService
    ) -> None:
        self.runs, self.checkpoints, self.copies = runs, checkpoints, copies
        self.database = runs.database

    async def preview(
        self, identifier: str, request: PreparedReplayRequest, key: str
    ) -> MutationResult:
        path = f"/api/v1/runs/{identifier}/resume-previews"
        body = request.model_dump(mode="json")
        cached = await self.database.replay("POST", path, key, body)
        if cached is not None:
            return cached
        run = await self.runs.get(identifier)
        check_identity(
            run, version=request.expected_version, generation=request.expected_generation
        )
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            boundary = await control_boundary(connection, run)
            session = await replay_guard(connection, run)
            prior = list(
                (
                    await connection.scalars(
                        select(operations.c.snapshot_json)
                        .where(operations.c.run_id == run.id)
                        .order_by(operations.c.id)
                    )
                ).all()
            )
        saved = await self.checkpoints.owned(run, request.checkpoint_ref)
        configuration = await self.runs.configuration(run.id)
        payload = await freeze_replay_input(
            self.database, self.copies.artifacts, run, configuration, saved
        )
        identifier = new_id("replay_preview")
        baseline = saved.checkpoint["channel_values"].get("verification_baseline")
        files = await capture_replay_files(
            self.copies, session["working_copy_id"], baseline, identifier
        )
        payload.update(
            {"files": files, "baseline": baseline, "session_version": session["version"]}
        )
        if boundary is not None:
            payload["management_boundary"] = boundary
        public = ResumePreview(
            id=identifier,
            preview_id=identifier,
            created_at=utc_now(),
            updated_at=utc_now(),
            side_effects=prior,
            source_run_id=run.id,
            source_version=run.version,
            session_id=run.session_id,
            checkpoint_ref=request.checkpoint_ref,
            checkpoint_generation=saved.checkpoint["channel_values"]["generation"],
            impact_digest=content_digest(
                {
                    "checkpoint": request.checkpoint_ref.model_dump(mode="json"),
                    "payload": payload,
                    "operations": prior,
                }
            ),
            expires_at=utc_now() + timedelta(seconds=self.runs.settings.forks.preview_ttl_seconds),
            **{name: value for name, value in files.items() if name != "digest"},
            prior_operation_ids=[item["id"] for item in prior],
            warnings=[
                "Nodes after the selected root checkpoint may execute again, "
                "including tools and external effects.",
                "Existing approvals and answers are not transferred; "
                "current permission limits still apply.",
                "File differences compare a saved baseline with the current copy, "
                "not an exact checkpoint filesystem image.",
            ],
        )

        async def save(transaction: Transaction) -> MutationResult:
            await require_checkpoint(transaction.connection, public.checkpoint_ref)
            current = run_record(await run_row(transaction.connection, run.id))
            check_identity(current, version=run.version, generation=run.generation)
            await require_control_boundary(transaction.connection, current, boundary)
            current_session = await replay_guard(transaction.connection, current)
            if current_session["version"] != session["version"]:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The session changed during preview.", 412
                )
            await transaction.connection.execute(
                insert(replay_previews).values(
                    id=identifier,
                    source_run_id=run.id,
                    expires_at=public.expires_at.isoformat(),
                    snapshot_json=public.model_dump(mode="json"),
                    payload_json=payload,
                )
            )
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="checkpoint",
                    target_id=checkpoint_key(public.checkpoint_ref),
                    owner_kind="replay_preview",
                    owner_id=identifier,
                    reason="Frozen historical replay boundary",
                )
            )
            for source in payload["message_sources"]:
                await transaction.connection.execute(
                    insert(retention_pins)
                    .values(
                        target_kind="message_version",
                        target_id=source["id"] + ":" + str(source["version"]),
                        owner_kind="replay_preview",
                        owner_id=identifier,
                        reason="Frozen replay message source",
                    )
                    .on_conflict_do_nothing()
                )
            for artifact_id in payload["artifact_ids"]:
                await transaction.connection.execute(
                    insert(retention_pins)
                    .values(
                        target_kind="artifact",
                        target_id=artifact_id,
                        owner_kind="replay_preview",
                        owner_id=identifier,
                        reason="Frozen replay attachment",
                    )
                    .on_conflict_do_nothing()
                )
            return MutationResult(
                status_code=201, body=public.model_dump(mode="json"), headers={"ETag": '"1"'}
            )

        return await self.database.mutate("POST", path, key, body, save)

    async def resume(
        self, identifier: str, request: RunResume, version: int, key: str
    ) -> MutationResult:
        if (
            request.action != "replay"
            or request.expected_version != version
            or request.resume_values
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Replay requires matching versions and no inherited resume values.",
                422,
            )
        path = f"/api/v1/runs/{identifier}/resume"
        body = request.model_dump(mode="json")
        headers = {"If-Match": f'"{version}"'}
        cached = await self.database.replay("POST", path, key, body, semantic_headers=headers)
        if cached is not None:
            return cached
        async with self.database.engine.connect() as connection:
            saved_preview = (
                (
                    await connection.execute(
                        select(replay_previews).where(
                            replay_previews.c.id == request.preview_id,
                            replay_previews.c.source_run_id == identifier,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
        if saved_preview is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Replay preview not found.", 404)
        preview = ResumePreview.model_validate(saved_preview["snapshot_json"])
        payload = saved_preview["payload_json"]
        if preview.expires_at <= utc_now():
            raise ServiceError(ErrorCode.SNAPSHOT_EXPIRED, "The replay preview expired.", 410)
        if (
            preview.impact_digest != request.impact_digest
            or preview.checkpoint_ref != request.checkpoint_ref
            or preview.source_version != version
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The request does not match the frozen replay preview.",
                409,
            )
        source = await self.runs.get(identifier)
        check_identity(source, version=version, generation=request.expected_generation)
        await self.checkpoints.owned(source, request.checkpoint_ref)
        files = await capture_replay_files(
            self.copies, preview.working_copy_id, payload["baseline"], preview.id, publish=False
        )
        if files["digest"] != payload["files"]["digest"]:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Working copy files changed; create a new replay preview.",
                409,
            )
        configuration = await self.runs.configuration(source.id)
        if source.execution_limit and source.development_id:
            async with self.database.engine.connect() as conn:
                await conn.exec_driver_sql("BEGIN")
                target = await turn_settings(conn, source.session_id, source.development_id)
                resource = session_record(await require_session(conn, source.session_id))
            if target and target.revision > 1:
                if self.runs.prepare_configuration is None:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_UNAVAILABLE, "The work-item model is unavailable.", 503
                    )
                original = await self.runs.history.get_turn(source.turn_id)
                resolved = await prepare_receiver(
                    self.runs.prepare_configuration,
                    resource,
                    TurnCreate(input=original.input),
                    target.preferences,
                    target.routes,
                )
                configuration = configuration.model_copy(
                    update={
                        "model_ref": resolved.model_ref,
                        "model_binding": resolved.model_binding,
                        "fallback_bindings": resolved.fallback_bindings,
                    }
                )
                require_configuration_routes(configuration, target.routes)
                require_receiver_capabilities(
                    configuration, tools=target.needs_tools, image_types=target.image_types
                )

        async def admit(transaction: Transaction) -> MutationResult:
            current = run_record(await run_row(transaction.connection, source.id))
            check_identity(current, version=version, generation=request.expected_generation)
            await require_control_boundary(
                transaction.connection, current, payload.get("management_boundary")
            )
            session = await replay_guard(transaction.connection, current)
            if (
                session["version"] != payload["session_version"]
                or session["working_copy_id"] != preview.working_copy_id
            ):
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The session changed after preview.", 412
                )
            from zeekagent.adapters.storage.api.run_access import read_run_access

            _, inherited = await read_run_access(
                transaction.connection, source.session_id, source.id
            )
            execution_limit = (
                inherited.model_copy(update={"id": new_id("run_limit")}) if inherited else None
            )
            config = configuration.model_copy(
                update={
                    "execution_limit": execution_limit,
                    "replay_preview_id": preview.id,
                    "context_epoch": session["context_epoch"],
                    "required_delegations": payload["required_delegations"],
                }
            )
            run_id = new_id("run")
            if config.task_scope_required:
                from zeekagent.adapters.storage.api.development_repository import admit_development

                development = await admit_development(
                    transaction.connection,
                    session_id=source.session_id,
                    run_id=run_id,
                    action="continue",
                    requested_id=config.development_id,
                )
                config = config.model_copy(
                    update={
                        "development_id": development.development_id,
                        "development_epoch": development.execution_epoch,
                    }
                )
            digest, config_id, now = (
                content_digest(config.model_dump(mode="json")),
                new_id("config"),
                utc_now(),
            )
            provenance = payload.get("input_provenance", {})
            if (
                execution_limit
                and not provenance
                and await coordinator_started_turn(
                    transaction.connection, source.session_id, source.turn_id
                )
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Create a new replay preview to verify the workspace instruction source.",
                    409,
                )
            turn = await self.runs.history.record_turn(
                transaction,
                source.session_id,
                UserInput.model_validate(payload["input"]),
                coordinator=bool(provenance.get("coordinator")),
                source_ids=provenance.get("source_ids"),
            )
            run = Run(
                id=run_id,
                execution_limit=execution_limit,
                execution_limit_ref=execution_limit.id if execution_limit else None,
                created_at=now,
                updated_at=now,
                turn_id=turn.id,
                session_id=source.session_id,
                status="queued",
                thread_id=source.thread_id,
                config_digest=digest,
                graph_version=source.graph_version,
                origin_run_id=source.id,
                workflow_version_id=source.workflow_version_id,
                development_id=config.development_id,
            )
            await transaction.connection.execute(
                insert(tables.config_snapshots).values(
                    id=config_id,
                    digest=digest,
                    snapshot_json=config.model_dump(mode="json"),
                    created_at=now.isoformat(),
                )
            )
            await transaction.connection.execute(
                insert(tables.runs).values(
                    id=run.id,
                    version=1,
                    created_at=now.isoformat(),
                    updated_at=now.isoformat(),
                    session_id=run.session_id,
                    turn_id=turn.id,
                    thread_id=run.thread_id,
                    config_snapshot_id=config_id,
                    generation=1,
                    status="queued",
                    snapshot_json=run.model_dump(mode="json"),
                )
            )
            await transaction.connection.execute(
                update(history.turns)
                .where(history.turns.c.id == turn.id)
                .values(effective_run_id=run.id)
            )
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="checkpoint",
                    target_id=checkpoint_key(preview.checkpoint_ref),
                    owner_kind="run",
                    owner_id=run.id,
                    reason="Historical replay origin",
                )
            )
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="replay_preview",
                    target_id=preview.id,
                    owner_kind="run",
                    owner_id=run.id,
                    reason="Accepted replay input survives preview expiry",
                )
            )
            if execution_limit is not None:
                await replace_assignment(transaction, source.id, run)
            await run_event(transaction, run, "run.created", {"status": "queued", "version": 1})
            return accepted(run)

        return await self.database.mutate("POST", path, key, body, admit, semantic_headers=headers)
