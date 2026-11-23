"""Prepare the receiver using its actual workspace configuration outside the business writer."""

from functools import partial

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_execution_settings import HyperTaskSettingsPatch, ResolvedWorkItemModel
from zeekagent.domain.hyper_objectives import HyperExecutionPreferences
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.resources import SessionCreate
from zeekagent.domain.runs import TurnCreate
from zeekagent.modules.agent.api.runs import prepare_receiver
from zeekagent.modules.contracts.api.run_model_routes import require_receiver_capabilities
from zeekagent.modules.service.internal.application.session_starts import SessionStartService
from zeekagent.modules.service.internal.application.settings import SettingsService
from zeekagent.modules.storage.api.hyperagent import (
    SettingsControl,
    WorkItemSettings,
    patch_execution_settings,
)


class WorkItemSettingsService:
    def __init__(self, starts: SessionStartService, settings: SettingsService) -> None:
        self.starts, self.settings = starts, settings
        self.control = SettingsControl(
            self.resolve, partial(starts.runs.request_cancel, settings_change=True)
        )

    async def resolve(
        self, target: WorkItemSettings, desired: HyperExecutionPreferences
    ) -> ResolvedWorkItemModel:
        if target.session:
            session = await self.starts.resources.get_session(target.session)
        else:
            user, workspace = await self.settings.sources(target.workspace)
            effective = self.settings.record(target.workspace, user, workspace).effective
            session = await self.starts.resources.prepare_session(
                SessionCreate.model_validate(
                    {
                        "workspace_id": target.workspace,
                        "execution_mode": effective["execution_mode"],
                        "model_ref": effective.get("model_ref"),
                    }
                )
            )
        turn = TurnCreate.model_validate(
            {"input": {"content_blocks": [{"type": "text", "text": "Configure this work item."}]}}
        )
        config = await prepare_receiver(
            self.starts.resolver.prepare, session, turn, desired, target.routes
        )
        require_receiver_capabilities(
            config, tools=target.needs_tools, image_types=target.image_types
        )
        binding = config.model_binding
        if binding is None or not binding.provider_resource_id:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The selected model has no current provider identity.",
                409,
            )
        return ResolvedWorkItemModel(
            binding.provider_resource_id, binding.profile.name, binding.profile.reasoning_effort
        )

    async def patch(
        self, item: str, patch: HyperTaskSettingsPatch, key: str, version: int
    ) -> MutationResult:
        return await patch_execution_settings(
            self.starts.database,
            item,
            patch,
            key,
            version,
            self.resolve,
            self.control.cancel,
        )
