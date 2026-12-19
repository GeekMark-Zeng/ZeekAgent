"""Let an agent inspect and stop only the managed processes owned by its current run."""

import asyncio
from collections.abc import Callable

from pydantic import JsonValue

from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process, ProcessStop
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    command_assertion_support,
)
from zeekagent.modules.agent.internal.verification.cli_transaction_evidence import (
    LaunchProof,
    launch_proof,
)
from zeekagent.modules.execution.api.development_evidence import prior_evidence_runs
from zeekagent.modules.execution.api.processes import ProcessService


async def process_summary(
    service: ProcessService,
    process: Process,
    *,
    max_output_bytes: int = 8192,
    index_stderr: Callable[[str, Artifact], None] | None = None,
) -> dict[str, JsonValue]:
    if max_output_bytes < 128:
        raise ValueError("The process preview must allow at least 128 bytes.")
    result: dict[str, JsonValue] = process.model_dump(mode="json")
    for name in ("stdout", "stderr"):
        identifier = getattr(process, f"{name}_artifact_id")
        if identifier is not None:
            metadata, data = await service.artifacts.content(identifier)
            text = data.decode("utf-8", "replace")
            if (
                name == "stderr"
                and index_stderr is not None
                and metadata.status == "ready"
                and metadata.id == identifier
                and metadata.origin.get("kind") == "process"
                and metadata.origin.get("process_id") == process.id
                and metadata.origin.get("run_id") == process.run_id
                and metadata.origin.get("stream") == "stderr"
                and metadata.origin.get("complete") is True
            ):
                # Derive the small method index before shortening the display preview.
                await asyncio.to_thread(index_stderr, text, metadata)
            normalized = text.encode("utf-8")
            truncated = len(normalized) > max_output_bytes
            if truncated:
                marker = b"\n[... middle omitted ...]\n"
                available = max_output_bytes - len(marker)
                head = available * 3 // 4
                tail = available - head
                text = (
                    normalized[:head].decode("utf-8", "ignore")
                    + marker.decode()
                    + normalized[-tail:].decode("utf-8", "ignore")
                )
            result[name] = text
            result[name + "_truncated"] = truncated
    return result


async def command_preview(
    service: ProcessService,
    process: Process,
    operation: Operation,
    *,
    max_output_bytes: int,
    logs: dict[str, str] | None = None,
    launches: dict[str, LaunchProof] | None = None,
) -> dict[str, JsonValue]:
    support: dict[str, JsonValue] = {}

    def index_stderr(log: str, artifact: Artifact) -> None:
        if logs is not None:
            # Use the complete service-owned receipt only in this transient preflight.
            logs[process.id] = log
        if launches is not None and (
            proof := launch_proof(
                process, artifact.digest, artifact.origin, operation.normalized_action
            )
        ):
            launches[process.id] = proof
        support.update(
            command_assertion_support(
                operation.normalized_action,
                receipt={"id": process.id, "exit_code": process.exit_code, "stderr": log},
            )
        )

    summary = await process_summary(
        service,
        process,
        max_output_bytes=max_output_bytes,
        index_stderr=index_stderr if process.exit_code == 0 else None,
    )
    summary["assertion_support"] = support or command_assertion_support(operation.normalized_action)
    return summary


async def process_tool(
    service: ProcessService,
    run_id: str,
    name: str,
    identifier: str,
    key: str,
    wait_seconds: int = 0,
    invocation_id: str | None = None,
) -> dict[str, JsonValue]:
    resource = await service.get(identifier)
    prior = False
    if resource.run_id != run_id:
        if name == "get_process" and resource.status in {"exited", "failed"}:
            async with service.database.engine.connect() as connection:
                compatible = await prior_evidence_runs(
                    connection, run_id, resource.execution_context
                )
            source = compatible.get(resource.run_id or "")
            prior = source is not None and source["generation"] == resource.generation
        if not prior:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The process belongs to another run.", 403
            )
    if not prior and invocation_id is not None and resource.invocation_id != invocation_id:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The process belongs to another invocation.", 403
        )
    if name == "stop_process" and resource.status in {"starting", "running"}:
        await service.stop(
            identifier,
            ProcessStop(
                expected_version=resource.version,
                expected_generation=resource.generation,
                reason="The owning agent requested termination.",
            ),
            resource.version,
            key,
        )
    active = service.active.get(identifier)
    if active is not None and wait_seconds:
        await asyncio.wait([active.task], timeout=wait_seconds)
    return await process_summary(service, await service.get(identifier))
