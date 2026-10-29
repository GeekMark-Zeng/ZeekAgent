"""Convert declarative workflow drafts without resolving or executing their dependencies."""

import asyncio
import json
from collections.abc import Iterator
from typing import Any

import yaml
from jsonschema import Draft202012Validator, SchemaError
from pydantic import ValidationError
from yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent, ScalarEvent

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.workflows import (
    WorkflowConversion,
    WorkflowConversionResult,
    WorkflowDocument,
)
from zeekagent.modules.capabilities.files.api.files import UniqueSafeLoader
from zeekagent.modules.execution.internal.application.workflow_structure import (
    check_workflow_structure,
)
from zeekagent.modules.storage.api.transactions import Database, MutationResult, Transaction


def schema_documents(document: WorkflowDocument) -> Iterator[tuple[str, dict[str, Any]]]:
    yield "/input_schema", document.input_schema
    yield "/output_schema", document.output_schema
    yield "/state_schema", document.state_schema
    for name, schema in document.definitions.items():
        yield f"/$defs/{name}", schema
    for name, node in document.nodes.items():
        yield f"/nodes/{name}/input_schema", node.input_schema
        if node.output_schema is not None:
            yield f"/nodes/{name}/output_schema", node.output_schema


def check_tree_budget(value: Any, max_depth: int, max_items: int) -> None:
    pending = [(value, 0)]
    total = 0
    while pending:
        current, depth = pending.pop()
        total += 1
        if isinstance(current, (dict, list)):
            depth += 1
            if depth > max_depth:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "The workflow nesting limit was exceeded.", 413
                )
            if isinstance(current, dict):
                total += len(current)
                pending.extend((item, depth) for item in current.values())
            else:
                pending.extend((item, depth) for item in current)
        if total > max_items:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE, "The workflow structure limit was exceeded.", 413
            )


def parse_yaml(source: str, max_bytes: int, max_depth: int, max_items: int) -> WorkflowDocument:
    if len(source.encode("utf-8")) > max_bytes:
        raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The workflow source is too large.", 413)
    try:
        depth = total = 0
        for event in yaml.parse(source):
            if isinstance(event, AliasEvent):
                raise ServiceError(
                    ErrorCode.INVALID_WORKFLOW, "Workflow YAML aliases are not supported.", 422
                )
            if isinstance(event, CollectionStartEvent):
                depth += 1
            elif isinstance(event, CollectionEndEvent):
                depth -= 1
            if isinstance(event, (CollectionStartEvent, ScalarEvent)):
                total += 1
            if depth > max_depth or total > max_items:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "The workflow structure limit was exceeded.", 413
                )
        value = yaml.load(source, Loader=UniqueSafeLoader)
        json.dumps(value, allow_nan=False)
        return WorkflowDocument.model_validate(value)
    except ServiceError:
        raise
    except (yaml.YAMLError, ValueError, TypeError, RecursionError) as error:
        details: dict[str, Any] = {}
        mark = getattr(error, "problem_mark", None)
        if mark is not None:
            details = {"line": mark.line + 1, "column": mark.column + 1}
        if isinstance(error, ValidationError):
            details["fields"] = [
                "/".join(map(str, item["loc"])) for item in error.errors(include_input=False)[:20]
            ]
        raise ServiceError(
            ErrorCode.INVALID_WORKFLOW,
            "The workflow source is not a valid V1 document.",
            422,
            details=details,
        ) from None


def check_schema_syntax(document: WorkflowDocument) -> None:
    for path, schema in schema_documents(document):
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as error:
            raise ServiceError(
                ErrorCode.INVALID_WORKFLOW,
                "A workflow JSON Schema is malformed.",
                422,
                details={"path": path, "keyword": str(error.validator)},
            ) from None


def declared_dependencies(document: WorkflowDocument) -> list[str]:
    references = set()
    for node in document.nodes.values():
        if node.type == "agent":
            references.add("agent:" + node.agent_ref)
            if node.model_ref is not None:
                references.add("model:" + node.model_ref)
            references.update("tool:" + name for name in node.tools)
        elif node.type == "mcp_tool":
            references.add("mcp:" + node.server_ref + "/" + node.tool_name)
        elif node.type == "subgraph":
            references.add("workflow:" + node.workflow_ref + "#" + node.workflow_digest)
    return sorted(references)


class WorkflowConversionService:
    def __init__(self, database: Database, max_bytes: int, max_depth: int, max_items: int) -> None:
        self.database = database
        self.max_bytes = max_bytes
        self.max_depth = max_depth
        self.max_items = max_items
        self.capacity = asyncio.Semaphore(2)

    async def convert(self, request: WorkflowConversion, key: str) -> MutationResult:
        semantics = request.model_dump(mode="json", by_alias=True, exclude_unset=True)
        replay = await self.database.replay("POST", "/api/v1/workflow-conversions", key, semantics)
        if replay is not None:
            return replay
        if request.source == "conversation":
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Conversation inference requires the workflow drafting executor.",
                503,
            )
        async with self.capacity:
            body = await asyncio.to_thread(self._convert, request)

        async def publish(transaction: Transaction) -> MutationResult:
            return MutationResult(status_code=200, body=body)

        return await self.database.mutate(
            "POST", "/api/v1/workflow-conversions", key, semantics, publish
        )

    def _convert(self, request: WorkflowConversion) -> dict[str, Any]:
        document = (
            request.document
            if request.source == "graph"
            else parse_yaml(request.yaml or "", self.max_bytes, self.max_depth, self.max_items)
        )
        assert document is not None
        value = document.model_dump(mode="json", by_alias=True, exclude_unset=True)
        check_tree_budget(value, self.max_depth, self.max_items)
        check_schema_syntax(document)
        check_workflow_structure(document, self.max_depth, self.max_items)
        rendered = (
            yaml.safe_dump(value, allow_unicode=True, sort_keys=False)
            if request.target == "yaml"
            else None
        )
        diagnostics = [
            Diagnostic(
                code="workflow_draft_uncompiled",
                severity="info",
                message=(
                    "Format conversion preserves a draft; graph semantics, resources, and "
                    "permissions must be validated before execution."
                ),
            )
        ]
        unused = request.model_fields_set - {
            "source",
            "target",
            "document" if request.source == "graph" else "yaml",
        }
        if unused:
            diagnostics.append(
                Diagnostic(
                    code="unused_conversion_fields",
                    severity="warning",
                    message="Fields belonging to another source were not used.",
                    details={"fields": [field for field in sorted(unused)]},
                )
            )
        result = WorkflowConversionResult(
            document=document if request.target == "graph" else None,
            yaml=rendered,
            diagnostics=diagnostics,
            inferred_dependencies=declared_dependencies(document),
            requires_confirmation=True,
        )
        body = result.model_dump(mode="json", by_alias=True, exclude_unset=True)
        if len(json.dumps(body, ensure_ascii=False).encode("utf-8")) > self.max_bytes:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE,
                "The converted workflow exceeds the response size limit.",
                413,
            )

        return body
