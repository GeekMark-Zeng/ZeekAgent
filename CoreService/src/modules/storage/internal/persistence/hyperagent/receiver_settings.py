"""Bind source-authored preferences after the receiving workspace and task are known."""

import os
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import bindparam, case, func, insert, select, update
from sqlalchemy.engine import Row, RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.domain.hyper_receiver_preferences import ReceiverDirective, receiver_directives
from zeekagent.domain.serialization import content_digest, utc_now
from zeekagent.domain.tool_permissions import narrower_permission
from zeekagent.domain.workspace_profile import label_key
from zeekagent.modules.contracts.api.coordinator_models import ModelLookup
from zeekagent.modules.contracts.api.permissions import PermissionLevel
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    mandates,
    source_spans,
    target_resolutions,
    transitions,
    work_items,
)


async def capture_receiver_settings(
    conn: AsyncConnection,
    objective: str,
    source: str,
    revision: int,
    epoch: str,
    instruction: str,
    lookup: ModelLookup,
    routes: dict[str, str],
    now: str,
) -> bool:
    choices = receiver_directives(instruction)
    if not choices:
        return False
    names: dict[str, str] = {}
    for choice in choices:
        name = choice.settings.model_ref
        if name and "/" not in name:
            if name not in names:
                names[name] = lookup.receiver_reference(name, routes)
            choice.settings.model_ref = names[name]
    await conn.execute(
        insert(transitions).values(
            id="receiver-input:" + source,
            objective_id=objective,
            scope_kind="input",
            scope_id=source,
            cause_ref=source,
            expected_version=revision,
            input_revision=revision,
            database_epoch=epoch,
            action="capture_receiver_settings",
            status="recorded",
            created_at=now,
            updated_at=now,
            coordinator_binding_snapshot={
                "digest": content_digest(instruction),
                "entries": [
                    choice.model_dump(mode="json", exclude_none=True) for choice in choices
                ],
            },
        )
    )
    return True


def receiver_ceiling(item: ColumnElement[str]) -> ColumnElement[str]:
    """Ordinary mandates take the original path; a specific grant belongs to one item and input."""
    m = mandates.c
    signed = mandates.alias("receiver_grant")
    grant = signed.c
    level = (
        select(
            case(
                (
                    (grant.objective_id == m.objective_id)
                    & (grant.work_item_id == item)
                    & (grant.issuer_ref == m.issuer_ref)
                    & (grant.revocation_epoch == m.revocation_epoch)
                    & (grant.scope_refs[2]["parent_version"].as_integer() == m.version)
                    & (grant.status == "active"),
                    grant.permission_ceiling,
                ),
                else_="workspace_readonly",
            )
        )
        .where(grant.id == "receiver:" + m.issuer_ref + ":" + item)
        .correlate_except(signed)
        .scalar_subquery()
    )
    return case(
        (
            m.scope_refs[1]["kind"].as_string() == "receiver_directives",
            func.coalesce(level, m.permission_ceiling),
        ),
        else_=m.permission_ceiling,
    )


def _label(value: str) -> str:
    return os.path.normcase(value) if os.path.isabs(value) else label_key(value)


def _allocate(
    choices: list[ReceiverDirective], targets: Sequence[Row[Any]], spans: Sequence[Row[Any]]
) -> tuple[dict[int, list[ReceiverDirective]], set[int]]:
    by_label: dict[str, set[int]] = defaultdict(set)
    all_indices = {row.proposal_index for row in targets}
    for row in targets:
        space = row.workspace or {}
        for value in (
            row.workspace_reference,
            space.get("id"),
            space.get("root_path"),
            space.get("name"),
            *space.get("aliases", []),
        ):
            if value:
                by_label[_label(value)].add(row.proposal_index)
    starts = [span.start_offset for span in spans]
    assigned: dict[int, list[ReceiverDirective]] = defaultdict(list)
    ambiguous: set[int] = set()
    for choice in choices:
        candidates = by_label[_label(choice.recipient)] if choice.recipient else all_indices
        if not candidates:
            continue
        owners = set()
        for i in range(bisect_left(starts, choice.start), len(spans)):
            span = spans[i]
            if span.start_offset >= choice.end:
                break
            if (
                span.end_offset <= choice.end
                and span.owner_index is not None
                and not span.joint_required
            ):
                owners.add(span.owner_index)
        if len(candidates) == 1 and (not owners or candidates == owners):
            index = next(iter(candidates))
        elif choice.recipient and len(owners) == 1 and owners <= candidates:
            index = next(iter(owners))
        else:
            ambiguous.update(candidates)
            continue
        assigned[index].append(choice)
    return assigned, ambiguous


def _merged_settings(choices: list[ReceiverDirective]) -> dict[str, str] | None:
    values: dict[str, str] = {}
    for choice in choices:
        if choice.needs_choice:
            return None
        for field, value in choice.settings.model_dump(exclude_none=True).items():
            if field in values and values[field] != value:
                return None
            values[field] = value
    return values


async def _placement_rows(
    conn: AsyncConnection, goal: str, source: str, plan: int
) -> Sequence[Row[Any]]:
    t, w = target_resolutions.c, work_items.c
    prior = target_resolutions.alias("earlier_receiver")
    return (
        await conn.execute(
            select(
                t.id,
                t.work_item_id,
                t.workspace_reference,
                t.workspace,
                t.proposal_index,
                w.session_id,
                w.input_revision,
                w.execution_settings,
                w.settings_revision,
                w.version,
                select(prior.c.id)
                .where(
                    prior.c.objective_id == goal,
                    prior.c.work_item_id == w.id,
                    prior.c.source_input_id != source,
                )
                .exists()
                .label("reused"),
                select(mandates.c.id)
                .where(mandates.c.id == "receiver:" + source + ":" + w.id)
                .exists()
                .label("issued"),
                select(transitions.c.id)
                .where(transitions.c.id == "dispatch:" + w.id + ":" + str(plan))
                .exists()
                .label("has_dispatch"),
            )
            .select_from(target_resolutions.outerjoin(work_items, w.id == t.work_item_id))
            .where(t.source_input_id == source, t.objective_id == goal, t.input_revision == plan)
        )
    ).all()


def _setting_records(
    parent: RowMapping,
    target: Row[Any],
    choices: list[ReceiverDirective],
    values: dict[str, str],
    now: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    original = target.execution_settings or {}
    desired = {**original, **values}
    if (
        "model_ref" in values
        and values["model_ref"] != original.get("model_ref")
        and "reasoning_effort" not in values
    ):
        desired["reasoning_effort"] = None
    level = cast(PermissionLevel | None, values.get("permission_level"))
    ceiling = parent.permission_ceiling
    if level:
        overall = (parent.execution_settings or {}).get("permission_level")
        ceiling = narrower_permission(overall, level) if overall else level
        desired["permission_level"] = ceiling
    revision = target.settings_revision + int(target.reused)
    source, item = parent.issuer_ref, target.work_item_id
    grant = {
        "id": f"receiver:{source}:{item}",
        "objective_id": parent.objective_id,
        "work_item_id": item,
        "issuer_ref": source,
        "scope_refs": [
            source,
            item,
            {
                "parent_version": parent.version,
                "source_digest": parent.content_digest,
                "settings_revision": revision,
                "ranges": [[choice.start, choice.end] for choice in choices],
            },
        ],
        # Model processing still needs the original source's live route authorization.
        "allowed_model_routes": {},
        "permission_ceiling": ceiling,
        "verification_strategy": parent.verification_strategy,
        "revocation_epoch": parent.revocation_epoch,
        "status": "active",
        "created_at": now,
        "updated_at": now,
    }
    return grant, {"item_key": item, "new_settings": desired, "new_revision": revision}


async def bind_receiver_settings(
    conn: AsyncConnection, source: str, plan: int, *, selected: str | None = None
) -> None:
    u, m, s, w = inputs.c, mandates.c, source_spans.c, work_items.c
    frozen = transitions.c
    parent = (
        (
            await conn.execute(
                select(
                    u.objective_id,
                    u.id.label("issuer_ref"),
                    u.text,
                    u.content_digest,
                    u.request_epoch,
                    u.execution_settings,
                    m.version,
                    m.permission_ceiling,
                    m.verification_strategy,
                    m.revocation_epoch,
                    frozen.coordinator_binding_snapshot.label("proof"),
                )
                .select_from(
                    transitions.join(
                        inputs,
                        (u.id == frozen.scope_id)
                        & (u.objective_id == frozen.objective_id)
                        & (u.input_revision == frozen.input_revision)
                        & (u.request_epoch == frozen.database_epoch),
                    ).outerjoin(
                        mandates,
                        (m.id == "mandate:" + u.id)
                        & (m.issuer_ref == u.id)
                        & (m.objective_id == u.objective_id)
                        & m.work_item_id.is_(None)
                        & (m.status == "active")
                        & (m.revocation_epoch == u.control_epoch)
                        & (m.scope_refs[1]["kind"].as_string() == "receiver_directives"),
                    )
                )
                .where(
                    frozen.id == "receiver-input:" + source,
                    frozen.cause_ref == source,
                    frozen.action == "capture_receiver_settings",
                    frozen.status == "recorded",
                    u.issuer_kind == "user",
                )
            )
        )
        .mappings()
        .one_or_none()
    )
    if not parent:
        return
    proof = parent.proof
    if proof["digest"] != parent.content_digest or content_digest(parent.text) != proof["digest"]:
        return
    choices = [ReceiverDirective.model_validate(entry) for entry in proof["entries"]]
    rows = await _placement_rows(conn, parent.objective_id, source, plan)
    spans = (
        await conn.execute(
            select(s.start_offset, s.end_offset, s.owner_index, s.joint_required)
            .where(
                s.source_input_id == source,
                s.objective_id == parent.objective_id,
                s.plan_revision == plan,
            )
            .order_by(s.start_offset)
        )
    ).all()
    assigned, ambiguous = _allocate(choices, rows, spans)
    now = utc_now().isoformat()
    grants, changes, held, held_settings = [], [], [], []
    for target in rows:
        item, index = target.work_item_id, target.proposal_index
        if (
            not item
            or target.issued
            or target.session_id
            or target.input_revision != plan
            or (selected and target.id != selected)
            or (index not in assigned and index not in ambiguous)
        ):
            continue
        values = _merged_settings(assigned[index]) if index not in ambiguous else None
        if values is None:
            if parent.version is not None and not target.has_dispatch:
                held.append(
                    dict(
                        id=f"dispatch:{item}:{plan}",
                        objective_id=parent.objective_id,
                        scope_kind="work_item",
                        scope_id=item,
                        cause_ref=source,
                        expected_version=target.version,
                        input_revision=plan,
                        database_epoch=parent.request_epoch,
                        action="dispatch",
                        status="blocked",
                        reason="receiver_settings_unclear",
                        created_at=now,
                        updated_at=now,
                    )
                )
                grant, restricted = _setting_records(
                    parent, target, assigned[index], {"permission_level": "workspace_readonly"}, now
                )
                grants.append(grant)
                held_settings.append(restricted)
            continue
        grant, change = _setting_records(parent, target, assigned[index], values, now)
        if parent.version is not None:
            grants.append(grant)
        changes.append(change)
    change_item = (
        update(work_items)
        .where(w.id == bindparam("item_key"))
        .values(version=w.version + 1, updated_at=now)
    )
    change_settings = change_item.values(
        execution_settings=bindparam("new_settings"), settings_revision=bindparam("new_revision")
    )
    if grants:
        await conn.execute(insert(mandates), grants)
    if changes:
        await conn.execute(change_settings, changes)
    if held:
        await conn.execute(insert(transitions), held)
        await conn.execute(
            change_settings.values(dispatch_state="dispatch_blocked", ready_since=None),
            held_settings,
        )
