"""Retain captured skill assets for the lifetime of each immutable workflow version."""

from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.serialization import sha256_hex
from zeekagent.domain.workflow_resources import WorkflowDependencies, WorkflowVersion


async def publish_skill_assets(
    transaction: Transaction, version: WorkflowVersion, dependencies: WorkflowDependencies
) -> None:
    written = set()
    for group in dependencies.skills.values():
        for item in group:
            for path, blob in item.resources.items():
                identifier = "artifact_workflow_skill_" + sha256_hex(
                    {
                        "version": version.id,
                        "skill": item.skill.id,
                        "path": path,
                    }
                )
                if identifier in written:
                    continue
                written.add(identifier)
                artifact = Artifact(
                    id=identifier,
                    created_at=version.created_at,
                    updated_at=version.created_at,
                    digest=blob.digest,
                    byte_length=blob.byte_length,
                    media_type="application/octet-stream",
                    filename=path.rsplit("/", 1)[-1],
                    status="ready",
                    content_url=f"/api/v1/artifacts/{identifier}/content",
                    origin={
                        "kind": "workflow_skill",
                        "workflow_version_id": version.id,
                        "skill_id": item.skill.id,
                        "path": path,
                    },
                )
                await transaction.connection.execute(
                    insert(artifacts).values(
                        id=identifier,
                        snapshot_json=artifact.model_dump(mode="json"),
                    )
                )
                await transaction.connection.execute(
                    insert(retention_pins).values(
                        target_kind="artifact",
                        target_id=identifier,
                        owner_kind="workflow_version",
                        owner_id=version.id,
                        reason="Immutable workflow skill asset",
                    )
                )
