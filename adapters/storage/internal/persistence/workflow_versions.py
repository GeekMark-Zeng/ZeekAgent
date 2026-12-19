"""Read immutable compilation snapshots and retain every direct resource dependency."""

from sqlalchemy import insert, select

from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.adapters.storage.internal.persistence.workflow_tables import (
    workflow_dependencies,
    workflow_versions,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.workflow_identity import dependency_digests
from zeekagent.domain.workflow_resources import WorkflowDependencies, WorkflowVersion


async def require_no_workflow_references(database: Database, kind: str, identifier: str) -> None:
    async with database.engine.connect() as connection:
        versions = list(
            (
                await connection.scalars(
                    select(workflow_dependencies.c.version_id)
                    .where(
                        workflow_dependencies.c.resource_kind == kind,
                        workflow_dependencies.c.resource_id == identifier,
                    )
                    .order_by(workflow_dependencies.c.version_id)
                    .limit(100)
                )
            ).all()
        )
    if versions:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Retained workflow versions reference this resource.",
            409,
            details={"workflow_version_ids": [value for value in versions]},
        )


def references(dependencies: WorkflowDependencies) -> dict[tuple[str, str], str]:
    result = {}
    for group in dependencies.skills.values():
        for item in group:
            result[("skill", item.skill.id)] = content_digest(item.model_dump(mode="json"))
    for agent in dependencies.agents.values():
        for source in agent.sources:
            result[("agent", source.id)] = source.digest
    for model in [
        *dependencies.models.values(),
        *(item for values in dependencies.fallbacks.values() for item in values),
    ]:
        if model.provider_resource_id is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "A frozen workflow model is missing its Provider identity.",
                409,
            )
        result[("provider", model.provider_resource_id)] = content_digest(
            model.provider.model_dump(mode="json")
        )
    for tool in [
        *dependencies.mcp.values(),
        *(item for items in dependencies.agent_mcp.values() for item in items),
    ]:
        result[("mcp", tool.server.id)] = content_digest(tool.server.model_dump(mode="json"))
        result[("mcp_tool", tool.tool.id)] = content_digest(tool.tool.model_dump(mode="json"))
    for child in dependencies.subgraphs.values():
        result[("workflow", child.workflow_id)] = content_digest(
            {
                "versions": [
                    digest
                    for digest in sorted(
                        {
                            item.compiled_graph_digest
                            for item in dependencies.subgraphs.values()
                            if item.workflow_id == child.workflow_id
                        }
                    )
                ]
            }
        )
        result[("workflow_version", child.id)] = child.compiled_graph_digest
    return result


async def publish_version(
    transaction: Transaction, version: WorkflowVersion, dependencies: WorkflowDependencies
) -> None:
    from zeekagent.adapters.storage.internal.persistence.workflow_skill_assets import (
        publish_skill_assets,
    )

    await transaction.connection.execute(
        insert(workflow_versions).values(
            id=version.id,
            version=version.version,
            created_at=version.created_at.isoformat(),
            updated_at=version.updated_at.isoformat(),
            workflow_id=version.workflow_id,
            document_digest=version.document_digest,
            compiled_graph_digest=version.compiled_graph_digest,
            snapshot_json=version.model_dump(mode="json", by_alias=True),
            dependencies_json=dependencies.model_dump(mode="json", by_alias=True),
        )
    )
    for (kind, identifier), digest in references(dependencies).items():
        await transaction.connection.execute(
            insert(workflow_dependencies).values(
                version_id=version.id,
                resource_kind=kind,
                resource_id=identifier,
                digest=digest,
            )
        )
    await publish_skill_assets(transaction, version, dependencies)


class WorkflowVersionRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def owner(self, version_id: str) -> str | None:
        async with self.database.engine.connect() as connection:
            return await connection.scalar(
                select(workflow_versions.c.workflow_id).where(workflow_versions.c.id == version_id)
            )

    async def get(
        self, workflow_id: str, version_id: str
    ) -> tuple[WorkflowVersion, WorkflowDependencies]:
        async with self.database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(workflow_versions).where(
                            workflow_versions.c.id == version_id,
                            workflow_versions.c.workflow_id == workflow_id,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workflow version not found.", 404)
        version = WorkflowVersion.model_validate(row["snapshot_json"])
        dependencies = WorkflowDependencies.model_validate(row["dependencies_json"])
        if (
            version.id != row["id"]
            or version.workflow_id != workflow_id
            or version.document_digest != row["document_digest"]
            or version.compiled_graph_digest != row["compiled_graph_digest"]
            or content_digest(version.document.model_dump(mode="json", by_alias=True))
            != version.document_digest
            or version.resource_digests != dependencies.digests
            or dependencies.digests != dependency_digests(dependencies)
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The stored workflow version failed its identity check.",
                409,
            )
        return version, dependencies

    async def closure(
        self, root: WorkflowVersion, max_depth: int, max_versions: int
    ) -> dict[str, tuple[WorkflowVersion, WorkflowDependencies]]:
        result: dict[str, tuple[WorkflowVersion, WorkflowDependencies]] = {}

        async def visit(version: WorkflowVersion, active: frozenset[str]) -> None:
            if version.id in active:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Workflow subgraphs contain a recursive version reference.",
                    409,
                )
            if len(active) >= max_depth:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "Workflow subgraph nesting exceeds its configured limit.",
                    413,
                )
            if version.id in result:
                return
            if len(result) >= max_versions:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "Workflow dependency closure exceeds its configured limit.",
                    413,
                )
            stored, dependencies = await self.get(version.workflow_id, version.id)
            if stored != version:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The subgraph snapshot differs from its immutable version.",
                    409,
                )
            result[version.id] = (stored, dependencies)
            for child in dependencies.subgraphs.values():
                await visit(child, active | {version.id})

        await visit(root, frozenset())
        return result
