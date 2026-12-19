"""Replay deterministic declarative import steps through existing coordinated file services."""

import asyncio
from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.runtime.agent.api.agents import AgentService
from zeekagent.adapters.engines.runtime.agent.api.workflows import WorkflowService
from zeekagent.adapters.engines.runtime.execution.api.agent_definitions import resolve_definition
from zeekagent.adapters.engines.runtime.execution.api.mutations import ConfigurationMutations
from zeekagent.adapters.engines.runtime.execution.api.skills import SkillService
from zeekagent.adapters.engines.runtime.execution.api.workflow_files import display_metadata
from zeekagent.adapters.filesystem.api.atomic_file import serialize_document
from zeekagent.adapters.filesystem.api.files import ConfigurationDocument
from zeekagent.adapters.filesystem.api.resource_files import resource_path
from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.import_history import imported_id
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.domain.agents import AgentCreate, AgentDefinition
from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.skills import SkillCreate
from zeekagent.domain.workflow_resources import WorkflowCreate
from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.domain.workspace_transfer import WorkspaceBundle, WorkspaceImportPayload


class ImportDeclarations:
    def __init__(
        self, agents: AgentService, skills: SkillService, workflows: WorkflowService
    ) -> None:
        self.agents, self.skills, self.workflows = agents, skills, workflows
        self.database = agents.database
        self.mutations = ConfigurationMutations(self.database, agents.mutations.lock_directory)

    async def write(
        self,
        payload: WorkspaceImportPayload,
        name: str,
        relative: str | None,
        content: bytes,
        expected: str,
    ) -> None:
        operation_id = imported_id(payload.transfer_id, "import_write", name)
        try:
            await self.mutations.get(operation_id)
        except ServiceError as error:
            if error.status_code != 404:
                raise
            await self.mutations.prepare_write(
                operation_id,
                Path(payload.root),
                True,
                relative,
                expected,
                content,
                {"resource_kind": "workspace_import", "workspace_id": payload.workspace_id},
            )

        async def finish(transaction: Transaction, value: dict[str, JsonValue]) -> MutationResult:
            if relative is None:
                row = (
                    (
                        await transaction.connection.execute(
                            select(workspaces).where(workspaces.c.id == payload.workspace_id)
                        )
                    )
                    .mappings()
                    .one()
                )
                await transaction.update_versioned(
                    workspaces,
                    payload.workspace_id,
                    row["version"],
                    {"configuration_version": row["configuration_version"] + 1},
                )
            return MutationResult(status_code=200, body={"path": relative})

        await self.mutations.apply(operation_id, finish)

    async def apply(
        self, payload: WorkspaceImportPayload, bundle: WorkspaceBundle, files: dict[str, bytes]
    ) -> dict[str, int]:
        counts: dict[str, int] = {name: 0 for name in payload.selection}
        scope = WriteScope(scope="workspace", workspace_id=payload.workspace_id)
        if "configuration" in payload.selection and payload.configuration is not None:
            assert payload.configuration_base_digest is not None
            await self.write(
                payload,
                "configuration",
                None,
                serialize_document(ConfigurationDocument.model_validate(payload.configuration)),
                payload.configuration_base_digest,
            )
            counts["configuration"] = 1
        if "skills" in payload.selection:
            for item in bundle.skills:
                name = payload.names[item.source_id]
                definition = item.definition.model_copy(update={"name": name})
                await self.skills.create(
                    SkillCreate(definition=definition, write_scope=scope, enabled=False),
                    imported_id(payload.transfer_id, "import_skill", item.source_id),
                )
                prefix = item.files[0].path.split("/", 2)[:2]
                root = "/".join(prefix) + "/"
                for entry in item.files:
                    relative = entry.path.removeprefix(root)
                    if relative == "SKILL.md":
                        continue
                    target = ".zeek/skills/" + name + "/" + relative
                    await self.write(payload, entry.path, target, files[entry.path], "missing")
                    if entry.executable:
                        path = resource_path(Path(payload.root), target)
                        await asyncio.to_thread(path.chmod, path.stat().st_mode | 0o100)
                counts["skills"] += 1
        references = {
            item.source_id: payload.names[item.source_id]
            for item in bundle.agents
            if item.source_id in payload.names
        }
        references.update(
            {
                item.qualified_name: payload.names[item.source_id]
                for item in bundle.agents
                if item.source_id in payload.names
            }
        )
        skill_refs = {
            item.source_id: payload.names[item.source_id]
            for item in bundle.skills
            if item.source_id in payload.names
        }
        skill_refs.update(
            {
                item.qualified_name: payload.names[item.source_id]
                for item in bundle.skills
                if item.source_id in payload.names
            }
        )
        for collection, bindings in ((bundle.agents, references), (bundle.skills, skill_refs)):
            for candidate in collection:
                if candidate.source_id not in payload.names:
                    continue
                name = candidate.definition.name
                if sum(item.definition.name == name for item in collection) == 1:
                    bindings[name] = payload.names[candidate.source_id]
        if "agents" in payload.selection:
            for agent_item in bundle.agents:
                resolved = resolve_definition(agent_item.definition)
                agent_definition = AgentDefinition.model_validate(
                    {
                        **resolved.model_dump(mode="json"),
                        "name": payload.names[agent_item.source_id],
                        "model_ref": None,
                        "delegation": resolved.delegation.model_copy(
                            update={
                                "template_refs": [
                                    references.get(value, value)
                                    for value in resolved.delegation.template_refs
                                ]
                            }
                        ).model_dump(mode="json"),
                        "skills": [skill_refs.get(value, value) for value in resolved.skills],
                    }
                )
                await self.agents.create(
                    AgentCreate(definition=agent_definition, write_scope=scope, enabled=False),
                    imported_id(payload.transfer_id, "import_agent", agent_item.source_id),
                )
                counts["agents"] += 1
        if "workflows" in payload.selection:
            for workflow_item in bundle.workflows:
                document = workflow_item.document.model_copy(deep=True)
                document.id = payload.names[workflow_item.source_id]
                for node_id, node in document.nodes.items():
                    if node.type == "agent":
                        document.nodes[node_id] = node.model_copy(
                            update={
                                "agent_ref": references.get(node.agent_ref, node.agent_ref),
                                "model_ref": None,
                            }
                        )
                    elif node.type == "subgraph":
                        for source in bundle.workflows:
                            if source.source_id in payload.names and node.workflow_ref in {
                                source.source_id,
                                source.qualified_name,
                                source.document.id,
                            }:
                                document.nodes[node_id] = node.model_copy(
                                    update={
                                        "workflow_ref": (
                                            f"workspace:{payload.workspace_id}:"
                                            + payload.names[source.source_id]
                                        )
                                    }
                                )
                                break
                document = WorkflowDocument.model_validate(
                    document.model_dump(mode="json", by_alias=True)
                )
                display_name, description = display_metadata(document)
                await self.workflows.create(
                    WorkflowCreate(
                        name=display_name,
                        description=description,
                        document=document,
                        write_scope=scope,
                        enabled=False,
                    ),
                    imported_id(payload.transfer_id, "import_workflow", workflow_item.source_id),
                )
                counts["workflows"] += 1
        return counts
