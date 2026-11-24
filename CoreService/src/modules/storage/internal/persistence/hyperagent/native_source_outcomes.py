"""Select only original acceptance passages delivered to the current native recipient."""

from sqlalchemy import and_, func, select, true
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.runs import Run
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.optional_sources import optional_span
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_evidence import source_claims
from zeekagent.modules.storage.internal.persistence.hyperagent.source_replacements import (
    replacement_source,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    objectives,
    source_spans,
)


async def native_source_outcomes(connection: AsyncConnection, run: Run) -> list[AssignedOutcome]:
    limit = run.execution_limit
    if not limit or not limit.source_passages_verified:
        return []
    s, a = source_spans.c, assignments.c
    claims = (
        source_claims(limit.work_item_id, run.session_id)
        .where(
            ~objectives.c.review_required,
            s.source_revision >= restore_input_floor(s.objective_id),
            ~optional_span(),
            replacement_source().is_(None),
            select(a.id)
            .where(
                a.work_item_id == limit.work_item_id,
                a.run_id == run.id,
                a.generation == run.generation,
                a.run_limit_ref == limit.id,
            )
            .exists(),
        )
        .subquery()
    )
    owned, original, msg, version = claims.c, inputs.c, messages.c, message_versions.c
    blocks = func.json_each(version.snapshot_json["content_blocks"]).table_valued("value")
    text = func.json_extract(blocks.c.value, "$.text")
    statement = (
        select(owned.source_input_id, owned.start_offset, owned.end_offset, text)
        .select_from(
            claims.join(inputs, original.id == owned.source_input_id)
            .join(
                messages,
                and_(
                    msg.owner_session_id == run.session_id,
                    msg.role == "user",
                    msg.source_ids[0].as_string() == owned.source_input_id,
                ),
            )
            .join(
                message_versions, and_(version.message_id == msg.id, version.version == msg.version)
            )
            .join(blocks, true())
        )
        .where(
            original.objective_id == owned.objective_id,
            original.issuer_kind == "user",
            func.json_extract(blocks.c.value, "$.data.kind") == "coordination_source_excerpt",
            func.json_extract(blocks.c.value, "$.data.input_id") == owned.source_input_id,
            func.json_extract(blocks.c.value, "$.data.revision") == owned.source_revision,
            func.json_extract(blocks.c.value, "$.data.start_offset") == owned.start_offset,
            func.json_extract(blocks.c.value, "$.data.end_offset") == owned.end_offset,
            text
            == func.substr(
                original.text, owned.start_offset + 1, owned.end_offset - owned.start_offset
            ),
        )
        .distinct()
        .order_by(owned.source_revision, owned.start_offset, owned.source_input_id)
    )
    return [AssignedOutcome(*row) for row in await connection.execute(statement)]
