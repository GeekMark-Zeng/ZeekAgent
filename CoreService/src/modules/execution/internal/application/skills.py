"""Manage skill entry files through durable configuration writes and immutable versions."""

import asyncio
import os
from pathlib import Path
from typing import Literal

from pydantic import Field, JsonValue
from sqlalchemy import insert, select, update

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now
from zeekagent.domain.skills import Skill, SkillCreate, SkillDefinition, SkillPage, SkillPatch
from zeekagent.modules.capabilities.files.api.atomic_file import bytes_digest, read_bytes
from zeekagent.modules.capabilities.files.api.resource_files import resource_path
from zeekagent.modules.capabilities.files.api.skill_files import (
    ParsedSkill,
    parse_skill,
    render_skill,
    skill_resources,
)
from zeekagent.modules.contracts.api.cleanup import complete_cleanup
from zeekagent.modules.execution.internal.configuration.mutations import ConfigurationMutations
from zeekagent.modules.execution.internal.configuration.skill_catalog import (
    SkillCatalog,
    publish_skill,
    skill_row,
)
from zeekagent.modules.execution.internal.configuration.skill_discovery import (
    DiscoveredSkill,
    SkillRoot,
    SkillScope,
)
from zeekagent.modules.storage.api.configuration_tables import configuration_mutations
from zeekagent.modules.storage.api.pagination import Paginator
from zeekagent.modules.storage.api.resource_tables import resource_catalog
from zeekagent.modules.storage.api.tables import idempotency
from zeekagent.modules.storage.api.transactions import (
    Database,
    MutationResult,
    Transaction,
    request_fingerprint,
)


class SkillMutation(StrictModel):
    resource_kind: Literal["skill"] = "skill"
    action: Literal["create", "patch", "delete"]
    scope: SkillScope
    workspace_id: str | None
    root: str
    directory: str
    definition: SkillDefinition
    resource_paths: list[str]
    source_digest: str
    byte_length: int
    enabled: bool | None = None
    expected_version: int | None = None
    idempotency_key: str | None = None
    request: dict[str, JsonValue] = Field(default_factory=dict)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


def mutation_source(change: SkillMutation) -> DiscoveredSkill:
    return DiscoveredSkill(
        SkillRoot(Path(change.root), change.scope, change.workspace_id),
        Path(change.directory),
        ParsedSkill(
            change.definition, change.diagnostics, change.source_digest, change.byte_length
        ),
        change.resource_paths,
    )


class SkillService:
    def __init__(self, database: Database, settings: AppSettings, home: Path) -> None:
        self.database, self.settings = database, settings
        self.catalog = SkillCatalog(database, settings, home)
        self.mutations = ConfigurationMutations(database, settings.data_dir / "configuration-locks")
        self.lock = asyncio.Lock()
        self.paginator = Paginator(database)
        self.diagnostics: list[Diagnostic] = []

    async def finalize(
        self, transaction: Transaction, payload: dict[str, JsonValue]
    ) -> MutationResult:
        change = SkillMutation.model_validate(payload)
        source = mutation_source(change)
        previous = await skill_row(transaction, source.id)
        if change.expected_version is not None and (
            previous is None or previous["version"] != change.expected_version
        ):
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT,
                "The skill version changed during its source write.",
                412,
            )
        skill = await publish_skill(
            transaction, source, enabled=change.enabled, deleted=change.action == "delete"
        )
        result = MutationResult(
            status_code=201
            if change.action == "create"
            else 204
            if change.action == "delete"
            else 200,
            body={} if change.action == "delete" else skill.model_dump(mode="json"),
            headers={}
            if change.action == "delete"
            else {"Location": "/api/v1/skills/" + skill.id, "ETag": f'"{skill.version}"'},
        )
        if change.idempotency_key is not None:
            await transaction.connection.execute(
                insert(idempotency).values(
                    method="POST",
                    normalized_path="/api/v1/skills",
                    key=change.idempotency_key,
                    request_hash=request_fingerprint(change.request),
                    response_json=result.model_dump(mode="json"),
                    created_at=utc_now().isoformat(),
                )
            )
        return result

    async def _apply(self, identifier: str) -> MutationResult:
        row = await self.mutations.get(identifier)
        change = SkillMutation.model_validate(row["payload_json"])
        if change.action == "delete" and row["state"] == "prepared":
            try:
                await complete_cleanup(asyncio.to_thread(self.archive, change, identifier))
            except ServiceError as error:
                if error.code == ErrorCode.DEPENDENCY_CONFLICT:
                    async with self.database.transaction() as transaction:
                        await transaction.connection.execute(
                            update(configuration_mutations)
                            .where(
                                configuration_mutations.c.id == identifier,
                                configuration_mutations.c.state == "prepared",
                            )
                            .values(
                                state="conflict",
                                pending_path=None,
                                updated_at=utc_now().isoformat(),
                            )
                        )
                raise
        return await self.mutations.apply(identifier, self.finalize)

    @staticmethod
    def archive(change: SkillMutation, identifier: str) -> None:
        root, directory = Path(change.root), Path(change.directory)
        target = resource_path(root, directory.relative_to(root).as_posix())
        archived = resource_path(root, ".trash/" + identifier)
        if not target.exists():
            return
        if archived.exists():
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The deleted skill archive already exists.", 409
            )
        if bytes_digest(read_bytes(resource_path(target, "SKILL.md"))) != change.source_digest:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The skill source changed before deletion.", 409
            )
        archived.parent.mkdir(exist_ok=True)
        resource_path(root, archived.relative_to(root).as_posix())
        os.rename(target, archived)

    async def _recover(self) -> None:
        self.diagnostics = []
        for identifier in await self.mutations.pending():
            row = await self.mutations.get(identifier)
            if row["payload_json"].get("resource_kind") == "skill":
                try:
                    await self._apply(identifier)
                except (ServiceError, OSError):
                    self.diagnostics.append(
                        Diagnostic(
                            code="skill_recovery_required",
                            message="A skill source write requires reconciliation.",
                            severity="error",
                        )
                    )

    async def recover(self) -> None:
        async with self.lock:
            await self._recover()

    async def _lookup(self, identifier: str) -> tuple[Skill, DiscoveredSkill]:
        await self.catalog.refresh(None)
        async with self.database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(resource_catalog).where(
                            resource_catalog.c.id == identifier,
                            resource_catalog.c.kind == "skill",
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Skill not found.", 404)
        discovered = await self.catalog.refresh(row["workspace_id"])
        source = next((item for item in discovered.skills if item.id == identifier), None)
        if row["source_scope"] == "plugin" and not row["deleted"]:
            from zeekagent.modules.capabilities.files.api.skill_files import read_skill
            from zeekagent.modules.execution.internal.configuration.skill_discovery import SkillRoot

            installed = Skill.model_validate(row["snapshot_json"])
            directory = Path(row["root"]) / row["relative_path"]
            parsed = await asyncio.to_thread(read_skill, directory.parent)
            if parsed.digest != installed.source.digest:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The installed skill source changed.", 409
                )
            source = DiscoveredSkill(
                SkillRoot(
                    Path(row["root"]),
                    "plugin",
                    row["workspace_id"],
                    installed.source.qualified_name.rsplit("/", 1)[0],
                ),
                directory.parent,
                parsed,
                installed.resource_paths,
            )
        if source is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "The skill source is unavailable.", 404
            )
        async with self.database.transaction() as transaction:
            current = await skill_row(transaction, identifier)
        assert current is not None
        return Skill.model_validate(current["snapshot_json"]), source

    async def get(self, identifier: str) -> Skill:
        async with self.lock:
            await self._recover()
            return (await self._lookup(identifier))[0]

    async def available(self, workspace_id: str | None) -> list[Skill]:
        async with self.lock:
            await self._recover()
            return await self.catalog.available(workspace_id)

    async def list(
        self,
        workspace_id: str | None,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> SkillPage:
        values = (
            [item.model_dump(mode="json") for item in await self.available(workspace_id)]
            if cursor is None and snapshot_cursor is None
            else []
        )

        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            return values

        page = await self.paginator.page(
            {"kind": "skills", "workspace_id": workspace_id},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return SkillPage.model_validate(page.model_dump())

    async def create(self, body: SkillCreate, key: str) -> MutationResult:
        request = body.model_dump(mode="json")
        identifier = "skill_write_" + sha256_hex({"key": key})
        async with self.lock:
            replay = await self.database.replay("POST", "/api/v1/skills", key, request)
            if replay is not None:
                return replay
            try:
                pending = await self.mutations.get(identifier)
            except ServiceError as error:
                if error.status_code != 404:
                    raise
            else:
                if pending["payload_json"].get("request") != request:
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "The skill creation key has different semantics.",
                        409,
                    )
                return await self._apply(identifier)
            await self._recover()
            workspace_id = body.write_scope.workspace_id
            await self.catalog.refresh(workspace_id)
            project = await self.catalog.workspace_root(workspace_id)
            anchor = project or self.settings.data_dir
            prefix = ".zeek/skills" if project else "skills"
            relative = prefix + "/" + body.definition.name + "/SKILL.md"
            path = resource_path(anchor, relative)
            if path.exists():
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "This skill directory already has a definition.",
                    409,
                )
            raw = render_skill(body.definition)
            resources = (
                await asyncio.to_thread(skill_resources, path.parent)
                if path.parent.exists()
                else []
            )
            change = SkillMutation(
                action="create",
                scope="workspace_zeek" if project else "user_zeek",
                workspace_id=workspace_id,
                root=str(anchor / prefix),
                directory=str(path.parent),
                definition=body.definition,
                resource_paths=resources,
                source_digest=bytes_digest(raw),
                byte_length=len(raw),
                enabled=body.enabled,
                idempotency_key=key,
                request=request,
                diagnostics=parse_skill(raw, directory_name=body.definition.name).diagnostics,
            )
            await self.mutations.prepare_write(
                identifier,
                anchor,
                project is not None,
                relative,
                "missing",
                raw,
                change.model_dump(mode="json"),
            )
            return await self._apply(identifier)

    async def change(
        self, identifier: str, body: SkillPatch | None, version: int
    ) -> MutationResult:
        async with self.lock:
            await self._recover()
            current, source = await self._lookup(identifier)
            if current.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The skill version changed.", 412)
            if body is None:
                from zeekagent.modules.storage.api.workflow_versions import (
                    require_no_workflow_references,
                )

                await require_no_workflow_references(self.database, "skill", identifier)
            definition = (
                body.definition if body and body.definition is not None else current.definition
            )
            if definition.name != current.definition.name:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Create a new skill to change its name.", 422
                )
            if body is not None and body.definition is None:
                if current.source.scope == "plugin":
                    from zeekagent.modules.execution.internal.application.plugins import (
                        change_component,
                    )

                    assert body.enabled is not None
                    return await change_component(self.database, identifier, version, body.enabled)
                async with self.database.transaction() as transaction:
                    changed = await publish_skill(transaction, source, enabled=body.enabled)
                return MutationResult(
                    status_code=200,
                    body=changed.model_dump(mode="json"),
                    headers={"ETag": f'"{changed.version}"'},
                )
            if not current.source.writable:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "This skill definition source is read-only.", 403
                )
            project = await self.catalog.workspace_root(source.root.workspace_id)
            anchor = project or self.settings.data_dir
            relative = (source.directory / "SKILL.md").relative_to(anchor).as_posix()
            raw = render_skill(definition) if body else None
            change = SkillMutation(
                action="patch" if body else "delete",
                scope=source.root.scope,
                workspace_id=source.root.workspace_id,
                root=str(source.root.path),
                directory=str(source.directory),
                definition=definition,
                resource_paths=source.resource_paths,
                source_digest=bytes_digest(raw) if raw is not None else source.parsed.digest,
                byte_length=len(raw) if raw is not None else source.parsed.byte_length,
                enabled=body.enabled if body else False,
                expected_version=version,
                diagnostics=parse_skill(
                    raw,
                    directory_name=source.directory.name,
                ).diagnostics
                if raw is not None
                else source.parsed.diagnostics,
            )
            operation_id = new_id("skill_write")
            await self.mutations.prepare_write(
                operation_id,
                anchor,
                project is not None,
                relative,
                source.parsed.digest,
                raw,
                change.model_dump(mode="json"),
            )
            return await self._apply(operation_id)
