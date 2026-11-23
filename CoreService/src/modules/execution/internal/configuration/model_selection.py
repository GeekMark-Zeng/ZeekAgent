"""Resolve the explicit main-model precedence without guessing a provider."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import unquote

from sqlalchemy import select

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ModelBinding, ModelSource, ProviderFileEntry
from zeekagent.modules.capabilities.files.api.files import (
    ConfigurationDocument,
    load_document,
)
from zeekagent.modules.contracts.api.provider_identity import provider_id
from zeekagent.modules.storage.api.conversation_tables import workspaces
from zeekagent.modules.storage.api.transactions import Database


@dataclass(frozen=True)
class ModelPreference:
    turn_model: str | None = None
    turn_model_present: bool = False
    session_model: str | None = None
    agent_model: str | None = None
    workspace_model: str | None = None
    service_model: str | None = None

    def select(self) -> tuple[str, ModelSource]:
        candidates: list[tuple[str | None, ModelSource]] = [
            (self.turn_model, "turn"),
            (
                None if self.turn_model_present and self.turn_model is None else self.session_model,
                "session",
            ),
            (self.agent_model, "agent"),
            (self.workspace_model, "workspace"),
            (self.service_model, "service"),
        ]
        for value, source in candidates:
            if value is not None:
                if not value:
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST, "A model reference cannot be empty."
                    )
                return value, source
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "No main model is configured. Select a model for this session or configure a default.",
            503,
            details={"configuration_required": "model_ref"},
        )


def configured_model(document: ConfigurationDocument, key: str) -> str | None:
    value = document.settings.get(key)
    if value is not None and not isinstance(value, str):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "A configured model reference must be a string or null.", 422
        )
    return value


def select_provider(
    user: ConfigurationDocument,
    workspace: ConfigurationDocument,
    workspace_id: str | None,
    provider_key: str,
) -> tuple[ProviderFileEntry, Literal["user", "workspace"]]:
    provider_key = unquote(provider_key)
    selected = None
    scope: Literal["user", "workspace"] = "user"
    for current_scope, document in [("user", user), ("workspace", workspace)]:
        matches = [
            entry
            for name, entry in document.providers.items()
            if provider_key
            in {
                name,
                entry.id,
                provider_id(entry, workspace_id if current_scope == "workspace" else None),
            }
        ]
        if len(matches) > 1:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The provider reference is ambiguous.", 409
            )
        if matches:
            selected = matches[0]
            scope = "workspace" if current_scope == "workspace" else "user"
    if selected is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "The selected provider is not configured.", 404
        )
    if not selected.enabled:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The selected provider is disabled.", 503
        )
    return selected, scope


class ModelResolver:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.database = database
        self.settings = settings

    async def documents(
        self, workspace_id: str | None
    ) -> tuple[ConfigurationDocument, ConfigurationDocument]:
        user = await load_document(self.settings.data_dir, workspace=False)
        workspace = ConfigurationDocument()
        if workspace_id is not None:
            async with self.database.engine.connect() as connection:
                root = await connection.scalar(
                    select(workspaces.c.canonical_root).where(workspaces.c.id == workspace_id)
                )
            if root is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)
            workspace = await load_document(Path(root), workspace=True)
        return user, workspace

    async def resolve(
        self,
        *,
        workspace_id: str | None,
        turn_model: str | None,
        turn_model_present: bool,
        session_model: str | None,
        agent_model: str | None = None,
    ) -> ModelBinding:
        user, workspace = await self.documents(workspace_id)
        return self.resolve_documents(
            user,
            workspace,
            workspace_id=workspace_id,
            turn_model=turn_model,
            turn_model_present=turn_model_present,
            session_model=session_model,
            agent_model=agent_model,
        )

    def resolve_documents(
        self,
        user: ConfigurationDocument,
        workspace: ConfigurationDocument,
        *,
        workspace_id: str | None,
        turn_model: str | None,
        turn_model_present: bool,
        session_model: str | None,
        agent_model: str | None = None,
    ) -> ModelBinding:
        preference = ModelPreference(
            turn_model,
            turn_model_present,
            session_model,
            agent_model,
            configured_model(workspace, "model_ref"),
            configured_model(user, "default_model_ref")
            if "default_model_ref" in user.settings
            else self.settings.default_model_ref,
        )
        reference, source = preference.select()
        provider_key, separator, model_name = reference.partition("/")
        if not separator or not provider_key or not model_name:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Use provider/model for a model reference.",
                422,
                details={"reason": "model_reference_required"},
            )
        selected, scope = select_provider(user, workspace, workspace_id, provider_key)
        profile = next(
            (item for item in selected.definition.model_profiles if item.name == model_name), None
        )
        if profile is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND,
                "Declare the selected model and its capabilities first.",
                404,
            )
        binding = ModelBinding(
            model_ref=reference,
            selection_source=source,
            provider=selected.definition,
            profile=profile,
            provider_scope=scope,
            workspace_id=workspace_id,
            provider_resource_id=provider_id(
                selected, workspace_id if scope == "workspace" else None
            ),
        )
        definition = selected.definition
        references = (
            definition.kalibr.paths
            if definition.kalibr
            else {"inner": definition.spendguard.model_ref}
            if definition.spendguard
            else {}
        )
        for label, target in references.items():
            key, separator, name = target.partition("/")
            if not separator or not key or not name:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "Wrapper targets require provider/model references.",
                    422,
                )
            child, _ = select_provider(user, workspace, workspace_id, key)
            if child.definition.kalibr is not None or child.definition.spendguard is not None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "Nested model wrappers are not supported.", 409
                )
            dependency = self.resolve_documents(
                user,
                workspace,
                workspace_id=workspace_id,
                turn_model=target,
                turn_model_present=True,
                session_model=None,
            )
            if (
                profile.input_token_limit > dependency.profile.input_token_limit
                or profile.max_output_tokens > dependency.profile.max_output_tokens
            ):
                raise ServiceError(
                    ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                    "Wrapper token limits exceed an underlying model.",
                    422,
                )
            for capability in ("vision", "tool_calling", "structured_output", "reasoning"):
                if getattr(profile, capability) and not getattr(dependency.profile, capability):
                    raise ServiceError(
                        ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                        "Wrapper capabilities exceed an underlying model.",
                        422,
                    )
            binding.dependencies[label] = dependency
        return binding.model_copy(deep=True)
