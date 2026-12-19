"""Publish validated package components under explicit ownership and immutable namespaces."""

from pathlib import Path

from sqlalchemy import insert

from zeekagent.adapters.engines.runtime.execution.api.skill_catalog import publish_skill
from zeekagent.adapters.engines.runtime.execution.api.skill_discovery import (
    DiscoveredSkill,
    SkillRoot,
)
from zeekagent.adapters.filesystem.api.package_installation import environment_python
from zeekagent.adapters.filesystem.api.skill_files import parse_skill
from zeekagent.adapters.storage.api.installation_tables import (
    plugin_components,
    plugin_installations,
)
from zeekagent.adapters.storage.api.resource_tables import resource_catalog, resource_versions
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.configuration import ResourceSource
from zeekagent.domain.installations import InstallationPlan, Plugin
from zeekagent.domain.mcp import (
    HttpConnectionConfig,
    McpFileEntry,
    McpServer,
    StdioConnectionConfig,
)
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import content_digest, sha256_hex, utc_now
from zeekagent.domain.workflow_resources import Workflow
from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.ports.api.packages import PackageComponent, PackageDefinition


def plugin_identity(plan: InstallationPlan, name: str) -> str:
    return "plugin_" + sha256_hex({"plan_id": plan.id, "name": name})[:32]


def skill_source(
    plan: InstallationPlan,
    target: Path,
    component: PackageComponent,
    files: dict[str, bytes],
    namespace: str | None = None,
) -> DiscoveredSkill:
    directory = target / component.path
    root = SkillRoot(
        target if namespace else target.parent,
        "plugin"
        if namespace
        else "workspace_zeek"
        if plan.write_scope.workspace_id
        else "user_zeek",
        plan.write_scope.workspace_id,
        namespace,
    )
    return DiscoveredSkill(
        root,
        directory.parent,
        parse_skill(
            files[component.path],
            directory_name=component.name,
        ),
        component.resource_paths,
    )


def mcp_entry(component: PackageComponent, target: Path, environment: Path | None) -> McpFileEntry:
    entry = McpFileEntry.model_validate(component.definition)
    connection = entry.connection
    if isinstance(connection, StdioConnectionConfig):

        def replace(value: str) -> str:
            return value.replace("${PLUGIN_ROOT}", str(target)).replace(
                "${PLUGIN_PYTHON}",
                str(environment_python(environment)) if environment else "python",
            )

        command = (
            str(environment_python(environment))
            if environment and connection.command in {"python", "python3", "${PLUGIN_PYTHON}"}
            else replace(connection.command)
        )
        connection = connection.model_copy(
            update={
                "command": command,
                "args": (
                    ["-B"]
                    if environment
                    and connection.command in {"python", "python3", "${PLUGIN_PYTHON}"}
                    else []
                )
                + [replace(value) for value in connection.args],
                "cwd": replace(connection.cwd) if connection.cwd else str(target),
                "env": dict(connection.env),
            }
        )
        entry = entry.model_copy(update={"connection": connection})
    return entry


async def publish_components(
    transaction: Transaction,
    plan: InstallationPlan,
    package: PackageDefinition,
    target_name: str,
    target: Path,
    files: dict[str, bytes],
    environment_id: str | None,
    environment_root: Path | None,
) -> str:
    if package.kind == "skill":
        discovered = skill_source(plan, target, package.components[0], files)
        return (await publish_skill(transaction, discovered, enabled=True)).id
    identifier = plugin_identity(plan, target_name)
    namespace = f"plugin:{plan.write_scope.workspace_id or 'user'}:{target_name}"
    now = utc_now()
    sources: list[ResourceSource] = []
    members: list[tuple[str, bool]] = []
    for component in package.components:
        if component.kind == "skill":
            discovered = skill_source(plan, target, component, files, namespace)
            skill = await publish_skill(transaction, discovered, enabled=True)
            sources.append(skill.source)
            members.append((skill.id, True))
            continue
        resource_id = (
            component.kind
            + "_"
            + sha256_hex({"plugin": identifier, "kind": component.kind, "name": component.name})[
                :32
            ]
        )
        source = ResourceSource(
            scope="plugin",
            scope_id=plan.write_scope.workspace_id,
            path=str(target / component.path),
            qualified_name=namespace + "/" + component.name,
            writable=False,
            digest=content_digest(component.definition),
        )
        if component.kind == "mcp":
            entry = mcp_entry(component, target, environment_root)
            server = McpServer(
                id=resource_id,
                created_at=now,
                updated_at=now,
                name=component.name,
                description=entry.description,
                connection=entry.connection,
                enabled=entry.enabled,
                source=source,
                authorization_status="required"
                if isinstance(entry.connection, HttpConnectionConfig)
                and entry.connection.auth.type != "none"
                else "not_required",
            )
            body = server.model_dump(mode="json")
            definition = entry.model_dump(mode="json")
            enabled = entry.enabled
        else:
            workflow = WorkflowDocument.model_validate(component.definition)
            workflow_resource = Workflow(
                id=resource_id,
                created_at=now,
                updated_at=now,
                name=str(workflow.display.get("name", workflow.id)),
                description=str(workflow.display.get("description", "")),
                source=source,
                enabled=False,
                current_version_id=None,
                node_types=sorted({node.type for node in workflow.nodes.values()}),
                template_document=workflow,
            )
            body = workflow_resource.model_dump(mode="json")
            definition = component.definition
            enabled = False
        await transaction.connection.execute(
            insert(resource_catalog).values(
                id=resource_id,
                version=1,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                kind=component.kind,
                root=str(target),
                relative_path=component.path,
                workspace_id=plan.write_scope.workspace_id,
                source_scope="plugin",
                source_key=component.name,
                entry_json=definition,
                source_digest=source.digest,
                enabled_override=enabled,
                deleted=False,
                snapshot_json=body,
            )
        )
        await transaction.connection.execute(
            insert(resource_versions).values(resource_id=resource_id, version=1, snapshot_json=body)
        )
        sources.append(source)
        members.append((resource_id, enabled))
    plugin = Plugin(
        id=identifier,
        created_at=now,
        updated_at=now,
        name=target_name,
        package_version=package.version,
        package_digest=package.digest,
        source=ResourceSource(
            scope="workspace_zeek" if plan.write_scope.workspace_id else "user_zeek",
            scope_id=plan.write_scope.workspace_id,
            path=str(target),
            qualified_name=namespace,
            writable=False,
            digest=package.digest,
        ),
        enabled=True,
        environment_id=environment_id,
        components=sources,
        status="installed",
        diagnostics=[
            Diagnostic(
                code="workflow_templates_require_compilation",
                severity="info",
                message="Compile workflow templates after their model and MCP "
                "dependencies are configured.",
            )
        ]
        if any(item.kind == "workflow" for item in package.components)
        else [],
    )
    await transaction.connection.execute(
        insert(plugin_installations).values(
            id=identifier,
            version=1,
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
            scope_key=plan.write_scope.workspace_id or "user",
            workspace_id=plan.write_scope.workspace_id,
            name=target_name,
            root=str(target),
            environment_id=environment_id,
            plan_id=plan.id,
            enabled=True,
            deleted=False,
            snapshot_json=plugin.model_dump(mode="json"),
        )
    )
    for resource_id, enabled in members:
        await transaction.connection.execute(
            insert(plugin_components).values(
                plugin_id=identifier, resource_id=resource_id, enabled=enabled
            )
        )
    return identifier
