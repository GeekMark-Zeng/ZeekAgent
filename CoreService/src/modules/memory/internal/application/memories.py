"""Read authoritative Store facts and coordinate explicitly requested memory mutations."""

import asyncio
from collections.abc import Awaitable, Callable

from langgraph.store.base import BaseStore
from pydantic import JsonValue
from sqlalchemy import false, insert, or_, select, text

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.memories import (
    Memory,
    MemoryCreate,
    MemoryPage,
    MemoryPatch,
    MemoryScope,
    MemorySearch,
    MemorySearchItem,
    MemorySearchResult,
)
from zeekagent.domain.memory_extraction import ExtractedFact
from zeekagent.domain.providers import Provider
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.modules.memory.internal.application.semantic_memory import (
    SemanticMemoryIndex,
    index_signature,
)
from zeekagent.modules.storage.api.conversation_tables import sessions, workspaces
from zeekagent.modules.storage.api.memory_journal import MemoryJournal, fingerprint, namespace
from zeekagent.modules.storage.api.memory_tables import (
    memory_catalog,
    memory_mutations,
    memory_suppressions,
)
from zeekagent.modules.storage.api.pagination import Paginator
from zeekagent.modules.storage.api.search import match_expression, search_tokens
from zeekagent.modules.storage.api.tables import service_meta
from zeekagent.modules.storage.api.transactions import Database, MutationResult, Transaction


class MemoryService:
    def __init__(self, database: Database, store: BaseStore) -> None:
        self.database = database
        self.store = store
        self.journal = MemoryJournal(database, store)
        self.paginator = Paginator(database)
        self.lock = asyncio.Lock()
        self.semantic: SemanticMemoryIndex | None = None

    async def initialize(self) -> None:
        async with self.lock:
            async with self.database.transaction() as transaction:
                value = await transaction.connection.scalar(
                    select(service_meta.c.value_json).where(service_meta.c.key == "user_id")
                )
                if value is None:
                    await transaction.connection.execute(
                        insert(service_meta).values(key="user_id", value_json=new_id("user"))
                    )
            await self._recover()

    async def _recover(self) -> None:
        try:
            await self.journal.recover()
        except ServiceError:
            raise
        except Exception as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Memory writes require Store reconciliation.", 503
            ) from error

    async def _scope(
        self,
        transaction: Transaction,
        scope: MemoryScope | None,
        workspace_id: str | None,
        session_id: str | None = None,
    ) -> tuple[MemoryScope, str]:
        if session_id is not None:
            session = (
                (
                    await transaction.connection.execute(
                        select(sessions).where(sessions.c.id == session_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if session is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
            if workspace_id is not None and workspace_id != session["workspace_id"]:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "The session belongs to a different workspace.", 422
                )
            workspace_id = session["workspace_id"]
        if (
            workspace_id is not None
            and await transaction.connection.scalar(
                select(workspaces.c.id).where(workspaces.c.id == workspace_id)
            )
            is None
        ):
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)
        scope = scope or ("workspace" if workspace_id is not None else "user")
        if scope == "workspace":
            if workspace_id is None:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Workspace scope requires a workspace.", 422
                )
            return scope, workspace_id
        identifier = await transaction.connection.scalar(
            select(service_meta.c.value_json).where(service_meta.c.key == "user_id")
        )
        if not isinstance(identifier, str):
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The local user identity is not ready.", 503
            )
        return scope, identifier

    async def _visible(self, identifier: str) -> Memory:
        async with self.database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(memory_catalog).where(
                            memory_catalog.c.id == identifier, memory_catalog.c.deleted.is_(False)
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            pending = await connection.scalar(
                select(memory_mutations.c.mutation_kind).where(
                    or_(
                        memory_mutations.c.memory_id == identifier,
                        memory_mutations.c.payload_json["superseded"]["id"].as_string()
                        == identifier,
                    ),
                    memory_mutations.c.status == "prepared",
                )
            )
        if row is None or pending == "delete":
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Memory not found.", 404)
        if pending is not None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The memory has an unfinished Store mutation.",
                503,
                details={"pending_memory_mutation": True},
            )
        try:
            item = await self.store.aget(namespace(row["scope"], row["scope_id"]), identifier)
        except Exception as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The authoritative Store is unavailable.", 503
            ) from error
        if item is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The authoritative Store item is unavailable.",
                503,
            )
        value = dict(item.value)
        value["never_forget"] = value.pop("retain_forever", False)
        memory = Memory.model_validate(value)
        if (memory.id, memory.scope, memory.scope_id, memory.version) != (
            identifier,
            row["scope"],
            row["scope_id"],
            row["version"],
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Memory identity requires Store reconciliation.", 409
            )
        async with self.database.engine.connect() as connection:
            suppression = await connection.scalar(
                select(memory_suppressions.c.id).where(
                    memory_suppressions.c.scope == memory.scope,
                    memory_suppressions.c.scope_id == memory.scope_id,
                    or_(
                        memory_suppressions.c.content_fingerprint == fingerprint(memory.content),
                        memory_suppressions.c.source_digest == memory.source_digest
                        if memory.source_digest is not None
                        else false(),
                    ),
                )
            )
        if suppression is not None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "Memory is suppressed by an explicit deletion.", 404
            )
        return memory

    async def get(self, identifier: str) -> Memory:
        async with self.lock:
            return await self._visible(identifier)

    async def create(self, request: MemoryCreate, key: str) -> MutationResult:
        return await self._create_explicit(request, key)

    async def remember(
        self,
        request: MemoryCreate,
        key: str,
        *,
        source_ids: list[str],
        source_digest: str,
        authorize: Callable[[], Awaitable[None]],
    ) -> MutationResult:
        """Journal a tool write under its stable identity, separate from HTTP request keys."""
        return await self._create_explicit(
            request,
            key,
            path="/internal/tool-memories",
            source_ids=source_ids,
            source_digest=source_digest,
            authorize=authorize,
        )

    async def _create_explicit(
        self,
        request: MemoryCreate,
        key: str,
        *,
        path: str = "/api/v1/memories",
        source_ids: list[str] | None = None,
        source_digest: str | None = None,
        authorize: Callable[[], Awaitable[None]] | None = None,
    ) -> MutationResult:
        semantics = request.model_dump(mode="json")
        if source_ids is not None:
            semantics.update(source_ids=source_ids, source_digest=source_digest)
        async with self.lock:
            await self._recover()
            if authorize is not None:
                await authorize()
            replay = await self.database.replay("POST", path, key, semantics)
            if replay is not None:
                return replay
            async with self.database.transaction() as transaction:
                scope, scope_id = await self._scope(
                    transaction, request.scope, request.workspace_id, request.session_id
                )
                now = utc_now()
                identifier = new_id("memory")
                memory = Memory(
                    id=identifier,
                    created_at=now,
                    updated_at=now,
                    scope=scope,
                    scope_id=scope_id,
                    content=request.content,
                    category=request.category,
                    confidence=1,
                    source_ids=source_ids
                    if source_ids is not None
                    else ([request.session_id] if request.session_id else []),
                    source_digest=source_digest
                    or content_digest({"manual_write": new_id("source")}),
                    never_forget=request.never_forget,
                    status="active",
                )
                result = MutationResult(
                    status_code=201,
                    body=memory.model_dump(mode="json"),
                    headers={
                        "Location": f"/api/v1/memories/{identifier}",
                        "ETag": '"1"',
                    },
                )
                mutation = await self.journal.prepare(
                    transaction,
                    memory,
                    semantics,
                    result,
                    method="POST",
                    path=path,
                    key=key,
                )
            return await self._apply(mutation)

    async def create_extracted(
        self,
        fact: ExtractedFact,
        *,
        workspace_id: str | None,
        source_digest: str,
        source_ids: list[str],
        job_id: str,
        replacement: Memory | None = None,
    ) -> str | None:
        key = content_digest(
            {
                "job": job_id,
                "fact": fact.model_dump(mode="json"),
                "sources": [source for source in source_ids],
            }
        )
        request: dict[str, JsonValue] = {
            "automatic": True,
            "fact": fact.model_dump(mode="json"),
            "source_digest": source_digest,
            "source_ids": [source for source in source_ids],
            "job_id": job_id,
            **({"replacement": replacement.model_dump(mode="json")} if replacement else {}),
        }
        async with self.lock:
            await self._recover()
            replay = await self.database.replay(
                "POST", "/internal/extracted-memories", key, request
            )
            if replay is not None:
                identifier = replay.body.get("id")
                return str(identifier) if identifier is not None else None
            async with self.database.transaction() as transaction:
                scope, scope_id = await self._scope(transaction, fact.scope, workspace_id)
                blocked = await transaction.connection.scalar(
                    select(memory_suppressions.c.id).where(
                        memory_suppressions.c.scope == scope,
                        memory_suppressions.c.scope_id == scope_id,
                        or_(
                            memory_suppressions.c.content_fingerprint == fingerprint(fact.content),
                            memory_suppressions.c.source_digest == source_digest,
                            memory_suppressions.c.source_digest.in_(
                                [
                                    content_digest({"deleted_source": source})
                                    for source in source_ids
                                ]
                            ),
                        ),
                    )
                )
                identifiers = list(
                    await transaction.connection.scalars(
                        select(memory_catalog.c.id).where(
                            memory_catalog.c.scope == scope,
                            memory_catalog.c.scope_id == scope_id,
                            memory_catalog.c.deleted.is_(False),
                        )
                    )
                )
            if blocked is not None:
                return None
            replaced = None
            if fact.supersedes is not None:
                if replacement is None or replacement.id != fact.supersedes:
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST,
                        "A replacement requires its frozen candidate.",
                        422,
                    )
                try:
                    current = await self._visible(replacement.id)
                except ServiceError as error:
                    if error.code != ErrorCode.RESOURCE_NOT_FOUND:
                        raise
                    current = None
                if (
                    current != replacement
                    or replacement.status != "active"
                    or (replacement.scope, replacement.scope_id) != (scope, scope_id)
                ):
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT,
                        "The replacement candidate is no longer current.",
                        409,
                    )
                replaced = replacement.model_copy(
                    update={
                        "status": "superseded",
                        "version": replacement.version + 1,
                        "updated_at": utc_now(),
                    }
                )
            for identifier in identifiers:
                try:
                    existing = await self._visible(identifier)
                except ServiceError as error:
                    if error.code == ErrorCode.RESOURCE_NOT_FOUND:
                        continue
                    raise
                if existing.status == "active" and fingerprint(existing.content) == fingerprint(
                    fact.content
                ):
                    if replaced is not None and existing.id != replaced.id:
                        raise ServiceError(
                            ErrorCode.VERSION_CONFLICT,
                            "An equivalent replacement already exists; "
                            "retain both source histories.",
                            409,
                        )
                    return existing.id
            now = utc_now()
            memory = Memory(
                id=new_id("memory"),
                created_at=now,
                updated_at=now,
                scope=scope,
                scope_id=scope_id,
                content=fact.content,
                category=fact.category,
                confidence=fact.confidence,
                source_ids=list(dict.fromkeys(source_ids)),
                source_digest=source_digest,
                never_forget=False,
                status="active",
                supersedes=replaced.id if replaced else None,
            )
            result = MutationResult(status_code=201, body=memory.model_dump(mode="json"))
            async with self.database.transaction() as transaction:
                mutation = await self.journal.prepare(
                    transaction,
                    memory,
                    request,
                    result,
                    method="POST",
                    path="/internal/extracted-memories",
                    key=key,
                    superseded=replaced,
                )
            await self._apply(mutation)
            return memory.id

    async def _apply(self, identifier: str) -> MutationResult:
        try:
            return await self.journal.apply(identifier)
        except ServiceError:
            raise
        except Exception as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The memory mutation is saved and awaits Store reconciliation.",
                503,
            ) from error

    async def change(
        self, identifier: str, version: int, request: MemoryPatch | None
    ) -> MutationResult:
        async with self.lock:
            await self._recover()
            current = await self._visible(identifier)
            if current.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The memory version changed.", 412)
            memory = current.model_copy(
                update={
                    **(request.model_dump(exclude_unset=True) if request is not None else {}),
                    "version": version + 1,
                    "updated_at": utc_now(),
                    "source_digest": content_digest({"manual_write": new_id("source")})
                    if request is not None
                    else current.source_digest,
                }
            )
            result = MutationResult(
                status_code=200 if request is not None else 204,
                body=memory.model_dump(mode="json") if request is not None else {},
                headers={"ETag": f'"{memory.version}"'} if request is not None else {},
            )
            async with self.database.transaction() as transaction:
                mutation = await self.journal.prepare(
                    transaction,
                    memory,
                    request.model_dump(mode="json", exclude_unset=True)
                    if request is not None
                    else {},
                    result,
                    method="PATCH" if request is not None else "DELETE",
                    path=f"/api/v1/memories/{identifier}",
                    base_version=version,
                    deleting=request is None,
                )
            return await self._apply(mutation)

    async def search(self, request: MemorySearch) -> MemorySearchResult:
        if request.mode != "keyword" and self.semantic is not None:
            provider = await self.semantic.selected()
            if provider is not None:
                return await self._semantic_search(
                    request.query, request.workspace_id, request.scope, request.limit, provider
                )
        if request.mode == "semantic":
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "No semantic memory index is configured.", 503
            )
        try:
            expression = match_expression(request.query)
        except ValueError as error:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The memory query contains no searchable terms.", 422
            ) from error
        async with self.lock:
            async with self.database.transaction() as transaction:
                scope, scope_id = await self._scope(
                    transaction, request.scope, request.workspace_id
                )
                candidates = (
                    await transaction.connection.execute(
                        text(
                            "SELECT search.memory_id, bm25(zeek_memory_search) AS rank "
                            "FROM zeek_memory_search AS search JOIN zeek_memory_catalog AS catalog "
                            "ON search.memory_id = catalog.id "
                            "WHERE zeek_memory_search MATCH :query AND catalog.scope = :scope "
                            "AND catalog.scope_id = :scope_id AND catalog.deleted = 0 "
                            "ORDER BY rank, search.memory_id"
                        ),
                        {"query": expression, "scope": scope, "scope_id": scope_id},
                    )
                ).all()
            items = []
            for identifier, score in candidates:
                try:
                    memory = await self._visible(identifier)
                except ServiceError as error:
                    if error.code == ErrorCode.RESOURCE_NOT_FOUND or error.details.get(
                        "pending_memory_mutation"
                    ):
                        continue
                    raise
                if memory.status == "active":
                    items.append(MemorySearchItem(memory=memory, score=-score))
                if len(items) == request.limit:
                    break
            return MemorySearchResult(mode="keyword", items=items)

    async def relevant(
        self, query: str, workspace_id: str | None, limit: int, *, keyword_only: bool = False
    ) -> list[Memory]:
        """Recall across authorized scopes and reread Store facts before returning any content."""
        if limit < 1:
            raise ValueError("The memory retrieval limit must be positive.")
        tokens = search_tokens(query)
        if not tokens:
            return []
        if self.semantic is not None and not keyword_only:
            provider = await self.semantic.selected()
            if provider is not None:
                semantic_result = await self._semantic_search(
                    query, workspace_id, None, limit, provider
                )
                return [item.memory for item in semantic_result.items]
        # Bound FTS expression size without turning model or user text into FTS syntax.
        expression = " OR ".join('"' + token.replace('"', '""') + '"' for token in tokens[-128:])
        async with self.lock:
            async with self.database.transaction() as transaction:
                _, user_id = await self._scope(transaction, "user", workspace_id)
                candidates = (
                    await transaction.connection.execute(
                        text(
                            "SELECT search.memory_id, bm25(zeek_memory_search) AS rank "
                            "FROM zeek_memory_search AS search JOIN zeek_memory_catalog AS catalog "
                            "ON search.memory_id = catalog.id "
                            "WHERE zeek_memory_search MATCH :query AND catalog.deleted = 0 "
                            "AND ((catalog.scope = 'user' AND catalog.scope_id = :user_id) "
                            "OR (catalog.scope = 'workspace' "
                            "AND catalog.scope_id = :workspace_id)) "
                            "ORDER BY rank, search.memory_id"
                        ),
                        {"query": expression, "user_id": user_id, "workspace_id": workspace_id},
                    )
                ).all()
            result = []
            seen = set()
            for identifier, _ in candidates:
                try:
                    memory = await self._visible(identifier)
                except ServiceError as error:
                    if error.code == ErrorCode.RESOURCE_NOT_FOUND or error.details.get(
                        "pending_memory_mutation"
                    ):
                        continue
                    raise
                if memory.status != "active" or memory.content in seen:
                    continue
                result.append(memory)
                seen.add(memory.content)
                if len(result) == limit:
                    break
            return result

    async def _semantic_search(
        self,
        query: str,
        workspace_id: str | None,
        scope: MemoryScope | None,
        limit: int,
        provider: Provider,
    ) -> MemorySearchResult:
        assert self.semantic is not None
        async with self.database.transaction() as transaction:
            selected_scope, scope_id = await self._scope(transaction, scope or "user", workspace_id)
            selectors = [
                (memory_catalog.c.scope == selected_scope) & (memory_catalog.c.scope_id == scope_id)
            ]
            if scope is None and workspace_id is not None:
                selectors.append(
                    (memory_catalog.c.scope == "workspace")
                    & (memory_catalog.c.scope_id == workspace_id)
                )
            identifiers = list(
                await transaction.connection.scalars(
                    select(memory_catalog.c.id).where(or_(*selectors)).order_by(memory_catalog.c.id)
                )
            )
        snapshots = []
        for identifier in identifiers:
            try:
                memory = await self._visible(identifier)
            except ServiceError as error:
                if error.code == ErrorCode.RESOURCE_NOT_FOUND or error.details.get(
                    "pending_memory_mutation"
                ):
                    continue
                raise
            if memory.status == "active":
                snapshots.append(memory)
        matches, usage = await self.semantic.search(
            query, snapshots, provider, max(1, len(identifiers))
        )
        permitted = {item.id for item in snapshots}
        items, seen = [], set()
        for match in matches:
            if match.memory_id not in permitted:
                continue
            try:
                memory = await self._visible(match.memory_id)
            except ServiceError as error:
                if error.code == ErrorCode.RESOURCE_NOT_FOUND or error.details.get(
                    "pending_memory_mutation"
                ):
                    continue
                raise
            if (
                memory.status != "active"
                or memory.version != match.version
                or content_digest(memory.content) != match.digest
                or memory.content in seen
            ):
                continue
            items.append(MemorySearchItem(memory=memory, score=match.score))
            seen.add(memory.content)
            if len(items) == limit:
                break
        return MemorySearchResult(mode="semantic", items=items, usage=usage)

    async def list_scope(
        self,
        scope: MemoryScope,
        workspace_id: str | None,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> MemoryPage:
        async with self.lock:
            async with self.database.transaction() as transaction:
                resolved_scope, scope_id = await self._scope(transaction, scope, workspace_id)
            async with self.database.engine.connect() as connection:
                identifiers = (
                    (
                        await connection.execute(
                            select(memory_catalog.c.id)
                            .where(
                                memory_catalog.c.scope == resolved_scope,
                                memory_catalog.c.scope_id == scope_id,
                                memory_catalog.c.deleted.is_(False),
                            )
                            .order_by(memory_catalog.c.id)
                        )
                    )
                    .scalars()
                    .all()
                )
            values: list[dict[str, JsonValue]] = []
            visible: set[str] = set()
            for identifier in identifiers:
                try:
                    memory = await self._visible(identifier)
                except ServiceError as error:
                    if error.code == ErrorCode.RESOURCE_NOT_FOUND or error.details.get(
                        "pending_memory_mutation"
                    ):
                        continue
                    raise
                visible.add(identifier)
                values.append(memory.model_dump(mode="json"))

            async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
                return values

            page = await self.paginator.page(
                {"resource": "memories", "scope": scope, "scope_id": scope_id},
                read,
                limit=limit,
                cursor=cursor,
                snapshot_cursor=snapshot_cursor,
            )
            # Explicit deletion applies even to a previously frozen management page.
            page.items = [item for item in page.items if item.get("id") in visible]
            return MemoryPage.model_validate(page.model_dump())

    async def rebuild_keywords(
        self, scope: MemoryScope | None = None, workspace_id: str | None = None
    ) -> int:
        async with self.lock:
            await self._recover()
            async with self.database.transaction() as transaction:
                resolved = await self._scope(transaction, scope, workspace_id) if scope else None
                statement = select(memory_catalog.c.id).where(memory_catalog.c.deleted.is_(False))
                if resolved:
                    statement = statement.where(
                        memory_catalog.c.scope == resolved[0],
                        memory_catalog.c.scope_id == resolved[1],
                    )
                identifiers = (await transaction.connection.execute(statement)).scalars().all()
            values = []
            for identifier in identifiers:
                try:
                    memory = await self._visible(identifier)
                except ServiceError as error:
                    if error.code == ErrorCode.RESOURCE_NOT_FOUND:
                        continue
                    raise
                values.append({"id": identifier, "tokens": " ".join(search_tokens(memory.content))})
            async with self.database.transaction() as transaction:
                if resolved is None:
                    await transaction.connection.execute(text("DELETE FROM zeek_memory_search"))
                else:
                    await transaction.connection.execute(
                        text(
                            "DELETE FROM zeek_memory_search WHERE memory_id IN "
                            "(SELECT id FROM zeek_memory_catalog "
                            "WHERE scope = :scope AND scope_id = :scope_id)"
                        ),
                        {"scope": resolved[0], "scope_id": resolved[1]},
                    )
                if values:
                    await transaction.connection.execute(
                        text(
                            "INSERT INTO zeek_memory_search(memory_id,tokens) VALUES (:id,:tokens)"
                        ),
                        values,
                    )
            return len(values)

    async def index_versions(
        self, scope: MemoryScope, workspace_id: str | None
    ) -> list[tuple[str, int]]:
        async with self.lock:
            await self._recover()
            async with self.database.transaction() as transaction:
                resolved = await self._scope(transaction, scope, workspace_id)
                rows = await transaction.connection.execute(
                    select(memory_catalog.c.id, memory_catalog.c.version)
                    .where(
                        memory_catalog.c.scope == resolved[0],
                        memory_catalog.c.scope_id == resolved[1],
                        memory_catalog.c.deleted.is_(False),
                    )
                    .order_by(memory_catalog.c.id)
                )
                return [(row.id, row.version) for row in rows]

    async def prune_semantic_projections(self) -> int:
        from zeekagent.modules.storage.api.semantic_cleanup import prune_projections

        if self.semantic is None:
            return 0
        provider = await self.semantic.selected()
        signature = index_signature(provider) if provider is not None else None
        async with self.lock, self.semantic.lock:
            await self._recover()
            await self.semantic.writes.recover(self.store)
            return await prune_projections(self.store, signature, self._visible)
