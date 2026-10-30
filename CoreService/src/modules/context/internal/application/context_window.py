"""Measure retained conversation input without model calls or context mutations."""

from math import isfinite
from typing import Any, cast

from langchain_core.messages import AnyMessage
from sqlalchemy import exists, func, select

from zeekagent.config import AppSettings
from zeekagent.domain.context_calibration import input_calibration_revision
from zeekagent.domain.context_compression import ContextSettings, read_context_settings
from zeekagent.domain.contexts import Context, SessionContextWindow
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import RunConfiguration
from zeekagent.modules.context.internal.runtime.context import ContextAssembler
from zeekagent.modules.context.internal.runtime.context_groups import growth_samples
from zeekagent.modules.context.internal.runtime.context_plan import context_pressure
from zeekagent.modules.context.internal.runtime.context_records import context_records
from zeekagent.modules.context.internal.runtime.context_summary_index import project_summary_index
from zeekagent.modules.context.internal.runtime.native_history import restore_native_history
from zeekagent.modules.context.internal.runtime.settled_history import (
    completed_history_inputs,
    project_settled_history,
)
from zeekagent.modules.context.internal.runtime.tool_context_projection import project_tool_messages
from zeekagent.modules.contracts.api.context_limits import estimate_input
from zeekagent.modules.execution.api.mcp_content import McpResultLoader
from zeekagent.modules.execution.api.model_selection import ModelResolver
from zeekagent.modules.execution.api.runtime import overlay
from zeekagent.modules.execution.api.write_history import (
    EXPANDED_INLINE_SNAPSHOT_BYTES,
    project_write_history,
)
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.context_tables import contexts
from zeekagent.modules.storage.api.conversation_tables import turns
from zeekagent.modules.storage.api.execution_repository import nested_invocation_ids
from zeekagent.modules.storage.api.resource_scope import require_session
from zeekagent.modules.storage.api.run_tables import config_snapshots, runs
from zeekagent.modules.storage.api.summary_tables import context_summaries
from zeekagent.modules.storage.api.transactions import Database


async def count_reference(_: Any) -> str:
    # This stand-in is used only for counting; it never reaches a model or becomes evidence.
    return "artifact_00000000000000000000000000000000"


class SessionContextWindowService:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.database, self.settings = database, settings
        self.artifacts = ArtifactService(database, settings)
        self.models = ModelResolver(database, settings)

    async def get(self, session_id: str) -> SessionContextWindow:
        async with self.database.engine.connect() as connection:
            session = await require_session(connection, session_id)
            query = (
                select(runs)
                .join(turns, turns.c.id == runs.c.turn_id)
                .where(runs.c.session_id == session_id)
            )
            if session["active_run_id"]:
                query = query.where(runs.c.id == session["active_run_id"])
            else:
                query = query.where(turns.c.effective_run_id == runs.c.id)
            row = (
                (
                    await connection.execute(
                        query.order_by(turns.c.ordinal.desc(), runs.c.created_at.desc()).limit(1)
                    )
                )
                .mappings()
                .first()
            )
            configuration = (
                RunConfiguration.model_validate(
                    await connection.scalar(
                        select(config_snapshots.c.snapshot_json).where(
                            config_snapshots.c.id == row["config_snapshot_id"]
                        )
                    )
                )
                if row
                else None
            )
            manual_ids = list(
                await connection.scalars(
                    select(context_summaries.c.artifact_id).where(
                        context_summaries.c.session_id == session_id,
                        context_summaries.c.context_epoch == session["context_epoch"],
                        context_summaries.c.kind == "manual",
                        context_summaries.c.active.is_(True),
                    )
                )
            )
        active = bool(session["active_run_id"] and configuration)
        epoch = (
            configuration.context_epoch if active and configuration else session["context_epoch"]
        )
        policy = (
            read_context_settings(configuration.context) if configuration else self.settings.context
        )
        binding = configuration.model_binding if configuration else None
        diagnostics: list[Diagnostic] = []
        if not active:
            try:
                user, workspace = await self.models.documents(session["workspace_id"])
                policy = read_context_settings(
                    overlay(
                        self.settings.context,
                        user.settings.get("context", {}),
                        workspace.settings.get("context", {}),
                    )
                )
                binding = self.models.resolve_documents(
                    user,
                    workspace,
                    workspace_id=session["workspace_id"],
                    turn_model=None,
                    turn_model_present=False,
                    session_model=session["model_ref"],
                    agent_model=configuration.agent_binding.definition.model_ref
                    if configuration and configuration.agent_binding
                    else None,
                )
            except ServiceError as error:
                binding = None
                diagnostics.append(
                    Diagnostic(
                        code="context_model_unavailable", severity="warning", message=error.message
                    )
                )
        result = SessionContextWindow(
            session_id=session_id,
            context_epoch=epoch,
            context_version=session["context_revision"],
            status="unavailable",
            automatic_compression=policy.automatic_compression,
            diagnostics=diagnostics,
        )
        if binding is None:
            return result
        overhead = await self._overhead(session_id, epoch)
        if active and configuration is not None:
            observed_ref = overhead.get("model_ref")
            binding = next(
                (
                    item
                    for item in [configuration.model_binding, *configuration.fallback_bindings]
                    if item is not None and item.model_ref == observed_ref
                ),
                binding,
            )
        profile = binding.profile
        result.model_ref = binding.model_ref
        result.context_window_tokens = profile.context_window_tokens
        result.output_reserve_tokens = profile.max_output_tokens
        result.context_window_kind = profile.context_window_kind
        result.input_capacity_tokens = profile.input_token_limit
        system = overhead.get("system_tokens", 0)
        tools = overhead.get("tool_tokens", 0) + overhead.get("response_format_tokens", 0)
        result.overhead_observed = "system_tokens" in overhead or "tool_tokens" in overhead
        messages: list[AnyMessage] = []
        if row is not None and configuration is not None:
            projection_configuration = configuration.model_copy(
                update={
                    "context_epoch": epoch,
                    "context": policy.model_dump(mode="json"),
                    "manual_summary_ids": configuration.manual_summary_ids
                    if active
                    else manual_ids,
                }
            )
            assembler = ContextAssembler(
                self.database,
                artifacts=self.artifacts,
                image_loader=self.artifacts.image_input,
                tool_loader=McpResultLoader(self.artifacts),
                max_projection_bytes=self.settings.max_request_bytes,
            )
            try:
                prepared = await assembler.for_run(
                    row["id"], profile, configuration=projection_configuration
                )
                messages = cast(list[AnyMessage], list(prepared.messages))
                result.diagnostics.extend(prepared.diagnostics)
                if (
                    configuration.parent_agent_binding is None
                    and not configuration.workflow_parent
                    and configuration.execution_scope_id is None
                ):
                    records, settled = await completed_history_inputs(
                        self.database, session_id, epoch, row["turn_id"]
                    )
                    messages, _ = await project_settled_history(
                        messages,
                        records,
                        prepared.source_aliases,
                        row["turn_id"],
                        count_reference,
                        settled_turns=settled,
                    )
                else:
                    async with self.database.engine.connect() as connection:
                        records = await context_records(connection, session_id, epoch)
                messages, _, native_diagnostic = await restore_native_history(
                    messages,
                    binding=binding,
                    artifacts=self.artifacts,
                    records=records,
                    aliases=prepared.source_aliases,
                )
                if native_diagnostic is not None:
                    result.diagnostics.append(native_diagnostic)
                messages = await self._project(
                    messages, session_id, policy, profile.input_token_limit, system + tools
                )
            except ServiceError as error:
                result.diagnostics.append(
                    Diagnostic(
                        code="context_projection_unavailable",
                        severity="warning",
                        message=error.message,
                    )
                )
                return result
        result.status = "ready"
        result.conversation_tokens = estimate_input([list(messages)], {}).total
        result.system_tokens, result.tool_tokens = system, tools
        result.estimated_input_tokens = result.conversation_tokens + system + tools
        pressure = context_pressure(
            result.estimated_input_tokens,
            profile.input_token_limit,
            growth_samples(messages),
            estimate_error_ratio=overhead.get("estimate_error_ratio")
            if overhead.get("model_ref") == binding.model_ref
            and overhead.get("calibration_revision", "1") == input_calibration_revision(binding)
            else None,
        )
        result.compression_threshold_tokens = pressure.threshold
        result.error_margin_tokens = pressure.error_margin
        result.expected_growth_tokens = pressure.expected_growth
        result.compaction_recommended = policy.automatic_compression and pressure.needs_compaction
        result.remaining_tokens = max(
            0, profile.input_token_limit - result.estimated_input_tokens - pressure.error_margin
        )
        result.diagnostics.append(pressure.diagnostic())
        return result

    async def _overhead(self, session_id: str, epoch: int) -> dict[str, Any]:
        # Delivery-only requests intentionally remove tools and execution instructions.
        # Use the latest full execution envelope, never the small delivery envelope.
        details = func.json_each(contexts.c.snapshot_json["diagnostics"]).table_valued("value")
        execution = exists(
            select(1)
            .select_from(details)
            .where(
                func.json_extract(details.c.value, "$.code") == "context_token_estimate",
                func.json_extract(details.c.value, "$.details.tool_tokens") > 0,
            )
        )
        summary = exists(
            select(1)
            .select_from(details)
            .where(func.json_extract(details.c.value, "$.code") == "summary_input_projection")
        )
        async with self.database.engine.connect() as connection:
            query = (
                select(contexts.c.snapshot_json)
                .where(
                    contexts.c.session_id == session_id,
                    contexts.c.context_epoch == epoch,
                    contexts.c.invocation_id.not_in(nested_invocation_ids()),
                    ~summary,
                )
                .order_by(contexts.c.ordinal.desc())
                .limit(1)
            )
            value = await connection.scalar(query.where(execution))
            if value is None:
                value = await connection.scalar(query)
        if value is None:
            return {}
        observed = Context.model_validate(value)
        item = next(
            (item for item in observed.diagnostics if item.code == "context_token_estimate"), None
        )
        result: dict[str, Any] = {
            key: int(value)
            for key, value in (item.details.items() if item else [])
            if key in {"system_tokens", "tool_tokens", "response_format_tokens"}
            and isinstance(value, int)
            and value >= 0
        }
        result["model_ref"] = observed.model_ref
        result["calibration_revision"] = next(
            (
                diagnostic.details.get("calibration_revision", "1")
                for diagnostic in observed.diagnostics
                if diagnostic.code in {"context_estimator_calibration", "context_compaction_plan"}
            ),
            "1",
        )
        calibration = next(
            (
                diagnostic.details.get("underestimate_ratio")
                for diagnostic in observed.diagnostics
                if diagnostic.code == "context_estimator_calibration"
            ),
            None,
        )
        if calibration is None:
            calibration = next(
                (
                    diagnostic.details.get("estimate_error_ratio")
                    for diagnostic in observed.diagnostics
                    if diagnostic.code == "context_compaction_plan"
                ),
                None,
            )
        if isinstance(calibration, (int, float)) and isfinite(calibration) and calibration >= 0:
            result["estimate_error_ratio"] = calibration
            return result
        if observed.estimated_input_tokens and observed.usage.input_tokens is not None:
            result["estimate_error_ratio"] = (
                max(0, observed.usage.input_tokens - observed.estimated_input_tokens)
                / observed.estimated_input_tokens
            )
        return result

    async def _project(
        self,
        messages: list[AnyMessage],
        session_id: str,
        policy: ContextSettings,
        limit: int,
        overhead: int,
    ) -> list[AnyMessage]:
        projected, _ = await project_tool_messages(
            messages,
            artifacts=self.artifacts,
            session_id=session_id,
            max_chars=policy.tool_preview_chars,
            publish=count_reference,
            publish_input=count_reference,
            file_page_fits=lambda candidate: (
                estimate_input([list(candidate)], {}).total + overhead <= limit
            ),
        )
        projected, _ = await project_write_history(
            projected,
            artifacts=self.artifacts,
            session_id=session_id,
            publish=count_reference,
            max_snapshot_bytes=EXPANDED_INLINE_SNAPSHOT_BYTES,
        )
        return (
            await project_summary_index(
                projected,
                artifacts=self.artifacts,
                session_id=session_id,
                input_limit=limit,
                overhead_tokens=overhead,
            )
            if policy.automatic_compression
            else projected
        )
