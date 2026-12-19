"""Persist messages without assigning work, and bind a confirmed delegation atomically."""

from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy import insert, or_, select, tuple_, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.application.jobs import JobLease, JobLeaseLost, JobService
from zeekagent.adapters.storage.internal.persistence.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.chat_quotes import scoped_quote
from zeekagent.adapters.storage.internal.persistence.hyperagent.conversation_activity import (
    promote_chat_replies,
    received_reply,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.conversation_receipts import (
    conversation_receipts,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.conversation_visibility import (
    goals_in_chat,
    require_visible_chat,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.inquiries import inquiry_receipts
from zeekagent.adapters.storage.internal.persistence.hyperagent.planning import frozen_model
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import (
    require_activation,
    selection,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    conversation_goals,
    conversation_turns,
    conversations,
    inputs,
    objectives,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_batch_orders import explicit_batch_order
from zeekagent.domain.hyper_conversation import (
    HyperConversationInput,
    HyperConversationInputPage,
    HyperConversationReceipt,
    HyperConversationTurn,
    HyperConversationTurnPage,
)
from zeekagent.domain.hyper_drafts import CurrentPlan
from zeekagent.domain.hyper_inquiries import READ_ONLY_STATES, HyperInquiryReceipt
from zeekagent.domain.hyper_objectives import HyperInputSubmit
from zeekagent.domain.hyper_planning import HyperPlanningOutput
from zeekagent.domain.hyper_source_text import objective_title
from zeekagent.domain.jobs import HyperConversationJobResult, JobResult
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.ports.api.coordinator_models import (
    FrozenCoordinationModel,
    FrozenModelRoute,
    LoadUserModels,
    ModelLookup,
)

turns = conversation_turns.c
Mutation = Callable[[Transaction], Awaitable[MutationResult]]


async def changed(tx: Transaction, chat: str) -> None:
    await tx.append_event(
        EventDraft(type="hyper.conversation.changed", payload={"conversation_id": chat})
    )


async def queue_turn(tx: Transaction, chat: str, turn: str, epoch: str) -> str:
    job = await JobService.enqueue_in_transaction(
        tx,
        "hyper_conversation",
        {
            "conversation_id": chat,
            "turn_id": turn,
            "database_epoch": epoch,
        },
        recovery_policy="restart",
    )
    return str(job.body["job_id"])


def accepted(chat: str, turn: str) -> MutationResult:
    return MutationResult(
        status_code=202,
        body=HyperConversationReceipt(conversation_id=chat, turn_id=turn).model_dump(mode="json"),
        headers={"Location": f"/api/v1/hyperagent/conversations/{chat}/turns"},
    )


async def current_turn(conn: AsyncConnection, lease: JobLease) -> RowMapping:
    row = (
        (
            await conn.execute(
                select(conversation_turns)
                .join(jobs, jobs.c.id == turns.job_id)
                .where(
                    turns.id == lease.payload["turn_id"],
                    jobs.c.id == lease.job.id,
                    jobs.c.status == "running",
                    jobs.c.worker_token == lease.token,
                )
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise JobLeaseLost()
    if await database_epoch(conn) != lease.payload["database_epoch"]:
        raise ServiceError(ErrorCode.VERSION_CONFLICT, "The conversation database changed.", 409)
    await require_visible_chat(conn, row.conversation_id)
    await require_activation(conn, row.activation_epoch)
    if row.status == "pending":
        await check_goal(conn, row, delegation=False)
    return row


async def check_goal(conn: AsyncConnection, row: RowMapping, *, delegation: bool) -> None:
    if not row.scope_goal:
        return
    state = (
        await conn.execute(
            select(objectives.c.version, objectives.c.context_epoch).where(
                objectives.c.id == row.scope_goal
            )
        )
    ).one()
    if (
        state.context_epoch != row.context_epoch
        or delegation
        and state.version != row.scope_version
    ):
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The objective changed during the conversation.",
            409,
            details={"reason": "coordination_source_changed"},
        )


@dataclass(frozen=True)
class DelegatedTurn:
    lease: JobLease
    route: FrozenModelRoute
    plan: CurrentPlan | None
    follow_current: bool = False

    def bind(self, accept: Mutation, lookup: Callable[[], ModelLookup | None]) -> Mutation:
        async def apply(tx: Transaction) -> MutationResult:
            row = await current_turn(tx.connection, self.lease)
            await check_goal(tx.connection, row, delegation=True)
            # Recheck the pinned endpoints before the existing admission code can issue a mandate.
            config, revision = await selection(tx.connection)
            frozen = FrozenCoordinationModel.model_validate(row.binding)
            models = lookup()
            if models is None or frozen_model(config, revision, models) != frozen:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The coordinator settings changed.", 409
                )
            result = await accept(tx)
            now = utc_now().isoformat()
            goal, source = str(result.body["objective_id"]), str(result.body["input_id"])
            await tx.connection.execute(
                update(conversation_turns)
                .where(turns.id == row.id)
                .values(
                    status="delegated",
                    objective_id=goal,
                    input_id=source,
                    responded_at=now,
                    model_ref=self.route.model_ref,
                    reply_routes={
                        provider: digest
                        for provider, digest in self.route.routes.items()
                        if not row.reply or (row.reply_routes or {}).get(provider) == digest
                    },
                    context_epoch=row.context_epoch if row.scope_goal == goal else 1,
                    proposal=(
                        {
                            "binding_digest": self.route.binding_digest,
                            "plan": self.plan.bind(
                                {int(str(result.body["input_revision"])): row.body["text"]}
                            ).model_dump(mode="json"),
                        }
                        if self.plan is not None
                        else None
                    ),
                )
            )
            if row.scope_goal is None:
                # Keep the discussion leading up to this new objective visible in its transcript.
                await tx.connection.execute(
                    update(conversation_turns)
                    .where(
                        turns.conversation_id == row.conversation_id,
                        turns.scope_goal.is_(None),
                        turns.objective_id.is_(None),
                        turns.position < row.position,
                        turns.status.in_(("reply", "clarify")),
                    )
                    .values(objective_id=goal, context_epoch=1)
                )
                # Follow-ups already queued in a goal-free chat belong with its first delegation.
                first = select(conversations.c.first_objective_id).where(
                    conversations.c.id == row.conversation_id
                )
                version = select(objectives.c.version).where(objectives.c.id == goal)
                await tx.connection.execute(
                    update(conversation_turns)
                    .where(
                        turns.conversation_id == row.conversation_id,
                        first.scalar_subquery() == goal,
                        turns.position > row.position,
                        turns.scope_goal.is_(None),
                        turns.objective_id.is_(None),
                        turns.activation_epoch == row.activation_epoch,
                        turns.body["database_epoch"].as_string()
                        == self.lease.payload["database_epoch"],
                        turns.status == "pending",
                    )
                    .values(
                        scope_goal=goal,
                        objective_id=goal,
                        scope_version=version.scalar_subquery(),
                        context_epoch=1,
                    )
                )
                await promote_chat_replies(tx.connection, row.conversation_id, goal)
            await changed(tx, row.conversation_id)
            return result

        return apply


class ConversationTurnJournal:
    def __init__(self, database: Database, load_models: LoadUserModels):
        self.database, self.load_models = database, load_models

    async def submit(
        self,
        body: HyperInputSubmit,
        key: str,
        *,
        chat: str | None,
        goal: str | None,
        new_conversation: bool = False,
    ) -> MutationResult:
        request = body.model_dump(mode="json", exclude_none=True)
        digest = content_digest([chat, goal, new_conversation, request])
        lookup: ModelLookup

        async def prepare() -> None:
            nonlocal lookup
            lookup = await self.load_models()

        async def save(tx: Transaction) -> MutationResult:
            conn = tx.connection
            previous = (
                await conn.execute(
                    select(turns.id, turns.conversation_id, turns.request_digest).where(
                        turns.request_key == key
                    )
                )
            ).one_or_none()
            if previous:
                if previous.request_digest != digest:
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT, "The conversation request changed.", 409
                    )
                return accepted(previous.conversation_id, previous.id)
            activation = await require_activation(conn)
            state, revision = await selection(conn)
            reason = None
            try:
                frozen = frozen_model(state, revision, lookup)
            except ServiceError as error:
                frozen = None
                reason = (
                    "model_not_configured"
                    if error.details.get("configuration_required") == "model_ref"
                    else str(error.details.get("reason") or error.code.value)
                )
            now = utc_now().isoformat()
            owner = chat
            version = context_epoch = None
            if goal:
                parent = (
                    await conn.execute(
                        select(
                            conversation_goals.c.conversation_id,
                            objectives.c.version,
                            objectives.c.context_epoch,
                        )
                        .join(objectives, objectives.c.id == conversation_goals.c.objective_id)
                        .where(objectives.c.id == goal)
                    )
                ).one_or_none()
                if parent is None:
                    raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Objective not found.", 404)
                owner, version, context_epoch = parent
            stored_request = request
            if body.reply_to is not None:
                quote = await scoped_quote(conn, owner, body.reply_to)
                stored_request = {**request, "reply_to": quote.model_dump(mode="json")}
            if owner:
                await require_visible_chat(conn, owner)
                await conn.execute(
                    update(conversations)
                    .where(conversations.c.id == owner)
                    .values(
                        updated_at=now,
                        **({"latest_objective_id": goal} if goal else {}),
                    )
                )
            else:
                owner = new_id("hchat")
                await conn.execute(
                    insert(conversations).values(
                        id=owner,
                        title=objective_title(body.text),
                        objective_count=0,
                        created_at=now,
                        updated_at=now,
                    )
                )
            turn = new_id("hturn")
            job_id = await queue_turn(tx, owner, turn, body.database_epoch) if frozen else None
            await conn.execute(
                insert(conversation_turns).values(
                    id=turn,
                    conversation_id=owner,
                    request_key=key,
                    request_digest=digest,
                    body=stored_request,
                    scope_goal=goal,
                    objective_id=goal,
                    scope_version=version,
                    context_epoch=context_epoch,
                    activation_epoch=activation,
                    binding=frozen.model_dump(mode="json") if frozen else None,
                    job_id=job_id,
                    status="pending" if frozen else "failed",
                    reason=reason,
                    responded_at=None if frozen else now,
                    created_at=now,
                )
            )
            if not frozen:
                await received_reply(conn, goal or owner, "reply-" + turn, now)
            await changed(tx, owner)
            return accepted(owner, turn)

        return await self.database.mutate(
            "POST",
            "/api/v1/hyperagent/objectives" + (f"/{goal}/inputs" if goal else ""),
            key,
            {"digest": digest},
            save,
            prepare=prepare,
            expected_database_epoch=body.database_epoch,
        )

    async def retry(self, chat: str, turn: str, epoch: str, key: str) -> MutationResult:
        lookup = await self.load_models()

        async def queue(tx: Transaction) -> MutationResult:
            conn = tx.connection
            await require_visible_chat(conn, chat)
            row = (
                (
                    await conn.execute(
                        select(conversation_turns, jobs.c.status.label("job_status"))
                        .outerjoin(jobs, jobs.c.id == turns.job_id)
                        .where(turns.id == turn, turns.conversation_id == chat)
                    )
                )
                .mappings()
                .first()
            )
            if not row:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "Conversation turn not found.", 404
                )
            current_order = False
            if (
                row.status == "reply"
                and row.objective_id is None
                and row.input_id is None
                and row.scope_goal is None
                and not row.body.get("continue_from")
                and explicit_batch_order(row.body["text"])
            ):
                latest = await conn.scalar(
                    select(turns.id)
                    .where(turns.conversation_id == chat)
                    .order_by(turns.position.desc())
                    .limit(1)
                )
                current_order = latest == turn
            if (
                not current_order
                and row.status != "failed"
                and not (
                    row.status == "pending"
                    and row.job_status in ("failed", "recovery_required", "cancelled", None)
                )
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "Only a failed turn can be retried.", 409
                )
            if row.body["database_epoch"] != epoch:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT,
                    "The conversation belongs to an earlier database.",
                    409,
                )
            activation = await require_activation(conn)
            config, revision = await selection(conn)
            route = frozen_model(config, revision, lookup)
            original = FrozenCoordinationModel.model_validate(row.binding) if row.binding else None
            if (
                original
                and not route.coordination_routes.items() <= original.coordination_routes.items()
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The original message excludes the selected route.",
                    403,
                    details={"reason": "conversation_retry_route_changed"},
                )
            version, context_epoch = None, None
            if row.scope_goal:
                version, context_epoch = (
                    await conn.execute(
                        select(objectives.c.version, objectives.c.context_epoch).where(
                            objectives.c.id == row.scope_goal
                        )
                    )
                ).one()
            job_id = await queue_turn(tx, chat, turn, epoch)
            await conn.execute(
                update(conversation_turns)
                .where(turns.id == turn)
                .values(
                    job_id=job_id,
                    activation_epoch=activation,
                    binding=route.model_dump(mode="json"),
                    scope_version=version,
                    context_epoch=context_epoch,
                    status="pending",
                    reason=None,
                    responded_at=None,
                )
            )
            await changed(tx, chat)
            return accepted(chat, turn)

        return await self.database.mutate(
            "POST",
            f"/api/v1/hyperagent/conversations/{chat}/turns/{turn}/retry",
            key,
            {"database_epoch": epoch},
            queue,
            expected_database_epoch=epoch,
        )

    async def page(
        self,
        chat: str,
        goal: str | None,
        limit: int,
        cursor: str | None,
        *,
        include_receipts: bool = False,
    ) -> HyperConversationTurnPage:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            await require_visible_chat(conn, chat)
            scope = await DirectoryCursor.for_query(
                conn, "conversation-turns", chat + "/" + (goal or "")
            )
            query = (
                select(
                    turns.position,
                    turns.id,
                    turns.conversation_id,
                    turns.body["text"].as_string().label("text"),
                    turns.body["reply_to"].label("reply_to"),
                    turns.status,
                    turns.created_at,
                    turns.responded_at,
                    turns.model_ref,
                    turns.reply,
                    turns.reason,
                    turns.objective_id,
                    turns.input_id,
                    turns.scope_goal,
                    turns.body["continue_from"].as_string().label("continuation"),
                    jobs.c.status.label("job_status"),
                )
                .outerjoin(jobs, jobs.c.id == turns.job_id)
                .where(turns.conversation_id == chat)
            )
            if goal:
                query = query.where(or_(turns.objective_id == goal, turns.scope_goal == goal))
            if cursor:
                query = query.where(turns.position < int(scope.after(cursor)))
            rows = (
                (await conn.execute(query.order_by(turns.position.desc()).limit(limit + 1)))
                .mappings()
                .all()
            )
            receipts = await conversation_receipts(
                conn,
                chat,
                {
                    row.input_id: row.objective_id
                    for row in rows[:limit]
                    if row.status == "delegated" and row.input_id and row.objective_id
                }
                if include_receipts
                else {},
            )
        items = []
        for row in rows[:limit]:
            status, reason = row.status, row.reason
            if status == "pending" and row.job_status not in ("queued", "running", "cancelling"):
                status, reason = "failed", row.job_status or "job_unavailable"
            elif (
                not cursor
                and not goal
                and row.position == rows[0].position
                and status == "reply"
                and row.objective_id is None
                and row.input_id is None
                and row.scope_goal is None
                and not row.continuation
                and explicit_batch_order(row.text)
            ):
                reason = "undispatched_work_order"
            items.append(
                HyperConversationTurn.model_validate(
                    {
                        **row,
                        **receipts.get(row.input_id, {}),
                        "status": status,
                        "reason": reason,
                        "activity": row.job_status if status == "pending" else None,
                    },
                    extra="ignore",
                )
            )
        return HyperConversationTurnPage(
            items=items,
            next_cursor=(
                scope.encode(str(rows[limit - 1].position)) if len(rows) > limit else None
            ),
        )

    async def inputs_page(
        self, chat: str, limit: int, cursor: str | None, *, include_receipts: bool = False
    ) -> HyperConversationInputPage:
        """Read standalone user instructions that are not already represented by a chat turn."""
        source = inputs.c
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            await require_visible_chat(conn, chat)
            scope = await DirectoryCursor.for_query(conn, "hyper-conversation-inputs", chat)
            query = select(
                source.id,
                source.objective_id,
                source.text,
                source.created_at,
                source.delivery_state,
            ).where(
                source.objective_id.in_(goals_in_chat(chat)),
                source.issuer_kind == "user",
                ~select(turns.id).where(turns.input_id == source.id).exists(),
            )
            if cursor:
                stamp, identity = scope.after(cursor).split("|", 1)
                query = query.where(tuple_(source.created_at, source.id) < (stamp, identity))
            rows = await conn.execute(
                query.order_by(source.created_at.desc(), source.id.desc()).limit(limit + 1)
            )
            result = rows.mappings().all()
            requested: dict[str, list[str]] = defaultdict(list)
            for row in result[:limit]:
                if row.delivery_state in READ_ONLY_STATES:
                    requested[row.objective_id].append(row.id)
            replies: dict[str, HyperInquiryReceipt] = {}
            for objective, identities in requested.items():
                replies.update(await inquiry_receipts(conn, objective, identities))
            receipts = await conversation_receipts(
                conn,
                chat,
                {row.id: row.objective_id for row in result[:limit]} if include_receipts else {},
            )
        return HyperConversationInputPage(
            items=[
                HyperConversationInput(
                    id=row.id,
                    objective_id=row.objective_id,
                    text=row.text,
                    created_at=row.created_at,
                    inquiry=replies.get(row.id),
                    **receipts.get(row.id, {}),
                )
                for row in result[:limit]
            ],
            next_cursor=(
                scope.encode(f"{result[limit - 1].created_at}|{result[limit - 1].id}")
                if len(result) > limit
                else None
            ),
        )

    async def publish(self, tx: Transaction, lease: JobLease, result: JobResult) -> None:
        assert isinstance(result, HyperConversationJobResult)
        row = await current_turn(tx.connection, lease)
        if row.status == "delegated":
            return
        status, reply = result._answer or ("failed", None)
        now = utc_now().isoformat()
        await tx.connection.execute(
            update(conversation_turns)
            .where(turns.id == row.id)
            .values(
                status=status,
                reply=reply if reply is not None else row.reply,
                reason=result.reason,
                model_ref=result.model_ref,
                responded_at=now,
                reply_routes=row.reply_routes
                if reply is None and row.reply
                else result._reply_routes,
            )
        )
        await received_reply(
            tx.connection, row.objective_id or row.conversation_id, "reply-" + row.id, now
        )
        await changed(tx, row.conversation_id)

    async def proposal(self, source: str, route: FrozenModelRoute) -> HyperPlanningOutput | None:
        async with self.database.engine.connect() as conn:
            proposal = await conn.scalar(select(turns.proposal).where(turns.input_id == source))
        if proposal and proposal["binding_digest"] == route.binding_digest:
            return HyperPlanningOutput.model_validate(proposal["plan"])
        return None
