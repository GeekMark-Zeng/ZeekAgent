"""Build scope-move plans from authoritative documents without granting new access."""

from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote

from pydantic import JsonValue

from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.provider_migration import ProviderScopePreview
from zeekagent.domain.providers import Provider, ProviderFileEntry
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.capabilities.files.api.atomic_file import ConfigurationRevision
from zeekagent.modules.capabilities.files.api.files import ConfigurationDocument, configuration_path
from zeekagent.modules.contracts.api.provider_identity import provider_id
from zeekagent.modules.execution.internal.application.provider_dependencies import (
    provider_dependencies,
)
from zeekagent.modules.execution.internal.configuration.model_selection import ModelResolver
from zeekagent.modules.execution.internal.configuration.provider_catalog import ProviderCatalog
from zeekagent.modules.storage.api.provider_scope import ProviderScopeStore

SETTINGS_REFERENCES = (
    ("default_model_ref",),
    ("model_ref",),
    ("pipeline", "intent_model_ref"),
    ("context", "summary_model_ref"),
    ("memory", "extraction_model_ref"),
    ("memory", "embedding_provider_ref"),
)


def credential_references(value: Any) -> set[str]:
    if isinstance(value, list):
        return set().union(*(credential_references(item) for item in value))
    if not isinstance(value, dict):
        return set()
    return {
        item for key, item in value.items() if key == "credential_ref" and isinstance(item, str)
    } | set().union(*(credential_references(item) for item in value.values()))


def replace_credential_references(value: Any, references: dict[str, str]) -> Any:
    if isinstance(value, list):
        return [replace_credential_references(item, references) for item in value]
    if isinstance(value, dict):
        return {
            key: references.get(item, item)
            if key == "credential_ref" and isinstance(item, str)
            else replace_credential_references(item, references)
            for key, item in value.items()
        }
    return value


@dataclass
class ProviderScopePlan:
    preview: ProviderScopePreview
    source: Provider
    source_entry: ProviderFileEntry
    target_entry: ProviderFileEntry
    revisions: dict[str | None, ConfigurationRevision]
    documents: dict[str | None, ConfigurationDocument]
    sessions: list[dict[str, Any]]
    credentials: dict[str, dict[str, Any]]


async def build_scope_plan(
    catalog: ProviderCatalog, source: Provider, entry: ProviderFileEntry, target: WriteScope
) -> ProviderScopePlan:
    source_id, target_id = source.source.scope_id, target.workspace_id
    if (source_id is None) == (target_id is None):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Choose the other scope: user or project.", 422
        )
    store = ProviderScopeStore(catalog.database)
    projects, consumers = await store.inventory()
    if target_id is not None and not any(
        row["id"] == target_id and row["deleted_at"] is None and row["archived_at"] is None
        for row in projects
    ):
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "The target project is unavailable.", 404)
    scopes = [None, *(row["id"] for row in projects if row["deleted_at"] is None)]
    revisions = {scope: await catalog.read(scope) for scope in scopes}
    originals = {scope: value.document for scope, value in revisions.items()}
    documents = {scope: value.model_copy(deep=True) for scope, value in originals.items()}
    blockers: list[str] = []
    if entry.definition.name in documents[target_id].providers:
        blockers.append("target_name_conflict")
    target_provider = provider_id(entry, target_id)
    if any(
        provider_id(candidate, target_id) == target_provider
        for candidate in documents[target_id].providers.values()
    ):
        blockers.append("target_provider_id_conflict")

    def matches(reference: Any, scope: str | None) -> bool:
        if not isinstance(reference, str) or not reference:
            return False
        key = unquote(reference.partition("/")[0])
        selected: str | None = None
        for current in [None, *([scope] if scope else [])]:
            for name, candidate in originals.get(
                current, ConfigurationDocument()
            ).providers.items():
                identity = provider_id(candidate, current)
                if key in {name, candidate.id, identity}:
                    selected = identity
        return selected == source.id

    def rewritten(reference: str) -> str:
        _, separator, rest = reference.partition("/")
        return target_provider + separator + rest

    def change(container: dict[str, Any], key: str, scope: str | None, label: str) -> None:
        reference = container.get(key)
        if not isinstance(reference, str) or not matches(reference, scope):
            return
        if target_id is not None and scope != target_id:
            blockers.append(label)
        else:
            container[key] = rewritten(reference)

    for scope, document in documents.items():
        for path in SETTINGS_REFERENCES:
            container: Any = document.settings
            for key in path[:-1]:
                container = container.get(key, {}) if isinstance(container, dict) else {}
            if isinstance(container, dict):
                change(container, path[-1], scope, "configuration:" + (scope or "user"))
        for name, candidate in list(document.providers.items()):
            value = candidate.definition.model_dump(mode="json")
            for index, reference in enumerate(value.get("fallback_model_refs", [])):
                item = {"reference": reference}
                change(item, "reference", scope, f"fallback:{scope or 'user'}:{name}")
                value["fallback_model_refs"][index] = item["reference"]
            for section, field in (("kalibr", "paths"), ("spendguard", "model_ref")):
                wrapper = value.get(section)
                if not isinstance(wrapper, dict):
                    continue
                if field == "paths":
                    for key in wrapper[field]:
                        change(wrapper[field], key, scope, f"wrapper:{scope or 'user'}:{name}")
                else:
                    change(wrapper, field, scope, f"wrapper:{scope or 'user'}:{name}")
            document.providers[name] = candidate.model_copy(
                update={
                    "definition": candidate.definition.model_validate(value),
                }
            )
    sessions = []
    for session in consumers:
        if not matches(session["model_ref"], session["workspace_id"]):
            continue
        if target_id is not None and session["workspace_id"] != target_id:
            blockers.append("session:" + session["id"])
        else:
            sessions.append(
                {
                    "id": session["id"],
                    "version": session["version"],
                    "model_ref": rewritten(session["model_ref"]),
                }
            )
    try:
        dependencies = await provider_dependencies(catalog, source, entry)
    except ServiceError as error:
        if error.code != ErrorCode.DEPENDENCY_CONFLICT:
            raise
        versions = error.details.get("workflow_version_ids", [])
        if isinstance(versions, list):
            blockers.extend("workflow:" + str(item) for item in versions)
        else:
            blockers.append("workflow_reference")
        dependencies = []
    blockers.extend(
        str(value)
        for value in dependencies
        if str(value).startswith(("run:", "task:", "job:", "agent:", "workflow:"))
    )
    moving = documents[source_id].providers.pop(entry.definition.name)
    # Moving a definition does not authorize an externally changed project endpoint.
    moving = moving.model_copy(update={"enabled": source.enabled})
    documents[target_id].providers[entry.definition.name] = moving
    credentials = {}
    copies = []
    for reference in sorted(credential_references(moving.definition.model_dump(mode="json"))):
        try:
            row = await store.credential(reference)
            if row["revoked_at"] is not None or (
                row["scope"] == "workspace" and row["workspace_id"] != source_id
            ):
                blockers.append("credential_unavailable:" + reference)
            credentials[reference] = row
            if row["scope"] != target.scope or row["workspace_id"] != target_id:
                copies.append(reference)
        except ServiceError as error:
            if error.code != ErrorCode.CREDENTIAL_UNAVAILABLE:
                raise
            blockers.append("credential_unavailable:" + reference)
    if not blockers and moving.enabled:
        resolver = ModelResolver(catalog.database, catalog.settings)
        for reference in [
            *(target_provider + "/" + model.name for model in moving.definition.model_profiles),
            *moving.definition.fallback_model_refs,
        ]:
            try:
                resolver.resolve_documents(
                    documents[None],
                    documents.get(target_id, ConfigurationDocument())
                    if target_id
                    else ConfigurationDocument(),
                    workspace_id=target_id,
                    turn_model=reference,
                    turn_model_present=True,
                    session_model=None,
                )
            except ServiceError:
                blockers.append("target_model_dependency:" + reference)
    changed = {
        scope: ConfigurationDocument.model_validate(document.model_dump(mode="json"))
        for scope, document in documents.items()
        if document != originals[scope]
    }
    fingerprint: dict[str, JsonValue] = {
        "provider": source.model_dump(mode="json"),
        "target": target.model_dump(mode="json"),
        "files": {str(scope): revision.digest for scope, revision in revisions.items()},
        "sessions": [row for row in sessions],
        "credentials": {
            key: {name: row[name] for name in ("version", "scope", "workspace_id", "revoked_at")}
            for key, row in credentials.items()
        },
        "blockers": [item for item in sorted(set(blockers))],
    }
    preview = ProviderScopePreview(
        provider_id=source.id,
        source_scope=WriteScope(scope="workspace" if source_id else "user", workspace_id=source_id),
        target_scope=target,
        digest=content_digest(fingerprint),
        credential_copies=copies,
        session_ids=[row["id"] for row in sessions],
        blockers=sorted(set(blockers)),
        configuration_paths=[
            str(configuration_path(revisions[scope].root, workspace=scope is not None))
            for scope in changed
        ],
    )
    return ProviderScopePlan(
        preview, source, entry, moving, revisions, changed, sessions, credentials
    )
