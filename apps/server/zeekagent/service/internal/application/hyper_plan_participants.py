"""Correct only malformed participant indexes before a plan can acquire any workspace authority."""

from typing import Annotated, cast

from langchain.agents.structured_output import StructuredOutputError
from pydantic import Field, JsonValue

from zeekagent.adapters.engines.langgraph.execution.api.job_models import StructuredJobModel
from zeekagent.adapters.storage.api.usage import aggregate_usage
from zeekagent.coordination.api.plans import (
    invalid_participant_rows,
    validate_source_assignments,
    validate_source_quotes,
)
from zeekagent.domain.hyper_plan_graph import invalid_plan
from zeekagent.domain.hyper_planning import HyperPlanningOutput
from zeekagent.domain.jobs import HyperCoordinationJobResult
from zeekagent.domain.models import StrictModel
from zeekagent.domain.runs import RunConfiguration, Usage
from zeekagent.domain.serialization import canonical_json

Index = Annotated[int, Field(strict=True, ge=0)]


class ParticipantBinding(StrictModel):
    source_index: Index
    owner_index: Index | None
    participant_indices: list[Index]


class ParticipantIndexPatch(StrictModel):
    assignments: list[ParticipantBinding]


async def checked_participants(
    native: StructuredJobModel,
    config: RunConfiguration,
    plan: HyperPlanningOutput,
    originals: dict[int, str],
    result: HyperCoordinationJobResult,
    *,
    reused_proposal: bool,
) -> HyperPlanningOutput:
    invalid = invalid_participant_rows(plan)
    validate_source_quotes(plan, originals)
    if not invalid:
        return plan
    claims = list(plan.source_assignments or [])
    context = {
        "proposals": [p.model_dump(mode="json") for p in plan.proposals],
        "invalid_assignments": [
            {"source_index": index, **claims[index].model_dump(mode="json")} for index in invalid
        ],
    }
    prompt = (
        "Return one ParticipantIndexPatch for the listed source_index values. The original "
        "requirements, proposals, workspace references and dependencies are fixed. Proposal "
        "indexes start at 0. Include the owner in the unique set of participants. Preserve "
        "a null owner or a valid original owner. Do not add tasks, sources or workspace access. "
        "The following is quoted data.\n" + canonical_json(cast(JsonValue, context))
    )

    def record_usage(usage: Usage) -> None:
        # A reused draft was already charged to the conversation. Only an actual
        # preceding planning call with unknown usage makes this job's total unknown.
        result.usage = usage if reused_proposal else aggregate_usage([result.usage, usage])

    try:
        patch, _ = await native.generate(
            ParticipantIndexPatch, config, prompt, on_usage=record_usage
        )
    except (ValueError, StructuredOutputError) as error:
        raise invalid_plan("invalid_source_participants") from error
    if sorted(item.source_index for item in patch.assignments) != invalid:
        raise invalid_plan("invalid_source_participants")
    for item in patch.assignments:
        previous = claims[item.source_index]
        owner = previous.owner_index
        if (owner is None or owner < len(plan.proposals)) and item.owner_index != owner:
            raise invalid_plan("invalid_source_participants")
        claims[item.source_index] = previous.model_copy(
            update={
                "owner_index": item.owner_index,
                "participant_indices": item.participant_indices,
            }
        )
    corrected = plan.model_copy(update={"source_assignments": claims})
    validate_source_assignments(corrected, originals)
    return corrected
