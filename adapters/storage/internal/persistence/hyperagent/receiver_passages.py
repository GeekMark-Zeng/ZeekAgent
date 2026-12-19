"""Project only the original passages assigned to one recipient in this plan."""

import os
import re
from collections import deque
from dataclasses import replace

from pydantic import JsonValue
from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent import native_bindings
from zeekagent.adapters.storage.internal.persistence.hyperagent.delivery_reporting import (
    reporting_records,
    work_from_record,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_references import (
    ResultScope,
    execution_owner,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import file_rules
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_extensions import (
    source_in_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_grants import (
    private_to_original_recipient,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    dependencies,
    inputs,
    mandates,
    source_spans,
    target_resolutions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.target_directory import lookup
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_batch_orders import batch_contribution
from zeekagent.domain.hyper_source_text import addressed_ranges, native_execution_reference
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.domain.workspace_profile import label_key
from zeekagent.ports.api.coordination import CoordinationInput, ReceiverPassage


async def named_handoff_passages(
    conn: AsyncConnection, item: str, source: CoordinationInput
) -> tuple[ReceiverPassage, ...]:
    producer, recipient = work_items.alias("producer"), work_items.alias("recipient")
    d, f = dependencies.c, file_rules.c
    purposes = await conn.scalars(
        select(d.required_result)
        .distinct()
        .select_from(
            dependencies.join(producer, producer.c.id == d.upstream_id)
            .join(recipient, recipient.c.id == d.downstream_id)
            .join(
                file_rules,
                (f.input_id == source.input_id)
                & (f.objective_id == d.objective_id)
                & (f.producer_workspace_id == producer.c.workspace_id)
                & (f.recipient_workspace_id == recipient.c.workspace_id)
                & (f.required_result == d.required_result),
            )
        )
        .where(
            d.objective_id == source.objective_id,
            (d.upstream_id == item) | (d.downstream_id == item),
            f.status == "active",
            d.status != "superseded",
        )
    )
    spans = []
    for purpose in purposes:
        # The user selected this exact result for these two recipients. No neighbouring free
        # text is granted. A fixed opening handoff verb may accompany the named result.
        matches = re.finditer(re.escape(purpose), source.text, re.IGNORECASE)
        match = next(matches, None)
        if match is None or next(matches, None) is not None:
            continue
        start, end = match.span()
        prefix = source.text[:start]
        if re.fullmatch(
            r"\s*(?:(?:prepare|publish|deliver|share|send|transfer)\s+(?:(?:the|a|an)\s+)?"
            r"|(?:\u51c6\u5907|\u53d1\u5e03|\u4ea4\u4ed8|\u5206\u4eab|\u53d1\u9001)\s*)",
            prefix,
            re.IGNORECASE,
        ):
            start = len(prefix) - len(prefix.lstrip())
        spans.append((start, end))
    return tuple(
        ReceiverPassage(
            source.input_id, source.revision, start, end, source.text[start:end], False, True
        )
        for start, end in sorted(set(spans))
    )


async def receiver_passages(
    conn: AsyncConnection,
    item: str,
    source: CoordinationInput,
    *,
    assigned_ranges: set[tuple[str, int, int]] | None = None,
) -> tuple[ReceiverPassage, ...]:
    t, s = target_resolutions.c, source_spans.c
    plan = (t.objective_id == source.objective_id, t.input_revision == source.plan)
    target = (
        await conn.execute(
            select(
                t.proposal_index, t.workspace_reference, t.workspace, t.basis, t.source_input_id
            ).where(*plan, t.work_item_id == item)
        )
    ).one()
    participants = func.json_each(s.participant_indices).table_valued("value")
    this_plan = (s.objective_id == source.objective_id, s.plan_revision == source.plan)
    filters = [
        *this_plan,
        ~private_to_original_recipient(s.source_input_id, target.source_input_id),
    ]
    if assigned_ranges is not None:
        filters.append(tuple_(s.source_input_id, s.start_offset, s.end_offset).in_(assigned_ranges))
    rows = (
        await conn.execute(
            select(
                s.source_input_id,
                s.source_revision,
                s.start_offset,
                s.end_offset,
                s.owner_index,
                s.joint_required,
                func.json_array_length(s.participant_indices).label("participant_count"),
            )
            .where(
                *filters,
                s.source_revision <= source.revision,
                select(participants.c.value)
                .where(participants.c.value == target.proposal_index)
                .exists(),
            )
            .order_by(s.source_revision, s.start_offset)
        )
    ).all()
    if not rows:
        if assigned_ranges is not None:
            return ()
        # Older plans may have a single directly addressed request and no allocation manifest.
        # A multi-item plan or an unassigned note cannot authorize forwarding the whole input.
        if await conn.scalar(select(select(s.source_input_id).where(*this_plan).exists())):
            return ()
        rules = await reporting_records(conn, source.objective_id, [source.input_id])
        if record := rules.get(source.input_id):
            projected = work_from_record(source.text, record)
            if not projected.strip():
                return ()
            source = replace(source, text=projected)
        reference = target.workspace_reference
        if reference and not await conn.scalar(
            select(select(t.id).where(*plan, t.proposal_index != target.proposal_index).exists())
        ):
            directly_named = [
                (left, right)
                for left, right, label in addressed_ranges(source.text, single_sentence=True)
                if label_key(label) == label_key(reference)
            ]
            if len(directly_named) == 1:
                start, end = directly_named[0]
                # Additional clauses still need their own source allocation.
                split = re.search(
                    r"[,\uff0c]|\s+and\s+(?:ask|tell|keep)\b|(?:\u5e76|\u518d)\u8ba9",
                    source.text[start:end],
                    re.IGNORECASE,
                )
                if split:
                    end = start + split.start()
                return (
                    ReceiverPassage(
                        source.input_id,
                        source.revision,
                        start,
                        end,
                        source.text[start:end],
                        False,
                        False,
                    ),
                )
            if source.text.count(reference) != 1:
                return await named_handoff_passages(conn, item, source)
            at = source.text.index(reference)
            # The workspace reference may itself contain dots, spaces or punctuation.
            # Keep the directly addressed clause; subsequent free text needs its own allocation.
            delimiters = ".!?;\r\n\u3002\uff01\uff1f\uff1b"
            start = max(source.text.rfind(ch, 0, at) for ch in delimiters) + 1
            end = at + len(reference)
            while start < at and source.text[start].isspace():
                start += 1
            while end < len(source.text) and source.text[end] in "\"'”’)]":
                end += 1
            if (
                end < len(source.text)
                and source.text[end] in delimiters
                and not source.text[end].isspace()
            ):
                end += 1
            return (
                ReceiverPassage(
                    source.input_id,
                    source.revision,
                    start,
                    end,
                    source.text[start:end],
                    False,
                    False,
                ),
            )
        return await named_handoff_passages(conn, item, source)
    originals = {source.input_id: (source.revision, source.text)}
    prior = {row.source_input_id for row in rows} - originals.keys()
    if prior:
        for identity, revision, text, digest in await conn.execute(
            select(
                inputs.c.id, inputs.c.input_revision, inputs.c.text, inputs.c.content_digest
            ).where(
                inputs.c.objective_id == source.objective_id,
                inputs.c.issuer_kind == "user",
                inputs.c.id.in_(prior),
            )
        ):
            if content_digest(text) == digest:
                originals[identity] = (revision, text)
    result = []
    addresses = {
        identity: deque(addressed_ranges(text)) for identity, (_, text) in originals.items()
    }
    mentioned: set[tuple[str, str]] = set()
    for row in rows:
        revision, text = originals.get(row.source_input_id, (0, ""))
        if revision != row.source_revision or not (
            0 <= row.start_offset < row.end_offset <= len(text)
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The original workspace passage needs review.",
                409,
                details={"reason": "source_revision_changed"},
            )
        labels = addresses[row.source_input_id]
        while labels and labels[0][1] <= row.start_offset:
            labels.popleft()
        for start, _, reference in labels:
            if start >= row.end_offset:
                break
            mentioned.add((row.source_input_id, reference))
        wording = text[row.start_offset : row.end_offset]
        local = (
            batch_contribution(text, wording, row.participant_count)
            if not row.joint_required and row.participant_count > 1
            else None
        )
        result.append(
            ReceiverPassage(
                row.source_input_id,
                revision,
                row.start_offset,
                row.end_offset,
                wording,
                row.owner_index == target.proposal_index
                or (not row.joint_required and row.participant_count > 1),
                row.joint_required,
                local,
                row.participant_count if local else 0,
            )
        )
    own = target.workspace or {}
    original_owners: dict[tuple[str, str], set[str]] = {}
    if mentioned:
        for origin, label, workspace in await conn.execute(
            select(t.source_input_id, t.workspace_reference, t.workspace).where(
                t.objective_id == source.objective_id,
                t.source_input_id.in_({identity for identity, _ in mentioned}),
                t.state == "registered",
                t.basis == "alias",
            )
        ):
            original_owners.setdefault((origin, label_key(label)), set()).add(workspace["id"])
    for origin, reference in mentioned:
        if reference == item:
            continue
        if native_execution_reference(reference):
            explicit = await native_bindings.for_reference(conn, origin, reference)
            if explicit:
                if await native_bindings.owns_passage(
                    conn,
                    source.objective_id,
                    source.plan,
                    target.proposal_index,
                    origin,
                    explicit,
                ):
                    continue
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The original passage names a different task.",
                    409,
                    details={"reason": "source_receiver_mismatch"},
                )
            if (
                assigned_ranges is not None
                and (await execution_owner(conn, reference, objective=source.objective_id)).task
                == item
            ):
                continue
        if re.fullmatch(r"hitem_[0-9a-f]{32}", reference):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The passage addresses another work item.",
                409,
                details={"reason": "source_receiver_mismatch"},
            )
        if reference == own.get("id") or os.path.normcase(reference) == os.path.normcase(
            own.get("root_path", "")
        ):
            continue
        if (
            target.basis == "user_choice"
            and origin == target.source_input_id
            and target.workspace_reference
            and label_key(target.workspace_reference) == label_key(reference)
            and label_key(reference)
            in {label_key(n) for n in (own.get("name", ""), *own.get("aliases", []))}
        ):
            # The user's choice resolved this original name for this work item.
            continue
        owners = original_owners.get((origin, label_key(reference)))
        if owners is None:
            owners = {candidate.id for candidate in await lookup(conn, reference)}
        if (assigned_ranges is not None and not owners) or any(
            identifier != own.get("id") for identifier in owners
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The original passage addresses a different registered workspace.",
                409,
                details={"reason": "source_receiver_mismatch"},
            )
    return tuple(result)


async def require_legacy_receiver_scope(conn: AsyncConnection, item: str, mandate: str) -> None:
    u, m, t = inputs.c, mandates.c, target_resolutions.c
    row = (
        await conn.execute(
            select(
                u.objective_id,
                u.id,
                u.input_revision,
                u.text,
                u.content_digest,
                t.input_revision.label("plan"),
            )
            .join(mandates, (m.issuer_ref == u.id) & (m.objective_id == u.objective_id))
            .join(
                target_resolutions, (t.source_input_id == u.id) & (t.objective_id == u.objective_id)
            )
            .where(
                m.id == mandate,
                t.work_item_id == item,
                source_in_plan(inputs, t.input_revision),
                u.issuer_kind == "user",
            )
        )
    ).one_or_none()
    if row and content_digest(row.text) == row.content_digest:
        source = CoordinationInput(
            row.objective_id, row.id, row.input_revision, row.text, plan_revision=row.plan
        )
        covered = 0
        for passage in await receiver_passages(conn, item, source):
            if passage.input_id != source.input_id:
                continue
            if source.text[covered : passage.start].strip():
                break
            covered = max(covered, passage.end)
        else:
            if not source.text[covered:].strip():
                return
    raise ServiceError(
        ErrorCode.PERMISSION_DENIED,
        "This earlier workspace execution contains unscoped objective text. Start a new scoped "
        "work item to continue without resending the old history.",
        403,
        details={"reason": "legacy_receiver_scope_unverified"},
    )


def acceptance_notes(passages: tuple[ReceiverPassage, ...]) -> str:
    duties: list[JsonValue] = [
        {
            "original_outcome": passage.local_text or passage.text,
            "joint": passage.joint,
            **({"scope": "this_workspace"} if passage.local_text else {}),
        }
        for passage in passages
        if passage.acceptance_owner
    ]
    if not duties:
        return ""
    return (
        "\nOriginal outcomes assigned for acceptance. Cite the exact outcome and its own current "
        "evidence in acceptance_items. A joint outcome requires the actual participants together:\n"
        + canonical_json(duties)
    )


FOLLOWUP_HEADING = "Apply the accompanying user request to this work item."


def followup_instruction(passages: tuple[ReceiverPassage, ...], scopes: list[ResultScope]) -> str:
    text = FOLLOWUP_HEADING + acceptance_notes(passages)
    if scopes:
        text += "\nReferenced workspace results: " + canonical_json(
            [s.model_dump(mode="json") for s in scopes]
        )
    return text


def acceptance_instruction(passages: tuple[ReceiverPassage, ...], *, released: bool = False) -> str:
    if released:
        return (
            "Another participant now owns acceptance of these original outcomes. "
            "Continue your remaining duties.\n" + canonical_json([p.text for p in passages])
        )
    return "Verify the original outcomes newly assigned to this work item." + acceptance_notes(
        passages
    )
