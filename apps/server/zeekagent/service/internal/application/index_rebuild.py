"""Resume scoped index rebuilds without re-embedding entries already committed by the same job."""

from collections.abc import Awaitable, Callable

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.memory.api.memories import MemoryService
from zeekagent.adapters.engines.langgraph.memory.api.semantic_memory import index_signature
from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.storage.api.job_tables import jobs
from zeekagent.adapters.storage.api.jobs import JobLease, JobService, job_event, job_row
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import IndexRebuildJobResult, Job, JobStatus
from zeekagent.domain.memories import Memory
from zeekagent.domain.memory_indexes import (
    IndexName,
    IndexRebuild,
    IndexRebuildCancel,
    IndexRebuildPayload,
)
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import Page
from zeekagent.domain.runs import Usage
from zeekagent.domain.serialization import utc_now


class IndexRebuildService:
    def __init__(self, service: JobService, memories: MemoryService) -> None:
        self.jobs, self.memories, self.database = service, memories, service.database
        self.cancel_running: Callable[[str], Awaitable[None]] | None = None

    async def accept(self, request: IndexRebuild, key: str) -> MutationResult:
        path = "/api/v1/memory-index-jobs"
        semantics = request.model_dump(mode="json")
        existing = await self.database.replay("POST", path, key, semantics)
        if existing is not None:
            return existing
        if request.workspace_id:
            await ResourceService(self.database).get_workspace(request.workspace_id)
        provider = None
        if request.index_name == "memory_semantic":
            if self.memories.semantic is not None:
                provider = await self.memories.semantic.selected()
            if provider is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "Select an embedding provider before rebuilding its index.",
                    503,
                )
        payload = IndexRebuildPayload.model_validate(
            {
                **semantics,
                "provider": provider,
                "provider_id": provider.id if provider else None,
            }
        )
        return await self.jobs.enqueue(
            "index_rebuild",
            path,
            key,
            semantics,
            payload.model_dump(mode="json"),
            recovery_policy="restart",
        )

    async def persist(
        self, lease: JobLease, payload: IndexRebuildPayload, total: int | None
    ) -> None:
        async with self.database.transaction() as transaction:
            row = await job_row(transaction, lease.job.id)
            if row["worker_token"] != lease.token or row["status"] != "running":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The index job no longer owns its lease.", 409
                )
            current = Job.model_validate(row["snapshot_json"])
            updated = current.model_copy(
                update={
                    "version": current.version + 1,
                    "updated_at": utc_now(),
                    "diagnostics": [
                        *(
                            item
                            for item in current.diagnostics
                            if item.code != "index_rebuild_progress"
                        ),
                        Diagnostic(
                            code="index_rebuild_progress",
                            severity="info",
                            message="Index rebuild progress.",
                            details={
                                "processed": payload.cursor,
                                "total": total,
                                "items_indexed": payload.items_indexed,
                                "items_skipped": payload.items_skipped,
                            },
                        ),
                    ],
                }
            )
            await transaction.update_versioned(
                jobs,
                current.id,
                current.version,
                {
                    "updated_at": updated.updated_at.isoformat(),
                    "snapshot_json": updated.model_dump(mode="json"),
                    "payload_json": payload.model_dump(mode="json"),
                },
            )
            await job_event(transaction, updated)

    async def execute(self, lease: JobLease) -> IndexRebuildJobResult:
        payload = IndexRebuildPayload.model_validate(lease.payload)
        await self.persist(
            lease, payload, len(payload.sources) if payload.sources is not None else None
        )

        async def authorize() -> None:
            async with self.database.engine.connect() as connection:
                current = await connection.scalar(
                    select(jobs.c.worker_token).where(
                        jobs.c.id == lease.job.id, jobs.c.status == "running"
                    )
                )
            if current != lease.token:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The index job was cancelled or replaced.", 409
                )

        if payload.index_name == "memory_keyword":
            count = await self.memories.rebuild_keywords(payload.scope, payload.workspace_id)
            payload.cursor = payload.items_indexed = count
            await self.persist(lease, payload, count)
        else:
            semantic = self.memories.semantic
            assert semantic is not None and payload.provider is not None
            if lease.job.attempts > 1:
                payload.usage_complete = False
            if payload.sources is None:
                payload.sources = await self.memories.index_versions(
                    payload.scope, payload.workspace_id
                )
                await self.persist(lease, payload, len(payload.sources))
            while payload.cursor < len(payload.sources):
                current = await semantic.selected()
                if current is None or index_signature(current) != index_signature(payload.provider):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The selected embedding configuration changed; create a new rebuild job.",
                        409,
                    )
                batch = payload.sources[payload.cursor : payload.cursor + 50]
                selected: list[Memory] = []
                for identifier, version in batch:
                    try:
                        memory = await self.memories.get(identifier)
                    except ServiceError as error:
                        if error.code != ErrorCode.RESOURCE_NOT_FOUND:
                            raise
                    else:
                        if memory.version == version and memory.status == "active":
                            selected.append(memory)
                if selected:
                    usage, observed = await semantic.rebuild(
                        selected, payload.provider, lease.job.id, authorize
                    )
                    if observed:
                        if not payload.usage_observed:
                            payload.usage = usage
                        else:
                            counts = {}
                            for field in ("input_tokens", "output_tokens", "total_tokens"):
                                first, second = getattr(payload.usage, field), getattr(usage, field)
                                counts[field] = (
                                    first + second
                                    if first is not None and second is not None
                                    else None
                                )
                            payload.usage = Usage.model_validate({**counts, "source": "provider"})
                        payload.usage_observed = True
                indexed = 0
                for memory in selected:
                    try:
                        current_memory = await self.memories.get(memory.id)
                    except ServiceError as error:
                        if error.code != ErrorCode.RESOURCE_NOT_FOUND:
                            raise
                    else:
                        indexed += int(current_memory == memory)
                payload.items_indexed += indexed
                payload.items_skipped += len(batch) - indexed
                payload.cursor += len(batch)
                await self.persist(lease, payload, len(payload.sources))
        return IndexRebuildJobResult(
            index_name=payload.index_name,
            items_indexed=payload.items_indexed,
            items_skipped=payload.items_skipped,
            scope=payload.scope,
            workspace_id=payload.workspace_id,
            usage=payload.usage if payload.usage_complete else Usage(),
            diagnostics=[]
            if payload.usage_complete
            else [
                Diagnostic(
                    code="index_usage_incomplete",
                    severity="warning",
                    message="An interrupted attempt may have unobserved embedding usage.",
                )
            ],
        )

    async def list(
        self,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
        status: JobStatus | None = None,
        index_name: IndexName | None = None,
    ) -> Page[Job]:
        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            query = select(jobs.c.snapshot_json).where(jobs.c.kind == "index_rebuild")
            if status is not None:
                query = query.where(jobs.c.status == status)
            if index_name is not None:
                query = query.where(jobs.c.payload_json["index_name"].as_string() == index_name)
            return list(await transaction.connection.scalars(query.order_by(jobs.c.ordinal)))

        page = await Paginator(self.database).page(
            {"kind": "index_rebuild", "status": status, "index_name": index_name},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return Page[Job].model_validate(page.model_dump())

    async def cancel(
        self, identifier: str, request: IndexRebuildCancel, version: int, key: str
    ) -> MutationResult:
        if request.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree.", 422
            )

        async def cancel(transaction: Transaction) -> MutationResult:
            row = await job_row(transaction, identifier)
            job = Job.model_validate(row["snapshot_json"])
            if job.kind != "index_rebuild":
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "Index rebuild job not found.", 404
                )
            if job.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The job version changed.", 412)
            if job.status == "recovery_required":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "Reconcile the interrupted job first.", 409
                )
            if job.status in {"queued", "running"}:
                job = job.model_copy(
                    update={
                        "status": "cancelled",
                        "version": version + 1,
                        "updated_at": utc_now(),
                        "diagnostics": [
                            *job.diagnostics,
                            Diagnostic(
                                code="index_rebuild_cancelled",
                                severity="info",
                                message="Index rebuild cancelled. Committed entries remain usable. "
                                "In-flight usage may be unknown.",
                            ),
                        ],
                    }
                )
                await transaction.update_versioned(
                    jobs,
                    identifier,
                    version,
                    {
                        "status": "cancelled",
                        "worker_token": None,
                        "updated_at": job.updated_at.isoformat(),
                        "snapshot_json": job.model_dump(mode="json"),
                    },
                )
                await job_event(transaction, job)
            return MutationResult(
                status_code=200,
                body=job.model_dump(mode="json"),
                headers={"ETag": f'"{job.version}"'},
            )

        result = await self.database.mutate(
            "POST",
            f"/api/v1/memory-index-jobs/{identifier}/cancel",
            key,
            request.model_dump(mode="json"),
            cancel,
        )
        if result.body["status"] == "cancelled" and self.cancel_running is not None:
            await self.cancel_running(identifier)
        return result
