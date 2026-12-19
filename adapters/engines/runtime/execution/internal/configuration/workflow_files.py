"""Read bounded declarative workflow files without importing or executing their resources."""

from dataclasses import dataclass
from pathlib import Path

import yaml

from zeekagent.adapters.engines.runtime.execution.internal.application.workflow_conversion import (
    parse_yaml,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.workflow_validation import (
    validate_local,
)
from zeekagent.adapters.filesystem.api.atomic_file import bytes_digest, read_bytes
from zeekagent.adapters.filesystem.api.resource_files import resource_path
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.workflows import WorkflowDocument


def display_metadata(document: WorkflowDocument) -> tuple[str, str]:
    name = document.display.get("name", document.id)
    description = document.display.get("description", "")
    if not isinstance(name, str) or not name:
        raise ServiceError(
            ErrorCode.INVALID_WORKFLOW, "Workflow display.name must be nonempty text.", 422
        )
    if not isinstance(description, str):
        raise ServiceError(
            ErrorCode.INVALID_WORKFLOW, "Workflow display.description must be text.", 422
        )
    return name, description


@dataclass(frozen=True)
class WorkflowFile:
    root: Path
    relative_path: str
    workspace_id: str | None
    document: WorkflowDocument
    source_digest: str

    @property
    def name(self) -> str:
        return display_metadata(self.document)[0]

    @property
    def description(self) -> str:
        return display_metadata(self.document)[1]


def execution_digest(document: WorkflowDocument) -> str:
    value = document.model_dump(mode="json", by_alias=True)
    value.pop("display", None)
    return content_digest(value)


def render_workflow(document: WorkflowDocument, name: str, description: str) -> bytes:
    value = document.model_dump(mode="json", by_alias=True)
    value["display"] = {**document.display, "name": name, "description": description}
    return yaml.safe_dump(value, allow_unicode=True, sort_keys=False).encode("utf-8")


def read_workflows(
    root: Path,
    workspace_id: str | None,
    *,
    max_bytes: int,
    max_depth: int,
    max_items: int,
) -> tuple[list[WorkflowFile], list[Diagnostic]]:
    relative = ".zeek/workflows" if workspace_id else "workflows"
    folder = resource_path(root, relative)
    if not folder.exists():
        return [], []
    paths = sorted(path for path in folder.iterdir() if path.suffix.lower() in {".yaml", ".yml"})
    if len(paths) > 256:
        raise ServiceError(
            ErrorCode.CAPACITY_EXCEEDED, "The workflow directory exceeds 256 definitions.", 409
        )
    files, diagnostics = [], []
    total = 0
    identities: set[str] = set()
    for path in paths:
        raw = None
        try:
            checked = resource_path(root, path.relative_to(root).as_posix())
            if checked.stat().st_nlink != 1:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Workflow files cannot share inodes.", 403
                )
            raw = read_bytes(checked)
            if raw is None:
                continue
            total += len(raw)
            if total > max_bytes * 8:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "The workflow directory exceeds its total byte limit.",
                    413,
                )
            document = parse_yaml(raw.decode("utf-8"), max_bytes, max_depth, max_items)
            validate_local(document, max_depth, max_items)
            source = WorkflowFile(
                root, path.relative_to(root).as_posix(), workspace_id, document, bytes_digest(raw)
            )
            _ = source.name, source.description
            if document.id in identities:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The workflow source layer has duplicate document IDs.",
                    409,
                )
            identities.add(document.id)
            files.append(source)
        except (ServiceError, OSError, UnicodeError) as error:
            if total > max_bytes * 8:
                raise
            diagnostics.append(
                Diagnostic(
                    code="invalid_workflow_source",
                    severity="error",
                    path=str(path),
                    message=error.message
                    if isinstance(error, ServiceError)
                    else "The workflow source cannot be read.",
                    details={"source_digest": bytes_digest(raw)},
                )
            )
    duplicate_paths = {
        item.path for item in diagnostics if "duplicate document IDs" in item.message
    }
    if duplicate_paths:
        # A conflicting layer cannot silently select whichever file was scanned first.
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Resolve duplicate workflow IDs before using this source layer.",
            409,
        )
    return files, diagnostics
