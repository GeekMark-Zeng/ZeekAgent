"""Validate portable workspace manifests and every declared byte before importing data."""

from pydantic import ValidationError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workspace_transfer import WorkspaceBundle
from zeekagent.modules.capabilities.files.api.files import ConfigurationDocument
from zeekagent.modules.capabilities.files.api.import_history_validation import (
    validate_history,
)
from zeekagent.modules.capabilities.files.api.package_files import package_path
from zeekagent.modules.capabilities.files.api.skill_files import parse_skill
from zeekagent.modules.capabilities.web.api.web_content import response_value
from zeekagent.modules.contracts.api.blob_identity import content_digest
from zeekagent.modules.execution.api.workflow_validation import validate_local


def read_bundle(files: dict[str, bytes], executable: set[str] | None = None) -> WorkspaceBundle:
    try:
        document = WorkspaceBundle.model_validate(response_value(files["workspace.json"]))
        if not document.selection or len(document.selection) != len(set(document.selection)):
            raise ValueError("A workspace bundle requires distinct selections.")
        referenced = {"workspace.json"}
        named_ids = [item.source_id for item in document.agents]
        named_ids.extend(item.source_id for item in document.skills)
        named_ids.extend(item.source_id for item in document.workflows)
        named_ids.extend(item.session.id for item in document.sessions)
        if len(named_ids) != len(set(named_ids)):
            raise ValueError("Portable named identities collide across resource categories.")
        for name in ("configuration", "sessions", "memories", "workflows", "skills", "agents"):
            if getattr(document, name) and name not in document.selection:
                raise ValueError("The bundle contains an undeclared selection.")
        for values in (document.agents, document.skills, document.workflows):
            ids = [item.source_id for item in values]
            if len(ids) != len(set(ids)):
                raise ValueError("Portable resource identities must be unique.")
        for skill in document.skills:
            prefix = "skills/"
            if not skill.files or not any(item.path.endswith("/SKILL.md") for item in skill.files):
                raise ValueError("A portable skill requires its full source.")
            roots = {
                item.path.split("/")[1] for item in skill.files if item.path.startswith(prefix)
            }
            if len(roots) != 1:
                raise ValueError("Each portable skill must have one source directory.")
            root = prefix + next(iter(roots)) + "/"
            if (
                parse_skill(
                    files[root + "SKILL.md"],
                ).definition
                != skill.definition
            ):
                raise ValueError("The skill declaration differs from its source bytes.")
            for item in skill.files:
                name = package_path(item.path)
                data = files[name]
                if not name.startswith(root) or name in referenced:
                    raise ValueError(
                        "Skill file references collide or escape their source directory."
                    )
                if len(data) != item.byte_length or content_digest(data) != item.digest:
                    raise ValueError("A skill file does not match its declared digest.")
                if executable is not None and item.executable != (name in executable):
                    raise ValueError("Skill execution metadata differs from the archive.")
                referenced.add(name)
        artifact_ids = set()
        for artifact in document.artifacts:
            if artifact.id in artifact_ids or artifact.status != "ready":
                raise ValueError("Portable artifact identities must be unique and ready.")
            artifact_ids.add(artifact.id)
            name = package_path("artifacts/" + artifact.digest[7:])
            data = files[name]
            if len(data) != artifact.byte_length or content_digest(data) != artifact.digest:
                raise ValueError("An artifact does not match its declared digest.")
            referenced.add(name)
        session_ids = set()
        for conversation in document.sessions:
            if conversation.session.id in session_ids:
                raise ValueError("Portable session identities must be unique.")
            session_ids.add(conversation.session.id)
            if conversation.session.workspace_id != document.workspace.id:
                raise ValueError("A session belongs to another workspace.")
            message_ids = [message.id for message in conversation.messages]
            if len(message_ids) != len(set(message_ids)):
                raise ValueError("A session contains duplicate message identities.")
            for message in conversation.messages:
                if any(
                    block.artifact_id not in artifact_ids
                    for block in message.content_blocks
                    if block.artifact_id
                ):
                    raise ValueError("A message references an absent artifact.")
        memory_ids = set()
        for memory in document.memories:
            if (
                memory.id in memory_ids
                or memory.scope != "workspace"
                or memory.scope_id != document.workspace.id
            ):
                raise ValueError(
                    "Memory identities must be unique and belong to the exported workspace."
                )
            memory_ids.add(memory.id)
        for workflow in document.workflows:
            validate_local(workflow.document, 64, 100000)
        if document.configuration is not None:
            ConfigurationDocument.model_validate(document.configuration)
        if referenced != files.keys():
            raise ValueError("The bundle contains undeclared files.")
        validate_history(document)
        return document
    except (ValueError, KeyError, IndexError, TypeError, RecursionError, ValidationError) as error:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "The workspace archive or its internal references are invalid.",
            422,
        ) from error
