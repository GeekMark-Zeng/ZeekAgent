"""Let an agent inspect and stop only the managed processes owned by its current run."""

import asyncio

from pydantic import JsonValue

from zeekagent.application.processes import ProcessService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.processes import Process, ProcessStop
from zeekagent.runtime.development_evidence import prior_evidence_runs


async def process_summary(service: ProcessService, process: Process) -> dict[str, JsonValue]:
    result: dict[str, JsonValue] = process.model_dump(mode="json")
    for name in ("stdout", "stderr"):
        identifier = getattr(process, f"{name}_artifact_id")
        if identifier is not None:
            _, data = await service.artifacts.content(identifier)
            result[name] = data[:8192].decode("utf-8", "replace")
            result[name + "_truncated"] = len(data) > 8192
    return result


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
