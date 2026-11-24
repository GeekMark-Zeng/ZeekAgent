"""Persist coordination preferences with the shared Store journal and keyword index."""

import asyncio
import json
from collections.abc import Sequence

from pydantic import JsonValue
from sqlalchemy import Float, String, insert, select, text, update
from sqlalchemy.exc import OperationalError

from zeekagent.domain.coordination_memories import (
    CoordinationMemory,
    CoordinationMemoryBasis,
    CoordinationMemoryPage,
    CoordinationMemoryReceipt,
    InferredLesson,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import HyperExperienceJobResult
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.serialization import canonical_json, content_digest, new_id, utc_now
from zeekagent.modules.contracts.api.coordination import CoordinationRoute
from zeekagent.modules.contracts.api.coordinator_models import (
    FrozenCoordinationModel,
    LoadUserModels,
    ModelLookup,
)
from zeekagent.modules.storage.internal.application.jobs import JobLease
from zeekagent.modules.storage.internal.application.memory_facts import MemoryFactRepository
from zeekagent.modules.storage.internal.application.memory_journal import MemoryJournal, fingerprint
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.experience_sources import (
    ACTION,
    ExperienceSource,
    require_extraction,
    source_policy,
    unavailable,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.index_sources import routed_origins
from zeekagent.modules.storage.internal.persistence.hyperagent.memory_sources import (
    memory_origins,
    unavailable_experiences,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.planning import frozen_model
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import selection
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import transitions
from zeekagent.modules.storage.internal.persistence.memory_tables import (
    memory_catalog,
    memory_suppressions,
    user_identity,
)
from zeekagent.modules.storage.internal.persistence.search import search_tokens
from zeekagent.modules.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)

# Function words alone establish no topical link between independent objectives.
_FUNCTION_WORDS = frozenset(
    "a an the of in on to at by for from with and or is are be being been its it their this that "
    "these those my our your you we i also as do does did please would could should will can "
    "\u8fd9\u4e2a \u90a3\u4e2a \u4e00\u4e2a \u6211\u4eec \u53ef\u4ee5 \u8bf7\u95ee \u9700\u8981 "
    "\u4e00\u4e0b \u8fdb\u884c \u5982\u4f55 \u600e\u4e48".split()
)


def receipt(memory: CoordinationMemory) -> MutationResult:
    result = CoordinationMemoryReceipt(
        id=memory.id, version=memory.version, supersedes=memory.supersedes
    )
    return MutationResult(
        status_code=200,
        body=result.model_dump(mode="json"),
        headers={"ETag": f'"{memory.version}"'},
    )


class CoordinationMemoryJournal:
    def __init__(
        self,
        db: Database,
        journal: MemoryJournal,
        facts: MemoryFactRepository,
        lock: asyncio.Lock,
        load_models: LoadUserModels | None = None,
    ):
        self.db, self.journal, self.facts, self.lock = db, journal, facts, lock
        self.load_models = load_models

    async def has_preferences(self) -> bool:
        async with self.db.engine.connect() as conn:
            m = memory_catalog.c
            return bool(
                await conn.scalar(
                    select(
                        select(m.id)
                        .join(
                            transitions,
                            (transitions.c.scope_id == m.id)
                            & (transitions.c.scope_kind == "coordination_memory"),
                        )
                        .where(
                            m.scope == "coordination",
                            m.scope_id == user_identity(),
                            ~m.deleted,
                            transitions.c.status == "active",
                        )
                        .exists()
                    )
                )
            )

    async def _recover(self) -> None:
        try:
            await self.journal.recover()
        except ServiceError:
            raise
        except Exception as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The preference is saved for recovery when the Store is available.",
                503,
                retryable=True,
            ) from error

    async def settle(self) -> None:
        async with self.lock:
            await self._recover()

    async def prepare_preference(
        self,
        tx: Transaction,
        *,
        goal: str,
        source: str,
        revision: int,
        original: str,
        span: tuple[int, int],
        epoch: str,
        model: FrozenCoordinationModel | None,
    ) -> None:
        start, end = span
        owner = await tx.connection.scalar(select(user_identity()))
        if not isinstance(owner, str):
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The local user identity is unavailable.", 503
            )
        basis = CoordinationMemoryBasis(
            objective_id=goal,
            input_id=source,
            input_revision=revision,
            input_digest=content_digest(original),
            start_offset=start,
            end_offset=end,
            strength="user_statement",
            policy_revision=model.config_revision if model else None,
        )
        now = utc_now()
        memory = CoordinationMemory(
            id=new_id("memory"),
            scope_id=owner,
            basis=basis,
            created_at=now,
            updated_at=now,
            content=original[start:end],
            category="preference",
            confidence=1,
            source_ids=[source],
            source_digest=content_digest(basis.model_dump(mode="json")),
            never_forget=False,
            status="active",
        )
        await self._origin(
            tx,
            memory,
            epoch,
            {
                **model.model_dump(mode="json", include={"config_revision", "index_route"}),
                "routes": dict(model.coordination_routes),
            }
            if model
            else {},
        )
        await self.journal.prepare(
            tx,
            memory,
            {},
            receipt(memory),
            method="POST",
            path="/internal/coordination-preferences",
        )

    async def _origin(
        self,
        tx: Transaction,
        memory: CoordinationMemory,
        epoch: str,
        policy: dict[str, JsonValue],
        *,
        proposed: bool = False,
    ) -> None:
        now = utc_now().isoformat()
        basis = memory.basis
        await tx.connection.execute(
            insert(transitions).values(
                id=new_id("htransition"),
                objective_id=basis.objective_id,
                scope_kind="coordination_memory",
                scope_id=memory.id,
                cause_ref=basis.input_id,
                expected_version=memory.version,
                input_revision=basis.input_revision,
                database_epoch=epoch,
                action="remember_preference",
                status="proposed" if proposed else "active",
                coordinator_binding_snapshot={
                    **policy,
                    "memory_digest": content_digest(memory.content),
                },
                created_at=now,
                updated_at=now,
            )
        )

    async def extracted_result(self, lease: JobLease) -> HyperExperienceJobResult | None:
        t = transitions.c
        async with self.db.engine.connect() as conn:
            saved = await conn.scalar(
                select(t.coordinator_binding_snapshot).where(
                    t.id == lease.payload["transition_id"],
                    t.action == ACTION,
                    t.job_id == lease.job.id,
                    t.status == "extracted",
                )
            )
        return HyperExperienceJobResult.model_validate(saved) if saved else None

    async def suggest(
        self,
        lease: JobLease,
        frozen: ExperienceSource,
        lessons: list[InferredLesson],
        used: dict[str, str],
        model_ref: str | None,
        result: HyperExperienceJobResult,
    ) -> None:
        """Record proposals and their source together, then settle the native Store writes."""
        spans: dict[str, tuple[InferredLesson, int]] = {}
        for lesson in lessons:
            start = frozen.summary.find(lesson.quote)
            if start < 0 or frozen.summary.find(lesson.quote, start + 1) != -1:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "A lesson needs an exact, unique report passage.",
                    422,
                )
            spans.setdefault(fingerprint(lesson.content), (lesson, start))
        async with self.lock:
            await self._recover()
            async with self.db.transaction() as tx:
                conn = tx.connection
                await require_extraction(conn, lease, frozen, used, model_ref)
                source = frozen
                owner = await conn.scalar(select(user_identity()))
                if not owner:
                    raise unavailable()
                blocked = (
                    set(
                        await conn.scalars(
                            select(memory_suppressions.c.source_digest).where(
                                memory_suppressions.c.scope == "coordination",
                                memory_suppressions.c.scope_id == owner,
                                memory_suppressions.c.source_digest.in_(
                                    [content_digest({"forgotten_lesson": key}) for key in spans]
                                ),
                            )
                        )
                    )
                    if spans
                    else set()
                )
                now = utc_now()
                epoch = await database_epoch(conn)
                count = 0
                for key, (lesson, start) in spans.items():
                    if content_digest({"forgotten_lesson": key}) in blocked:
                        continue
                    basis = CoordinationMemoryBasis(
                        objective_id=source.objective_id,
                        input_id=source.input_id,
                        input_revision=source.input_revision,
                        input_digest=source.input_digest,
                        report=source.report,
                        strength="inferred_experience",
                        start_offset=start,
                        end_offset=start + len(lesson.quote),
                        policy_revision=source.origin_model.config_revision,
                    )
                    memory = CoordinationMemory(
                        id=new_id("memory"),
                        scope_id=owner,
                        content=lesson.content,
                        category="decision",
                        basis=basis,
                        confidence=0.5,
                        created_at=now,
                        updated_at=now,
                        source_ids=[source.report.id, source.input_id],
                        source_digest=content_digest(
                            [source.report.id, source.report.version, source.report.digest, key]
                        ),
                        never_forget=False,
                        status="active",
                    )
                    await self._origin(tx, memory, epoch, source_policy(source), proposed=True)
                    await self.journal.prepare(
                        tx,
                        memory,
                        {"automatic": True},
                        receipt(memory),
                        method="POST",
                        path="/internal/coordination-experiences",
                    )
                    count += 1
                result.proposed = count
                await conn.execute(
                    update(transitions)
                    .where(transitions.c.id == lease.payload["transition_id"])
                    .values(
                        status="extracted",
                        coordinator_binding_snapshot=result.model_dump(mode="json"),
                        updated_at=now.isoformat(),
                    )
                )
            await self._recover()

    async def _get(self, identity: str) -> CoordinationMemory:
        memory = await self.facts.get(identity, coordination=True)
        assert isinstance(memory, CoordinationMemory)
        return memory

    async def _with_source_status(
        self, memories: list[CoordinationMemory]
    ) -> list[CoordinationMemory]:
        if not memories:
            return []
        async with self.db.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            origins = {
                row.id: row
                for row in await conn.execute(
                    memory_origins(include_superseded=True).where(
                        memory_catalog.c.id.in_([entry.id for entry in memories])
                    )
                )
            }
            workspace_names: dict[str, str] = {}
            for identity in await unavailable_experiences(
                conn, origins.values(), (), workspace_names=workspace_names
            ):
                del origins[identity]
        for entry in memories:
            source = origins.get(entry.id)
            entry.source_available = bool(
                source
                and source.version == entry.version
                and source.input_id == entry.basis.input_id
                and source.objective_id == entry.basis.objective_id
                and source.content_digest == entry.basis.input_digest
            )
            if entry.source_available and entry.basis.report and entry.id in workspace_names:
                entry.basis.report.workspace_name = workspace_names[entry.id]
        return memories

    async def get(self, identity: str) -> CoordinationMemory:
        async with self.lock:
            (memory,) = await self._with_source_status([await self._get(identity)])
            return memory

    async def page(self, limit: int, cursor: str | None) -> CoordinationMemoryPage:
        async with self.lock:
            async with self.db.engine.connect() as conn:
                await conn.exec_driver_sql("BEGIN")
                owner = await conn.scalar(select(user_identity()))
                key = await DirectoryCursor.for_query(conn, "coordination_memories", str(owner))
                m, t = memory_catalog.c, transitions.c
                query = (
                    select(m.id, t.created_at)
                    .select_from(
                        memory_catalog.join(
                            transitions,
                            (t.scope_kind == "coordination_memory")
                            & (t.scope_id == m.id)
                            & (t.action == "remember_preference"),
                        )
                    )
                    .where(
                        m.scope == "coordination",
                        m.scope_id == owner,
                        ~m.deleted,
                        t.status != "forgotten",
                    )
                )
                if cursor:
                    stamp, identity = json.loads(key.after(cursor))
                    query = query.where(
                        (t.created_at < stamp) | ((t.created_at == stamp) & (m.id < identity))
                    )
                rows = (
                    await conn.execute(
                        query.order_by(t.created_at.desc(), m.id.desc()).limit(limit + 1)
                    )
                ).all()
            ids = [row.id for row in rows[:limit]]
            facts = await self.facts.coordination_batch(ids)
            values = [facts[identity] for identity in ids if identity in facts]
            after = (
                key.encode(canonical_json([rows[limit - 1].created_at, rows[limit - 1].id]))
                if len(rows) > limit
                else None
            )
            return CoordinationMemoryPage(
                database_epoch=key.database_epoch,
                items=await self._with_source_status(values),
                next_cursor=after,
            )

    async def change(
        self,
        identity: str,
        version: int,
        epoch: str,
        key: str,
        content: str | None,
        *,
        confirm: bool = False,
    ) -> MutationResult:
        path = f"/api/v1/hyperagent/memories/{identity}/" + (
            "confirm" if confirm else "forget" if content is None else "revise"
        )
        async with self.lock:
            await self._recover()
            current: CoordinationMemory
            lookup: ModelLookup | None = None

            async def load() -> None:
                nonlocal current, lookup
                current = await self._get(identity)
                if (content is not None or confirm) and self.load_models is not None:
                    lookup = await self.load_models()

            async def change(tx: Transaction) -> MutationResult:
                t = transitions.c
                origin = (
                    await tx.connection.execute(
                        select(t.status, t.coordinator_binding_snapshot).where(
                            t.scope_kind == "coordination_memory",
                            t.scope_id == identity,
                            t.action == "remember_preference",
                        )
                    )
                ).one_or_none()
                if origin is None or origin.status == "forgotten":
                    raise ServiceError(
                        ErrorCode.RESOURCE_NOT_FOUND, "Coordination memory not found.", 404
                    )
                stored_version = await tx.connection.scalar(
                    select(memory_catalog.c.version).where(
                        memory_catalog.c.id == identity,
                        memory_catalog.c.scope == "coordination",
                        ~memory_catalog.c.deleted,
                    )
                )
                if (
                    stored_version != version
                    or current.version != version
                    or (content is not None and origin.status != "active")
                    or (
                        confirm
                        and (
                            origin.status != "proposed"
                            or current.basis.strength != "inferred_experience"
                        )
                    )
                ):
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT, "The coordination memory changed.", 412
                    )
                policy = dict(origin.coordinator_binding_snapshot or {})
                if content is not None or confirm:
                    source = (
                        await tx.connection.execute(
                            memory_origins(include_superseded=confirm).where(
                                memory_catalog.c.id == identity
                            )
                        )
                    ).one_or_none()
                    if (
                        not source
                        or source.content_digest != current.basis.input_digest
                        or await unavailable_experiences(tx.connection, [source], ())
                    ):
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "Review the original source before saving.",
                            409,
                            details={"reason": "coordination_memory_source_unavailable"},
                        )
                    binding = None
                    if lookup is not None:
                        config, revision = await selection(tx.connection)
                        try:
                            binding = frozen_model(config, revision, lookup)
                        except ServiceError:
                            # A local correction remains available when its model is offline.
                            pass
                    previous = policy.get("routes", {})
                    policy["routes"] = {
                        k: v
                        for k, v in (binding.coordination_routes if binding else {}).items()
                        if previous.get(k) == v
                    }
                    index = binding.index_route if binding else None
                    if (
                        not policy["routes"]
                        or index is None
                        or index.model_dump(mode="json") != policy.get("index_route")
                    ):
                        policy.pop("index_route", None)
                now = utc_now()
                if confirm:
                    confirmed = current.model_copy(
                        update={
                            "version": version + 1,
                            "updated_at": now,
                            "basis": current.basis.model_copy(
                                update={"strength": "confirmed_experience"}
                            ),
                        }
                    )
                    await tx.connection.execute(
                        update(transitions)
                        .where(t.scope_kind == "coordination_memory", t.scope_id == identity)
                        .values(
                            status="active",
                            coordinator_binding_snapshot=policy,
                            version=t.version + 1,
                            updated_at=now.isoformat(),
                        )
                    )
                    result = receipt(confirmed)
                    await self.journal.prepare(
                        tx, confirmed, {}, result, method="POST", path=path, base_version=version
                    )
                    return result
                old = current.model_copy(
                    update={"version": version + 1, "updated_at": now, "status": "superseded"}
                )
                await tx.connection.execute(
                    update(transitions)
                    .where(t.scope_kind == "coordination_memory", t.scope_id == identity)
                    .values(
                        status="forgotten" if content is None else "superseded",
                        updated_at=now.isoformat(),
                        version=t.version + 1,
                    )
                )
                if content is None:
                    result = receipt(old)
                    await self.journal.prepare(
                        tx,
                        old,
                        {},
                        result,
                        method="POST",
                        path=path,
                        base_version=version,
                        deleting=True,
                    )
                else:
                    revised = current.model_copy(
                        update={
                            "id": new_id("memory"),
                            "version": 1,
                            "created_at": now,
                            "updated_at": now,
                            "source_digest": content_digest(
                                {
                                    "previous": identity,
                                    "revision": version,
                                    "content": content,
                                    "intent": key,
                                }
                            ),
                            "content": content,
                            "supersedes": identity,
                            "basis": current.basis.model_copy(
                                update={"strength": "user_correction"}
                            ),
                        }
                    )
                    await self._origin(tx, revised, epoch, policy)
                    result = receipt(revised)
                    await self.journal.prepare(
                        tx, revised, {}, result, method="POST", path=path, superseded=old
                    )
                return result

            result = await self.db.mutate(
                "POST",
                path,
                key,
                {"database_epoch": epoch, "digest": content_digest(content)},
                change,
                prepare=load,
                semantic_headers={"If-Match": f'"{version}"'},
                expected_database_epoch=epoch,
            )
            await self._recover()
            return result

    async def recall(
        self, query: str, routes: Sequence[CoordinationRoute], limit: int
    ) -> list[CoordinationMemory]:
        tokens = search_tokens(query)
        terms = [
            term
            for term in tokens
            if term not in _FUNCTION_WORDS
            and (len(term) > 1 or term.isdecimal() or term in {"c", "r"} or len(tokens) == 1)
        ][-128:]
        if not terms or not routes or limit < 1:
            return []
        expression = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
        async with self.lock:
            candidates = routed_origins(routes).subquery()
            ranked = (
                text(
                    "SELECT memory_id, bm25(zeek_memory_search) AS rank "
                    "FROM zeek_memory_search WHERE zeek_memory_search MATCH :terms"
                )
                .columns(memory_id=String(), rank=Float())
                .subquery()
            )
            statement = (
                select(candidates, ranked.c.rank)
                .join_from(candidates, ranked, ranked.c.memory_id == candidates.c.id)
                .order_by(ranked.c.rank, candidates.c.id)
            )
            result: list[CoordinationMemory] = []
            position = None
            while len(result) < limit:
                page = statement
                if position is not None:
                    rank, last = position
                    page = page.where(
                        (ranked.c.rank > rank)
                        | ((ranked.c.rank == rank) & (candidates.c.id > last))
                    )
                try:
                    async with self.db.engine.connect() as conn:
                        permitted = (
                            await conn.execute(page.limit(limit), {"terms": expression})
                        ).all()
                except OperationalError as error:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_UNAVAILABLE,
                        "The coordination memory index is unavailable.",
                        503,
                        retryable=True,
                    ) from error
                if not permitted:
                    break
                page_facts = await self.facts.coordination_batch([row.id for row in permitted])
                experience_rows = [row for row in permitted if row.policy.get("report")]
                if experience_rows:
                    async with self.db.engine.connect() as conn:
                        for identity in await unavailable_experiences(
                            conn, experience_rows, routes
                        ):
                            page_facts.pop(identity, None)
                for row in permitted:
                    fact = page_facts.get(row.id)
                    if not fact:
                        continue
                    if (
                        fact.version == row.version
                        and fact.status == "active"
                        and fact.basis.input_id == row.input_id
                        and fact.basis.policy_revision is not None
                        and fact.basis.policy_revision == row.policy.get("config_revision")
                        and fact.basis.input_digest == row.content_digest
                        and fact.basis.objective_id == row.objective_id
                    ):
                        result.append(fact)
                        if len(result) == limit:
                            break
                if len(permitted) < limit:
                    break
                position = (permitted[-1].rank, permitted[-1].id)
            return result
