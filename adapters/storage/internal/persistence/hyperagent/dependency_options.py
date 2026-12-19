"""Derive exact dependency edits from the user's file designations and the reporting work items."""

from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from pydantic import JsonValue
from sqlalchemy import or_, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import file_rules
from zeekagent.adapters.storage.internal.persistence.hyperagent.review_scope import (
    registered_tasks,
    review_origin,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_grants import (
    source_model_routes,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    dependencies,
    handoffs,
    inputs,
    plan_edges,
    work_items,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_context import HyperContextSource
from zeekagent.domain.hyper_handoffs import HyperFileHandoff
from zeekagent.domain.hyper_inquiries import HyperReportReference, ProposedDependencyChange
from zeekagent.domain.hyper_requirements import HyperRequirementParticipant
from zeekagent.domain.serialization import content_digest


def conflict(reason: str = "dependency_scope_changed") -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The dependency change could not be applied.",
        409,
        details={"reason": reason},
    )


def task_fingerprint(row: RowMapping) -> str:
    # Execution controls and bindings are authoritative. A display-only version change is harmless.
    return content_digest({key: row[key] for key in row if key != "version"})


def task_material(task: RowMapping) -> dict[str, JsonValue]:
    return {"task_id": task.id, "workspace": task.workspace_name, "outcome": task.outcome}


def file_material(rule: RowMapping) -> dict[str, Any]:
    return {key: rule[key] for key in HyperFileHandoff.model_fields}


def participant(row: RowMapping) -> HyperRequirementParticipant:
    return HyperRequirementParticipant(
        task_id=row.id,
        workspace_id=row.workspace_id,
        workspace_name=row.workspace_name,
        outcome=row.outcome,
    )


@dataclass(frozen=True)
class DependencyOption:
    rule: RowMapping
    supplier: RowMapping
    recipient: RowMapping
    result: str
    previous: RowMapping | None
    edge: RowMapping | None
    retained_edge: str | None = None

    @property
    def id(self) -> str:
        return content_digest(
            [
                self.rule.id,
                self.supplier.id,
                self.recipient.id,
                self.result,
                self.edge.id if self.edge else None,
                self.retained_edge,
            ]
        )

    def parties(self) -> tuple[RowMapping, ...]:
        return (
            (self.supplier, self.recipient, self.previous)
            if self.previous
            else (self.supplier, self.recipient)
        )

    def prompt(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "rule_id": self.rule.id,
            "file": file_material(self.rule),
            "required_result": self.result,
            **({"retained_edge_id": self.retained_edge} if self.retained_edge else {}),
            "supplier": task_material(self.supplier),
            "recipient": task_material(self.recipient),
            **({"previous_supplier": task_material(self.previous)} if self.previous else {}),
        }


@dataclass(frozen=True)
class DependencyOptions:
    source: str
    revision: int
    manifest_revision: int
    routes: dict[str, str]
    offered: dict[str, DependencyOption]
    graph: tuple[RowMapping, ...]

    @cached_property
    def rule_versions(self) -> dict[str, int]:
        return {o.rule.id: o.rule.version for o in self.offered.values()}

    @cached_property
    def member_versions(self) -> dict[str, str]:
        return {t.id: task_fingerprint(t) for o in self.offered.values() for t in o.parties()}

    def context_sources(self) -> list[HyperContextSource]:
        facts: dict[str, HyperContextSource] = {}
        for item in self.offered.values():
            rule = item.rule
            facts[rule.id] = HyperContextSource(
                kind="file_handoff",
                resource_id=rule.id,
                version=rule.version,
                policy_revision=rule.version,
                included=True,
                input_id=self.source,
                input_revision=self.revision,
                digest=content_digest(file_material(rule)),
            )
            for task in item.parties():
                facts[task.id] = HyperContextSource(
                    kind="work_item",
                    resource_id=task.id,
                    version=task.version,
                    policy_revision=task.control_epoch,
                    included=True,
                    digest=content_digest(task_material(task)),
                )
        return list(facts.values())

    def fence(
        self,
        changes: list[ProposedDependencyChange],
        refs: list[HyperReportReference],
        required: set[str],
    ) -> str:
        chosen_rules: set[str] = set()
        removed: set[str] = set()
        records: list[JsonValue] = []
        for change in changes:
            choice = self.offered.get(change.option_id)
            if not choice or change.source_number > len(refs) or choice.rule.id in chosen_rules:
                raise conflict("invalid_dependency_change")
            report = refs[change.source_number - 1]
            if (
                report.id not in required
                or report.kind != "needs_decision"
                or report.task_id not in {p.id for p in choice.parties()}
                or choice.edge is not None
                and choice.edge.id in removed
            ):
                raise conflict("invalid_dependency_change")
            chosen_rules.add(choice.rule.id)
            if choice.edge is not None:
                removed.add(choice.edge.id)
            records.append(
                [
                    change.option_id,
                    report.id,
                    choice.rule.version,
                    [task_fingerprint(p) for p in choice.parties()],
                    dict(choice.edge) if choice.edge is not None else None,
                ]
            )
        return content_digest([self.source, self.manifest_revision, records])


async def current_rules(conn: AsyncConnection, source: str, versions: dict[str, int]) -> bool:
    if not versions:
        return True
    f = file_rules.c
    seen = await conn.execute(
        select(f.id, f.version).where(
            f.input_id == source,
            f.id.in_(versions),
            f.status == "active",
        )
    )
    return {identity: version for identity, version in seen} == versions


async def require_dependency_scope(
    conn: AsyncConnection,
    goal: str,
    revision: int,
    source: str,
    manifest: int | None,
    rules: dict[str, int],
    members: dict[str, str],
) -> None:
    if not rules:
        return
    origin = await review_origin(conn, goal, revision)
    if (
        not origin
        or origin.id != source
        or origin.requirements_revision != manifest
        or not await current_rules(conn, source, rules)
    ):
        raise conflict()
    rows = (
        await conn.execute(registered_tasks(goal, revision).where(work_items.c.id.in_(members)))
    ).mappings()
    if {r.id: task_fingerprint(r) for r in rows} != members:
        raise conflict()


async def dependency_options(
    conn: AsyncConnection, goal: str, revision: int, reporting: set[str]
) -> DependencyOptions | None:
    f, e, d = file_rules.c, plan_edges.c, dependencies.c
    designations = (
        (
            await conn.execute(
                select(file_rules)
                .join(inputs, inputs.c.id == f.input_id)
                .where(f.objective_id == goal, inputs.c.input_revision == revision)
                .order_by(f.ordinal)
            )
        )
        .mappings()
        .all()
    )
    if not any(r.status == "active" for r in designations):
        return None
    origin = await review_origin(conn, goal, revision)
    if not origin:
        return None
    routes = await source_model_routes(conn, "mandate:" + origin.id)
    if not routes:
        return None
    tasks = (
        (
            await conn.execute(
                registered_tasks(goal, revision).where(
                    or_(work_items.c.session_id.is_(None), assignments.c.id.is_not(None))
                )
            )
        )
        .mappings()
        .all()
    )
    members: dict[str, list[RowMapping]] = defaultdict(list)
    by_index = {task.proposal_index: task for task in tasks}
    for task in tasks:
        members[task.workspace_id].append(task)
    edges = (
        (
            await conn.execute(
                select(
                    e.id,
                    e.upstream_index,
                    e.downstream_index,
                    e.required_result,
                    e.dependency_id,
                    d.status,
                    d.result_ref,
                    select(handoffs.c.id)
                    .where(handoffs.c.dependency_id == d.id)
                    .correlate(dependencies)
                    .exists()
                    .label("issued"),
                )
                .outerjoin(dependencies, d.id == e.dependency_id)
                .where(e.objective_id == goal, e.input_revision == revision)
                .order_by(e.id)
            )
        )
        .mappings()
        .all()
    )
    incoming: dict[int, list[RowMapping]] = defaultdict(list)
    for edge in edges:
        incoming[edge.downstream_index].append(edge)
    # Even a withdrawn designation prevents replacing that supplier under another workspace's grant.
    protected = {
        (r.producer_workspace_id, r.recipient_workspace_id, r.required_result) for r in designations
    }
    offers = {}
    for rule in designations:
        if rule.status != "active":
            continue
        senders, receivers = (
            members[rule.producer_workspace_id],
            members[rule.recipient_workspace_id],
        )
        # Keep an existing, unambiguous correct edge (and any receipts issued against its ID).
        sender_indices = {s.proposal_index for s in senders}
        existing = [
            edge
            for r in receivers
            for edge in incoming[r.proposal_index]
            if edge.upstream_index in sender_indices
            and (rule.required_result is None or edge.required_result == rule.required_result)
        ]
        if len(existing) > 1:
            continue
        retained = None
        if existing:
            correct = existing[0]
            retained = correct.id
            senders = [by_index[correct.upstream_index]]
            receivers = [by_index[correct.downstream_index]]
        for receiver in receivers:
            purpose = rule.required_result or rule.path
            for sender in senders:
                if not retained and reporting.intersection((sender.id, receiver.id)):
                    add = DependencyOption(rule, sender, receiver, purpose, None, None)
                    offers[add.id] = add
                if not rule.required_result:
                    continue
                for edge in incoming[receiver.proposal_index]:
                    previous = by_index.get(edge.upstream_index)
                    if (
                        not previous
                        or previous.id == sender.id
                        or edge.required_result != purpose
                        or edge.status != "pending"
                        or edge.result_ref
                        or edge.issued
                        or (previous.workspace_id, receiver.workspace_id, purpose) in protected
                        or (previous.workspace_id, receiver.workspace_id, None) in protected
                        or not reporting.intersection((previous.id, sender.id, receiver.id))
                    ):
                        continue
                    move = DependencyOption(
                        rule, sender, receiver, purpose, previous, edge, retained
                    )
                    offers[move.id] = move
    return (
        DependencyOptions(
            origin.id, revision, origin.requirements_revision, routes, offers, tuple(edges)
        )
        if offers
        else None
    )
