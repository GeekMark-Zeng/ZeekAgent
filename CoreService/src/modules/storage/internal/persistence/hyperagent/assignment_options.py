"""Freeze eligible acceptance gaps and registered recipients for a coordination decision."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any

from pydantic import JsonValue
from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_context import HyperContextSource
from zeekagent.domain.hyper_inquiries import HyperReportReference, ProposedAcceptanceOwner
from zeekagent.domain.hyper_planning import HyperSourceAssignment
from zeekagent.domain.hyper_source_text import source_passages, unquoted_ranges
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.planning import input_decision
from zeekagent.modules.storage.internal.persistence.hyperagent.report_sources import (
    registered_location,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import selection
from zeekagent.modules.storage.internal.persistence.hyperagent.source_evidence import (
    current_evidence,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    active_source_mandate,
    source_model_routes,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_inputs import original_texts
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
    objectives,
    source_spans,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs


def invalid(reason: str = "invalid_acceptance_assignment") -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "Review the acceptance assignment.",
        409,
        details={"reason": reason},
    )


@dataclass(frozen=True)
class AcceptanceGap:
    source_input_id: str
    start_offset: int
    end_offset: int
    content_digest: str
    quote: str
    joint_required: bool
    participant_indices: list[int]
    source_revision: int
    owner_index: int | None
    evidence_digest: str | None


@dataclass(frozen=True)
class AssignmentOptions:
    manifest_revision: int
    source: str
    routes: dict[str, str]
    gaps: dict[str, AcceptanceGap]
    tasks: dict[str, RowMapping]

    def prompt(self) -> dict[str, Any]:
        task_ids = {row.proposal_index: row.id for row in self.tasks.values()}
        return {
            "outcomes": [
                {
                    "id": key,
                    "text": gap.quote,
                    "joint_required": gap.joint_required,
                    **(
                        {"current_owner_task_id": task_ids[gap.owner_index]}
                        if gap.owner_index is not None
                        else {}
                    ),
                    "previous_participants": [
                        task_ids[i] for i in sorted(gap.participant_indices) if i in task_ids
                    ],
                }
                for key, gap in self.gaps.items()
            ],
            "work_items": [
                {"task_id": row.id, "workspace": row.workspace_name, "outcome": row.outcome}
                for row in self.tasks.values()
            ],
        }

    def context_sources(self, offered: dict[str, Any]) -> list[HyperContextSource]:
        sources = []
        for outcome in offered["outcomes"]:
            key = outcome["id"]
            gap = self.gaps[key]
            sources.append(
                HyperContextSource(
                    kind="requirement",
                    resource_id=key,
                    version=self.manifest_revision,
                    digest=content_digest(outcome),
                    policy_revision=self.manifest_revision,
                    included=True,
                    input_id=gap.source_input_id,
                    input_revision=gap.source_revision,
                    input_digest=gap.content_digest,
                    start_offset=gap.start_offset,
                    end_offset=gap.end_offset,
                )
            )
        for task in offered["work_items"]:
            row = self.tasks[task["task_id"]]
            sources.append(
                HyperContextSource(
                    kind="work_item",
                    resource_id=row.id,
                    version=row.version,
                    digest=content_digest(task),
                    policy_revision=row.control_epoch,
                    included=True,
                )
            )
        return sources

    def fence(
        self,
        choices: list[ProposedAcceptanceOwner],
        refs: list[HyperReportReference],
        required: set[str],
        *,
        rechecking: bool = False,
    ) -> str:
        seen = set()
        selected: list[JsonValue] = []
        failure = "assignment_scope_changed" if rechecking else "invalid_acceptance_assignment"
        for choice in choices:
            gap = self.gaps.get(choice.requirement_id)
            names = set(choice.participant_task_ids)
            if (
                not gap
                or choice.requirement_id in seen
                or len(names) != len(choice.participant_task_ids)
                or choice.owner_task_id not in names
                or not names <= self.tasks.keys()
                or choice.source_number > len(refs)
            ):
                raise invalid(failure)
            fact = refs[choice.source_number - 1]
            participants = [self.tasks[name] for name in sorted(names)]
            indices = {task.proposal_index for task in participants}
            if (
                fact.kind != "needs_decision"
                or fact.id not in required
                or fact.task_id not in names
                or self.tasks[choice.owner_task_id].proposal_index == gap.owner_index
                or gap.joint_required
                and len({task.workspace_id for task in participants}) < 2
                or gap.participant_indices
                and indices != set(gap.participant_indices)
            ):
                raise invalid(failure)
            seen.add(choice.requirement_id)
            selected.append(
                [
                    asdict(gap),
                    [{str(name): task[name] for name in task} for task in participants],
                    choice.model_dump(mode="json"),
                ]
            )
        return content_digest([self.manifest_revision, self.source, selected])


async def eligible_gaps(
    conn: AsyncConnection,
    goal: str,
    revision: int,
    claims: list[dict[str, Any]],
    choices: list[ProposedAcceptanceOwner] | None,
    reporting_tasks: set[str],
) -> dict[str, AcceptanceGap]:
    s, u = source_spans.c, inputs.c
    target = target_resolutions.c
    reporters = select(target.proposal_index).where(
        target.objective_id == goal,
        target.input_revision == revision,
        target.work_item_id.in_(reporting_tasks),
    )
    participants = func.json_each(s.participant_indices).table_valued("value")
    reported_joint = (
        s.joint_required
        & select(participants.c.value).where(participants.c.value.in_(reporters)).exists()
    )
    query = (
        select(
            s.source_input_id,
            s.source_revision,
            s.start_offset,
            s.end_offset,
            s.participant_indices,
            s.joint_required,
            s.owner_index,
            s.evidence,
            s.plan_revision,
            u.content_digest,
        )
        .select_from(
            source_spans.join(
                inputs, (u.id == s.source_input_id) & (u.objective_id == s.objective_id)
            ).join(mandates, active_source_mandate)
        )
        .where(
            s.objective_id == goal,
            s.source_revision <= revision,
            u.input_revision == s.source_revision,
            u.issuer_kind == "user",
            (s.owner_index.is_(None) & s.evidence.is_(None))
            | (s.owner_index.is_not(None) & reported_joint),
            or_(s.plan_revision == revision, s.plan_revision.is_(None)),
        )
    )
    if choices is not None:
        keys = []
        for choice in choices:
            # The model's IDs already matched exact host-offered keys in the read snapshot.
            source, start, end = choice.requirement_id.rsplit(":", 2)
            keys.append((source, int(start), int(end)))
        query = query.where(tuple_(s.source_input_id, s.start_offset, s.end_offset).in_(keys))
    rows = (await conn.execute(query.order_by(s.source_revision, s.start_offset))).mappings().all()
    verified = await current_evidence(conn, goal, revision, rows)
    grouped: dict[str, list[RowMapping]] = defaultdict(list)
    for row in rows:
        if (row.source_input_id, row.start_offset) not in verified:
            grouped[row.source_input_id].append(row)
    if not grouped:
        return {}
    excluded: dict[int, list[HyperSourceAssignment]] = defaultdict(list)
    for claim in claims:
        if claim["owner_index"] is None and not claim["participant_indices"]:
            excluded[claim["input_revision"]].append(HyperSourceAssignment.model_validate(claim))
    originals = await original_texts(conn, goal, set(grouped))
    gaps = {}
    for source, rows in grouped.items():
        first = rows[0]
        text = originals[source]
        if content_digest(text) != first.content_digest:
            raise invalid("source_revision_changed")
        reserved = set()
        if no_audience := excluded.get(first.source_revision):
            cuts = (offset for row in rows for offset in (row.start_offset, row.end_offset))
            reserved = {
                (start, end)
                for start, end, claim in source_passages(text, no_audience, cuts)
                if claim
            }
        prose = unquoted_ranges(text)
        segment = next(prose, None)
        for row in rows:
            start, end = row.start_offset, row.end_offset
            if not 0 <= start < end <= len(text):
                raise invalid("source_revision_changed")
            while segment and segment[1] <= start:
                segment = next(prose, None)
            if (
                segment
                and segment[0] <= start
                and end <= segment[1]
                and (start, end) not in reserved
            ):
                gaps[f"{source}:{start}:{end}"] = AcceptanceGap(
                    source,
                    start,
                    end,
                    first.content_digest,
                    text[start:end],
                    row.joint_required,
                    row.participant_indices,
                    first.source_revision,
                    row.owner_index,
                    content_digest(row.evidence) if row.evidence else None,
                )
    return gaps


async def assignment_options(
    conn: AsyncConnection,
    goal: str,
    revision: int,
    reporting_tasks: set[str],
    choices: list[ProposedAcceptanceOwner] | None = None,
) -> AssignmentOptions | None:
    g, u, t, w, a = objectives.c, inputs.c, target_resolutions.c, work_items.c, assignments.c
    config, _ = await selection(conn)
    if not config.dispatch_enabled:
        return None
    origin = (
        await conn.execute(
            select(
                u.id,
                g.requirements_revision,
                jobs.c.snapshot_json["result"]["plan"]["source_assignments"].label("claims"),
            )
            .select_from(
                objectives.join(inputs, u.objective_id == g.id)
                .join(transitions, input_decision())
                .join(jobs, jobs.c.id == transitions.c.job_id)
            )
            .where(
                g.id == goal,
                g.intent == "active",
                ~g.review_required,
                g.closure == "open",
                g.input_revision == revision,
                u.input_revision == revision,
                u.issuer_kind == "user",
                u.delivery_state == "proposed",
                jobs.c.status == "succeeded",
            )
        )
    ).first()
    if not origin:
        return None
    gaps = await eligible_gaps(conn, goal, revision, origin.claims or [], choices, reporting_tasks)
    if not gaps:
        return None
    allowed = await source_model_routes(conn, "mandate:" + origin.id)
    if not allowed:
        return None
    registered = (
        select(
            w.id,
            w.version,
            w.control_epoch,
            w.settings_revision,
            w.workspace_id,
            w.session_id,
            w.development_id,
            workspaces.c.location_epoch,
            workspaces.c.display_name.label("workspace_name"),
            t.id.label("target"),
            t.version.label("target_version"),
            t.outcome,
            t.proposal_index,
            a.run_id,
            a.generation,
        )
        .select_from(
            work_items.join(workspaces, workspaces.c.id == w.workspace_id)
            .join(target_resolutions, registered_location())
            .outerjoin(assignments, (a.work_item_id == w.id) & (a.status == "active"))
        )
        .where(
            w.objective_id == goal,
            w.input_revision == revision,
            w.intent == "active",
            w.management_state == "managed",
            t.state == "registered",
            workspaces.c.deleted_at.is_(None),
            workspaces.c.archived_at.is_(None),
        )
    )
    if choices is not None:
        registered = registered.where(
            w.id.in_({member for choice in choices for member in choice.participant_task_ids})
        )
    elif all(gap.participant_indices for gap in gaps.values()):
        admitted = {index for gap in gaps.values() for index in gap.participant_indices}
        registered = registered.where(t.proposal_index.in_(admitted))
    targets = (await conn.execute(registered.order_by(t.proposal_index))).mappings()
    tasks = {row.id: row for row in targets}
    available = {row.proposal_index for row in tasks.values()}
    gaps = {
        key: gap
        for key, gap in gaps.items()
        if set(gap.participant_indices) <= available
        and (gap.owner_index is None or gap.owner_index in available)
    }
    return (
        AssignmentOptions(origin.requirements_revision, origin.id, allowed, gaps, tasks)
        if tasks and gaps
        else None
    )
